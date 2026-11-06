"""Speech recognition, diarization, isolation, enhancement, sound effects and audio editing jobs."""
from __future__ import annotations

import json
import logging
from typing import Any

import numpy as np
from fastapi import HTTPException

from .. import audio as A
from .. import settings_store, storage
from ..engines import resources
from ..jobs import JobContext

log = logging.getLogger(__name__)


# --- transcription ------------------------------------------------------------------

def fmt_ts(t: float, sep: str = ",") -> str:
    ms = int(round(t * 1000))
    h, ms = divmod(ms, 3_600_000)
    m, ms = divmod(ms, 60_000)
    s, ms = divmod(ms, 1000)
    return f"{h:02d}:{m:02d}:{s:02d}{sep}{ms:03d}"


def to_srt(cues: list[dict[str, Any]]) -> str:
    out = []
    for i, c in enumerate(cues, 1):
        text = c["text"] if not c.get("speaker") else f"[{c['speaker']}] {c['text']}"
        out.append(f"{i}\n{fmt_ts(c['start'])} --> {fmt_ts(c['end'])}\n{text}\n")
    return "\n".join(out)


def to_vtt(cues: list[dict[str, Any]]) -> str:
    lines = ["WEBVTT", ""]
    for c in cues:
        text = c["text"] if not c.get("speaker") else f"<v {c['speaker']}>{c['text']}"
        lines += [f"{fmt_ts(c['start'], '.')} --> {fmt_ts(c['end'], '.')}", text, ""]
    return "\n".join(lines)


def caption_cues(segments: list[dict[str, Any]], max_chars: int = 42, max_dur: float = 6.0) -> list[dict[str, Any]]:
    """Re-flow word-timestamped segments into readable subtitle cues (≤ 2 lines of max_chars)."""
    cues: list[dict[str, Any]] = []
    limit = max_chars * 2
    for seg in segments:
        words = seg.get("words") or [{"start": seg["start"], "end": seg["end"], "word": " " + seg["text"]}]
        cur: list[dict[str, Any]] = []
        for w in words:
            text = "".join(x["word"] for x in cur + [w]).strip()
            too_long = cur and (len(text) > limit or w["end"] - cur[0]["start"] > max_dur)
            if too_long:
                cues.append({"start": cur[0]["start"], "end": cur[-1]["end"], "text": _wrap("".join(x["word"] for x in cur).strip(), max_chars), "speaker": seg.get("speaker")})
                cur = []
            cur.append(w)
            if w["word"].strip().endswith((".", "?", "!", "。", "？", "！")) and len("".join(x["word"] for x in cur)) > max_chars * 0.6:
                cues.append({"start": cur[0]["start"], "end": cur[-1]["end"], "text": _wrap("".join(x["word"] for x in cur).strip(), max_chars), "speaker": seg.get("speaker")})
                cur = []
        if cur:
            cues.append({"start": cur[0]["start"], "end": cur[-1]["end"], "text": _wrap("".join(x["word"] for x in cur).strip(), max_chars), "speaker": seg.get("speaker")})
    return cues


def _wrap(text: str, width: int) -> str:
    if len(text) <= width:
        return text
    mid = len(text) // 2
    left, right = text.rfind(" ", 0, mid + 1), text.find(" ", mid)
    cut = left if left > 0 and (right < 0 or mid - left <= right - mid) else right
    return text if cut <= 0 else f"{text[:cut].strip()}\n{text[cut:].strip()}"


def transcribe_audio(asset_id: str, *, language: str | None, model_size: str | None, task: str = "transcribe",
                     word_timestamps: bool = True, diarize: bool = False, num_speakers: int | None = None, ctx: JobContext | None = None) -> dict[str, Any]:
    size = model_size or settings_store.get("whisper_default_model")
    eid = f"whisper-{size}"
    if eid not in resources.engines:
        raise HTTPException(422, f"Unknown Whisper model '{size}'")
    p = ctx.sub(0.0, 0.1) if ctx else None
    if p:
        p(0.0, "Decoding audio…")
    audio16, _ = storage.load_asset_audio(asset_id, sr=16000)
    if len(audio16) < 1600:
        raise HTTPException(422, "The audio is too short to transcribe")
    with resources.use(eid, ctx.sub(0.1, 0.15) if ctx else None) as w:
        res = w.transcribe(audio16, language=language, task=task, word_timestamps=word_timestamps or diarize,
                           progress=ctx.sub(0.15, 0.75 if diarize else 0.95) if ctx else None)
    res["speakers"] = []
    if diarize and res["segments"]:
        if ctx:
            ctx.progress(0.78, "Detecting speakers…")
        d = diarize_array(audio16, num_speakers, progress=ctx.sub(0.78, 0.95) if ctx else None)
        from ..engines.diarization import assign_speakers

        assign_speakers(res["segments"], d["segments"])
        res["speakers"] = [s["id"] for s in d["speakers"]]
    res["model"] = f"faster-whisper {size}"
    if not word_timestamps:
        for s in res["segments"]:
            s.pop("words", None)
    return res


