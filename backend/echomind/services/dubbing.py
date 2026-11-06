"""AI dubbing: transcribe → (diarize) → translate → per-speaker TTS → time-fit → mix → mux. Also subtitles."""
from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

import numpy as np
from fastapi import HTTPException

from .. import audio as A
from .. import storage
from ..config import CACHE_DIR
from ..db import new_id
from ..engines import llm, resources
from ..engines.chatterbox_engine import MTL_LANGUAGES
from ..jobs import JobContext
from .processing import caption_cues, separate, storage_title, to_srt, to_vtt, transcribe_audio
from .voices import get_voice, reference_paths

log = logging.getLogger(__name__)
SR = 24000
MAX_SPEEDUP = 1.6


def _merge_segments(segs: list[dict[str, Any]], max_gap: float = 0.35, max_len: float = 12.0) -> list[dict[str, Any]]:
    """Join fragments of the same speaker into natural dubbing lines."""
    out: list[dict[str, Any]] = []
    for s in segs:
        if out and out[-1].get("speaker") == s.get("speaker") and s["start"] - out[-1]["end"] < max_gap \
                and s["end"] - out[-1]["start"] < max_len and not out[-1]["text"].rstrip().endswith((".", "?", "!")):
            out[-1]["end"] = s["end"]
            out[-1]["text"] = f"{out[-1]['text']} {s['text']}".strip()
        else:
            out.append({"start": s["start"], "end": s["end"], "text": s["text"], "speaker": s.get("speaker")})
    return out


def analyze(asset_id: str, source_language: str | None, target_language: str, diarize: bool, ctx: JobContext, base=0.0, span=1.0) -> dict[str, Any]:
    if target_language not in MTL_LANGUAGES:
        raise HTTPException(422, f"Dubbing into '{target_language}' is not supported (Chatterbox Multilingual covers {', '.join(MTL_LANGUAGES)})")
    sub = lambda a, b: ctx.sub(base + a * span, base + b * span)  # noqa: E731
    tr = transcribe_audio(asset_id, language=source_language, model_size=None, word_timestamps=False, diarize=diarize,
                          ctx=_Shim(ctx, sub(0.0, 0.6)))
    if not tr["segments"]:
        raise HTTPException(422, "No speech was detected in this file")
    segs = _merge_segments(tr["segments"])
    if not diarize:
        for s in segs:
            s["speaker"] = "SPEAKER_1"
    src = tr["language"]
    translations = llm.translate_lines([s["text"] for s in segs], src, target_language, progress=sub(0.6, 1.0))
    for s, t in zip(segs, translations):
        s["translation"] = t
    speakers = sorted({s["speaker"] for s in segs}, key=lambda x: int(x.split("_")[1]))
    return {"source_language": src, "target_language": target_language, "segments": segs, "speakers": speakers}


class _Shim:
    """Adapts a progress callback to the JobContext interface used by transcribe_audio."""

    def __init__(self, ctx: JobContext, cb):  # noqa: ANN001
        self._ctx, self._cb = ctx, cb
        self.project_id = ctx.project_id

    def sub(self, a: float, b: float):  # noqa: ANN201
        return lambda p, m=None: self._cb(a + (b - a) * p, m)

    def progress(self, p: float, m: str | None = None, force: bool = False) -> None:
        self._cb(p, m)

    def check(self) -> None:
        self._ctx.check()


def analyze_job(ctx: JobContext) -> dict[str, Any]:
    p = ctx.params
    return analyze(p["asset_id"], p.get("source_language"), p["target_language"], p.get("diarize", True), ctx)


def _speaker_references(vocals16: np.ndarray, segments: list[dict[str, Any]], speakers: list[str]) -> dict[str, Path]:
    """Build a ≤12 s clean reference clip per speaker from their own longest lines."""
    refs: dict[str, Path] = {}
    for spk in speakers:
        mine = sorted([s for s in segments if s.get("speaker") == spk], key=lambda s: s["end"] - s["start"], reverse=True)
        parts, total = [], 0.0
        for s in mine:
            a = vocals16[int(s["start"] * 16000):int(s["end"] * 16000)]
            parts += [a, np.zeros(1600, dtype=np.float32)]
            total += len(a) / 16000
            if total >= 12:
                break
        if total < 2.5:
            log.warning("speaker %s has only %.1fs of audio for cloning", spk, total)
        if not parts:
            continue
        ref = A.peak_normalize(A.resample(np.concatenate(parts), 16000, 24000)[: 24000 * 12], 0.9)
        path = CACHE_DIR / f"dubref-{new_id()}.wav"
        A.save_wav(path, ref, 24000)
        refs[spk] = path
    return refs