def stt_job(ctx: JobContext) -> dict[str, Any]:
    p = ctx.params
    res = transcribe_audio(p["asset_id"], language=p.get("language"), model_size=p.get("model_size"), task=p.get("task", "transcribe"),
                           word_timestamps=p.get("word_timestamps", True), diarize=p.get("diarize", False),
                           num_speakers=p.get("num_speakers"), ctx=ctx)
    ctx.progress(0.97, "Writing exports…")
    title = storage_title(p["asset_id"])
    cues = caption_cues(res["segments"])
    exports = {
        "txt": storage.save_text(_plain_text(res), kind="transcript", title=f"{title} transcript", ext=".txt", project_id=ctx.project_id),
        "srt": storage.save_text(to_srt(cues), kind="subtitles", title=f"{title}", ext=".srt", project_id=ctx.project_id),
        "vtt": storage.save_text(to_vtt(cues), kind="subtitles", title=f"{title}", ext=".vtt", project_id=ctx.project_id),
        "json": storage.save_text(json.dumps(res, ensure_ascii=False, indent=2), kind="transcript", title=f"{title} transcript", ext=".json", project_id=ctx.project_id),
    }
    return {**res, "exports": exports}


def _plain_text(res: dict[str, Any]) -> str:
    if not res.get("speakers"):
        return res["text"]
    lines, last = [], None
    for s in res["segments"]:
        if s.get("speaker") != last:
            lines.append(f"\n{s.get('speaker')}:")
            last = s.get("speaker")
        lines.append(s["text"])
    return " ".join(lines).strip()


def storage_title(asset_id: str) -> str:
    from ..db import session_scope

    with session_scope() as s:
        return storage.get_asset(s, asset_id).title


# --- diarization --------------------------------------------------------------------

def diarize_array(audio16: np.ndarray, num_speakers: int | None, progress=None) -> dict[str, Any]:  # noqa: ANN001
    from ..engines.diarization import speech_regions

    speech = speech_regions(audio16)
    with resources.use("ecapa") as spk:
        segs = spk.diarize(audio16, speech, num_speakers=num_speakers, progress=progress)
    totals: dict[str, float] = {}
    for s in segs:
        totals[s["speaker"]] = totals.get(s["speaker"], 0.0) + s["end"] - s["start"]
    speakers = [{"id": k, "total": round(v, 2)} for k, v in sorted(totals.items(), key=lambda kv: int(kv[0].split("_")[1]))]
    return {"duration": len(audio16) / 16000, "segments": segs, "speakers": speakers,
            "method": "Silero VAD + SpeechBrain ECAPA embeddings + agglomerative clustering"}


def diarize_job(ctx: JobContext) -> dict[str, Any]:
    ctx.progress(0.05, "Decoding audio…")
    audio16, _ = storage.load_asset_audio(ctx.params["asset_id"], sr=16000)
    return diarize_array(audio16, ctx.params.get("num_speakers"), progress=ctx.sub(0.1, 1.0))


# --- isolation / enhancement --------------------------------------------------------------

def separate(asset_id: str, model: str = "htdemucs", progress=None) -> tuple[np.ndarray, np.ndarray, int]:  # noqa: ANN001
    """Return (vocals, accompaniment, sr) as stereo float arrays."""
    eid = f"demucs-{model}"
    if eid not in resources.engines:
        raise HTTPException(422, f"Unknown separation model '{model}'")
    audio, sr = storage.load_asset_audio(asset_id, mono=False)
    if audio.ndim == 1:
        audio = audio[:, None]
    with resources.use(eid, progress) as d:
        if progress:
            progress(0.3, "Separating sources…")
        stems = d.separate(audio, sr)
        msr = d.model.samplerate
    vocals = stems["vocals"]
    background = sum(v for k, v in stems.items() if k != "vocals")
    return vocals, background, msr