def render(asset_id: str, segments: list[dict[str, Any]], target_language: str, voice_assignments: dict[str, str],
           keep_background: bool, burn_subtitles: bool, ctx: JobContext, base: float = 0.0, span: float = 1.0) -> dict[str, Any]:
    sub = lambda a, b: ctx.sub(base + a * span, base + b * span)  # noqa: E731
    if not segments:
        raise HTTPException(422, "Nothing to render: no segments")
    src_path = storage.asset_path(asset_id)
    info = A.probe(src_path)
    duration = float(info["duration"] or max(s["end"] for s in segments))
    speakers = sorted({s.get("speaker") or "SPEAKER_1" for s in segments})
    needs_clone = any(voice_assignments.get(s, "clone") in ("", "clone", None) for s in speakers)

    # 1. background / vocals separation
    background = None
    vocals16 = None
    if keep_background or needs_clone:
        sub(0.0, 0.05)(0.0, "Separating speech from music & effects…")
        vocals, bg, msr = separate(asset_id, "htdemucs", sub(0.0, 0.2))
        if keep_background:
            background = A.resample(bg, msr, SR)
        vocals16 = A.resample(A.to_mono(vocals), msr, 16000)
        del vocals, bg
    # 2. voice references
    refs: dict[str, tuple[Path, list[Path], str | None]] = {}
    clone_refs = _speaker_references(vocals16, segments, speakers) if needs_clone else {}
    for spk in speakers:
        vid = voice_assignments.get(spk) or "clone"
        if vid == "clone":
            if spk not in clone_refs:
                raise HTTPException(422, f"Not enough clean speech from {spk} to clone their voice; assign a library voice instead")
            refs[spk] = (clone_refs[spk], [], None)
        else:
            v = get_voice(vid)
            r, extra = reference_paths(v)
            refs[spk] = (r, extra, v.id)
    # 3. synthesize each line and fit it into its slot
    timeline = np.zeros(int((duration + 2) * SR), dtype=np.float32)
    ordered = sorted(segments, key=lambda s: s["start"])
    stretched, max_ratio = 0, 1.0
    prog = sub(0.2, 0.85)
    for i, seg in enumerate(ordered):
        ctx.check()
        text = (seg.get("translation") or "").strip()
        if not text:
            continue
        prog(i / len(ordered), f"Voicing line {i + 1}/{len(ordered)}")
        ref, extra, vid = refs[seg.get("speaker") or speakers[0]]
        with resources.use("chatterbox-multilingual", None) as e:
            e.prepare(ref, extra, voice_id=vid)
            parts = [e.generate(chunk, language=target_language, exaggeration=0.5, cfg_weight=0.4, temperature=0.8)
                     for chunk, _ in A.chunk_text(text, "paragraph", 260)]
        speech = np.concatenate(parts)
        idx = np.flatnonzero(np.abs(speech) > 0.01)
        if len(idx):
            speech = speech[max(0, idx[0] - 480): idx[-1] + 480]
        nxt = ordered[i + 1]["start"] if i + 1 < len(ordered) else duration
        slot = max(0.3, min(nxt, duration) - seg["start"])
        dur = len(speech) / SR
        if dur > slot:
            ratio = min(MAX_SPEEDUP, dur / slot)
            speech = A.time_stretch(speech, SR, ratio)
            stretched += 1
            max_ratio = max(max_ratio, ratio)
        a = int(seg["start"] * SR)
        b = min(len(timeline), a + len(speech))
        timeline[a:b] += A.fade_edges(speech[: b - a], SR, 6)
    timeline = timeline[: int(duration * SR)]
    # 4. mix
    prog(1.0, "Mixing…")
    if background is not None:
        bg = A.to_mono(background)[: len(timeline)]
        mix = timeline.copy()
        mix[: len(bg)] += bg * 0.9
    else:
        mix = timeline
    mix = A.loudness_normalize(mix, SR, -16.0)
    title = storage_title(asset_id)
    lang = target_language.upper()
    audio_asset = storage.save_array(mix, SR, kind="dubbing", title=f"{title} – {lang} dub", project_id=ctx.project_id,
                                     meta={"source": asset_id, "target_language": target_language, "segments": len(segments)})
    cues = [{"start": s["start"], "end": s["end"], "text": s.get("translation") or s["text"]} for s in ordered if (s.get("translation") or s["text"]).strip()]
    srt_text = to_srt(caption_cues([{"start": c["start"], "end": c["end"], "text": c["text"]} for c in cues]))
    srt_asset = storage.save_text(srt_text, kind="subtitles", title=f"{title} – {lang}", ext=".srt", project_id=ctx.project_id)
    video_asset = None
    if info["has_video"]:
        sub(0.9, 1.0)(0.0, "Muxing video…")
        video_asset = mux_video(asset_id, audio_asset["id"], srt_text if burn_subtitles else None, f"{title} – {lang} dub", ctx.project_id)
    return {"audio_asset": audio_asset, "video_asset": video_asset, "srt_asset": srt_asset,
            "assets": [a for a in (video_asset, audio_asset, srt_asset) if a],
            "timing": {"stretched": stretched, "max_ratio": round(max_ratio, 2)}}


def mux_video(video_asset_id: str, audio_asset_id: str, burn_srt: str | None, title: str, project_id: str | None) -> dict[str, Any]:
    vpath, apath = storage.asset_path(video_asset_id), storage.asset_path(audio_asset_id)
    out = CACHE_DIR / f"{new_id()}.mp4"
    args = ["-y", "-i", str(vpath), "-i", str(apath), "-map", "0:v:0", "-map", "1:a:0"]
    if burn_srt:
        if not A.supports_subtitle_burn():
            raise HTTPException(422, "This FFmpeg build cannot burn subtitles (missing libass). Download the SRT instead.")
        srt = CACHE_DIR / f"{new_id()}.srt"
        srt.write_text(burn_srt, encoding="utf-8")
        # FFmpeg filter paths need escaped drive colons on Windows
        esc = srt.as_posix().replace(":", r"\:")
        args += ["-vf", f"subtitles='{esc}':force_style='FontName=Arial,FontSize=20,Outline=1,Shadow=0,MarginV=24'",
                 "-c:v", "libx264", "-preset", "veryfast", "-crf", "20"]
    else:
        args += ["-c:v", "copy"]
    args += ["-c:a", "aac", "-b:a", "192k", "-shortest", "-movflags", "+faststart", str(out)]
    A.run_ffmpeg(args)
    return storage.save_file(out, kind="dubbing", title=title, ext=".mp4", project_id=project_id, meta={"source": video_asset_id})


def render_job(ctx: JobContext) -> dict[str, Any]:
    p = ctx.params
    return render(p["asset_id"], p["segments"], p["target_language"], p.get("voice_assignments") or {}, p.get("keep_background", True),
                  p.get("burn_subtitles", False), ctx)


def auto_job(ctx: JobContext) -> dict[str, Any]:
    p = ctx.params
    a = analyze(p["asset_id"], p.get("source_language"), p["target_language"], diarize=p.get("voice_id") is None, ctx=ctx, base=0.0, span=0.4)
    assign = {s: (p.get("voice_id") or "clone") for s in a["speakers"]}
    r = render(p["asset_id"], a["segments"], p["target_language"], assign, p.get("keep_background", True), p.get("burn_subtitles", True), ctx, base=0.4, span=0.6)
    return {**r, "segments": a["segments"], "source_language": a["source_language"]}


def subtitles_job(ctx: JobContext) -> dict[str, Any]:
    p = ctx.params
    res = transcribe_audio(p["asset_id"], language=p.get("language"), model_size=p.get("model_size"), word_timestamps=True, ctx=_Shim(ctx, ctx.sub(0, 0.7)))
    cues = caption_cues(res["segments"], max_chars=int(p.get("max_chars", 42)))
    target = p.get("translate_to")
    if target and target != res["language"]:
        texts = llm.translate_lines([c["text"].replace("\n", " ") for c in cues], res["language"], target, for_dubbing=False, progress=ctx.sub(0.7, 0.9))
        from .processing import _wrap

        for c, t in zip(cues, texts):
            c["text"] = _wrap(t, int(p.get("max_chars", 42)))
        res["segments"] = [{"start": c["start"], "end": c["end"], "text": c["text"].replace("\n", " ")} for c in cues]
        res["language"] = target
        res["text"] = " ".join(s["text"] for s in res["segments"])
    title = storage_title(p["asset_id"])
    srt = to_srt(cues)
    exports = {
        "srt": storage.save_text(srt, kind="subtitles", title=title, ext=".srt", project_id=ctx.project_id),
        "vtt": storage.save_text(to_vtt(cues), kind="subtitles", title=title, ext=".vtt", project_id=ctx.project_id),
    }
    video = None
    if p.get("burn_in"):
        ctx.progress(0.92, "Burning subtitles into video…")
        video = burn_subtitles(p["asset_id"], srt, f"{title} (captioned)", ctx.project_id)
    res.pop("words", None)
    return {**res, "speakers": [], "exports": exports, "video_asset": video, "model": res.get("model", "")}


def burn_subtitles(video_asset_id: str, srt_text: str, title: str, project_id: str | None) -> dict[str, Any]:
    if not A.supports_subtitle_burn():
        raise HTTPException(422, "This FFmpeg build cannot burn subtitles (missing libass). Download the SRT instead.")
    vpath = storage.asset_path(video_asset_id)
    srt = CACHE_DIR / f"{new_id()}.srt"
    srt.write_text(srt_text, encoding="utf-8")
    out = CACHE_DIR / f"{new_id()}.mp4"
    esc = srt.as_posix().replace(":", r"\:")
    A.run_ffmpeg(["-y", "-i", str(vpath), "-vf", f"subtitles='{esc}':force_style='FontName=Arial,FontSize=20,Outline=1,Shadow=0,MarginV=24'",
                  "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-c:a", "copy", "-movflags", "+faststart", str(out)])
    return storage.save_file(out, kind="subtitles", title=title, ext=".mp4", project_id=project_id, meta={"source": video_asset_id})