def isolate_job(ctx: JobContext) -> dict[str, Any]:
    p = ctx.params
    vocals, bg, sr = separate(p["asset_id"], p.get("model", "htdemucs"), ctx.sub(0.0, 0.9))
    title = storage_title(p["asset_id"])
    ctx.progress(0.95, "Saving stems…")
    return {"assets": [
        storage.save_array(vocals, sr, kind="isolation", title=f"{title} – voice", project_id=ctx.project_id, meta={"stem": "Isolated voice", "source": p["asset_id"]}),
        storage.save_array(bg, sr, kind="isolation", title=f"{title} – background", project_id=ctx.project_id, meta={"stem": "Background (music & effects)", "source": p["asset_id"]}),
    ]}


def enhance_job(ctx: JobContext) -> dict[str, Any]:
    p = ctx.params
    ctx.progress(0.05, "Decoding audio…")
    audio, sr = storage.load_asset_audio(p["asset_id"], mono=True)
    method = None
    if p.get("denoise", True):
        strength = float(p.get("denoise_strength", 0.85))
        df = resources.get("deepfilternet")
        if df.available()[0]:
            with resources.use("deepfilternet", ctx.sub(0.1, 0.3)) as e:
                ctx.progress(0.35, "Removing noise (DeepFilterNet)…")
                audio, sr = e.enhance(audio, sr, strength)
            method = "DeepFilterNet 3"
        else:
            ctx.progress(0.3, "Removing noise (spectral gating)…")
            from ..engines.audio_engines import spectral_gate

            audio = spectral_gate(audio, sr, strength)
            method = "spectral gating (noisereduce)"
    filters = []
    if p.get("highpass", True):
        filters.append("highpass=f=80")
    if p.get("trim_silence"):
        filters.append("silenceremove=start_periods=1:start_threshold=-50dB:start_silence=0.1,areverse,"
                       "silenceremove=start_periods=1:start_threshold=-50dB:start_silence=0.1,areverse")
    if filters:
        ctx.progress(0.75, "Filtering…")
        audio = A.filter_array(audio, sr, ",".join(filters))
    if p.get("normalize", True):
        ctx.progress(0.85, "Normalizing loudness…")
        audio = A.loudness_normalize(audio, sr, float(p.get("target_lufs", -16)))
    title = storage_title(p["asset_id"])
    return {"asset": storage.save_array(audio, sr, kind="enhance", title=f"{title} – enhanced", project_id=ctx.project_id,
                                        meta={"denoise": method, "source": p["asset_id"], "target_lufs": p.get("target_lufs")})}


# --- sound effects -------------------------------------------------------------------

def sfx_job(ctx: JobContext) -> dict[str, Any]:
    p = ctx.params
    seconds = float(min(20.0, max(1.0, p.get("duration", 5))))
    steps = int(min(250, max(10, p.get("steps", 100))))
    n = int(min(4, max(1, p.get("variants", 1))))
    def gen(e):  # noqa: ANN001, ANN202
        ctx.progress(0.15, f"Generating on {str(e.device).upper()}…")
        return e.generate(p["prompt"], p.get("negative_prompt") or "", seconds, steps, n, p.get("seed"), progress=ctx.sub(0.15, 0.95))

    audios, sr = resources.run_with_cpu_fallback("audioldm2", gen, ctx.sub(0.0, 0.15))
    if not audios or not all(len(a) for a in audios):
        raise RuntimeError("AudioLDM 2 returned no audio")
    out = []
    for i, a in enumerate(audios):
        a = A.fade_edges(A.peak_normalize(a, 0.9), sr, 15)
        out.append(storage.save_array(a, sr, kind="sfx", title=f"{p['prompt'][:60]} ({i + 1})", project_id=ctx.project_id,
                                      meta={"prompt": p["prompt"], "seed": p.get("seed"), "steps": steps, "engine": "audioldm2"}))
    return {"assets": out}


# --- editing ----------------------------------------------------------------------

def apply_ops(audio: np.ndarray, sr: int, ops: list[dict[str, Any]]) -> np.ndarray:
    for op in ops:
        kind = op.get("op")
        n = len(audio)
        idx = lambda t: int(min(n, max(0, float(t) * sr)))  # noqa: E731
        if kind == "trim":
            a, b = idx(op["start"]), idx(op["end"])
            if b <= a:
                raise HTTPException(422, "Trim end must be after start")
            audio = audio[a:b]
        elif kind == "cut":
            a, b = idx(op["start"]), idx(op["end"])
            audio = np.concatenate([audio[:a], audio[b:]])
        elif kind == "silence":
            a, b = idx(op["start"]), idx(op["end"])
            audio = audio.copy()
            audio[a:b] = 0
        elif kind == "fade":
            audio = audio.copy()
            fi, fo = min(n, int(float(op.get("fade_in", 0)) * sr)), min(n, int(float(op.get("fade_out", 0)) * sr))
            shape = (lambda k: np.linspace(0, 1, k, dtype=np.float32)[:, None]) if audio.ndim == 2 else (lambda k: np.linspace(0, 1, k, dtype=np.float32))
            if fi > 1:
                audio[:fi] *= shape(fi)
            if fo > 1:
                audio[-fo:] *= shape(fo)[::-1]
        elif kind == "gain":
            audio = audio * float(10 ** (float(op["db"]) / 20))
        elif kind == "normalize":
            audio = A.loudness_normalize(audio, sr, float(op.get("target_lufs", -16)))
        elif kind == "speed":
            audio = A.time_stretch(audio, sr, float(op["factor"]))
        elif kind == "reverse":
            audio = audio[::-1].copy()
        else:
            raise HTTPException(422, f"Unknown edit operation '{kind}'")
        if len(audio) == 0:
            raise HTTPException(422, f"Operation '{kind}' produced empty audio")
    return np.clip(audio, -1, 1).astype(np.float32)


def edit_job(ctx: JobContext) -> dict[str, Any]:
    p = ctx.params
    audio, sr = storage.load_asset_audio(p["asset_id"], mono=False)
    ctx.progress(0.3, "Applying edits…")
    out = apply_ops(audio, sr, p["ops"])
    title = storage_title(p["asset_id"])
    return {"asset": storage.save_array(out, sr, kind="edit", title=f"{title} (edited)", project_id=ctx.project_id, meta={"ops": p["ops"], "source": p["asset_id"]})}


def merge_job(ctx: JobContext) -> dict[str, Any]:
    p = ctx.params
    ids: list[str] = p["asset_ids"]
    if len(ids) < 2:
        raise HTTPException(422, "Select at least two clips to merge")
    loaded = [storage.load_asset_audio(i, mono=False) for i in ids]
    sr = max(s for _, s in loaded)
    stereo = any(a.ndim == 2 and a.shape[1] > 1 for a, _ in loaded)
    clips = []
    for a, s in loaded:
        a = A.resample(a, s, sr)
        if a.ndim == 1:
            a = a[:, None]
        a = np.repeat(a[:, :1], 2, axis=1) if stereo and a.shape[1] == 1 else (a[:, :2] if stereo else a[:, :1])
        clips.append(a)
    xf = int(float(p.get("crossfade", 0)) * sr)
    gap = int(float(p.get("gap", 0)) * sr)
    out = clips[0]
    for c in clips[1:]:
        k = min(xf, len(out), len(c))
        if k > 1:
            ramp = np.linspace(0, 1, k, dtype=np.float32)[:, None]
            mid = out[-k:] * (1 - ramp) + c[:k] * ramp
            out = np.concatenate([out[:-k], mid, c[k:]])
        else:
            out = np.concatenate([out, np.zeros((gap, out.shape[1]), dtype=np.float32), c])
        ctx.check()
    out = out[:, 0] if out.shape[1] == 1 else out
    return {"asset": storage.save_array(out, sr, kind="merge", title=f"Merged ({len(ids)} clips)", project_id=ctx.project_id, meta={"sources": ids})}


def convert_job(ctx: JobContext) -> dict[str, Any]:
    from ..config import CACHE_DIR
    from ..db import new_id

    p = ctx.params
    fmt = p.get("format", "mp3")
    if fmt not in {"wav", "mp3", "flac", "ogg", "m4a"}:
        raise HTTPException(422, f"Unsupported format '{fmt}'")
    src = storage.asset_path(p["asset_id"])
    tmp = CACHE_DIR / f"{new_id()}.{fmt}"
    ctx.progress(0.2, f"Encoding {fmt.upper()}…")
    A.encode(src, tmp, fmt, sample_rate=p.get("sample_rate"), channels=p.get("channels"), bitrate=p.get("bitrate"))
    title = storage_title(p["asset_id"])
    return {"asset": storage.save_file(tmp, kind="convert", title=f"{title}", ext=f".{fmt}", project_id=ctx.project_id,
                                       meta={"format": fmt, "sample_rate": p.get("sample_rate"), "channels": p.get("channels"), "source": p["asset_id"]})}
