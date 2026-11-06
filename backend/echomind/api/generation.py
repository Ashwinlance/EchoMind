"""Generation & processing endpoints. Heavy work returns 202 + a Job; poll /api/jobs/{id}."""
from __future__ import annotations

import asyncio
import logging
import queue
import threading
from typing import Any, Literal

import numpy as np
from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from .. import audio as A
from .. import settings_store, storage
from ..db import Agent, Asset, Conversation, Voice, get_session, iso, session_scope
from ..engines import llm, resources
from ..jobs import JobContext, manager
from ..services import dubbing, processing
from ..services import tts as tts_service
from ..services.voices import create_clone, get_voice, make_preset_reference, reference_paths, voice_dict

log = logging.getLogger(__name__)
router = APIRouter(prefix="/api")


def _require_asset(asset_id: str) -> None:
    with session_scope() as s:
        storage.get_asset(s, asset_id)


# --- voices --------------------------------------------------------------------------

@router.get("/voices", tags=["voices"])
def list_voices(s: Session = Depends(get_session)) -> list[dict[str, Any]]:
    order = {"instant": 0, "professional": 0, "designed": 1, "preset": 2}
    vs = sorted(s.query(Voice).all(), key=lambda v: (order.get(v.kind, 3), not v.favorite, v.name.lower()))
    return [voice_dict(v) for v in vs]


@router.get("/voices/{voice_id}", tags=["voices"])
def get_voice_ep(voice_id: str) -> dict[str, Any]:
    return voice_dict(get_voice(voice_id))


class VoicePatch(BaseModel):
    name: str | None = Field(None, min_length=1, max_length=200)
    description: str | None = None
    tags: list[str] | None = None
    favorite: bool | None = None
    accent: str | None = None
    gender: str | None = None


@router.patch("/voices/{voice_id}", tags=["voices"])
def patch_voice(voice_id: str, body: VoicePatch, s: Session = Depends(get_session)) -> dict[str, Any]:
    v = s.get(Voice, voice_id)
    if not v:
        raise HTTPException(404, "Voice not found")
    data = body.model_dump(exclude_none=True)
    if v.kind == "preset":
        data = {k: data[k] for k in ("favorite",) if k in data}
    for k, val in data.items():
        setattr(v, k, val)
    return voice_dict(v)


@router.delete("/voices/{voice_id}", tags=["voices"], status_code=204)
def delete_voice(voice_id: str, s: Session = Depends(get_session)) -> None:
    v = s.get(Voice, voice_id)
    if not v:
        raise HTTPException(404, "Voice not found")
    if v.kind == "preset":
        raise HTTPException(400, "Preset voices cannot be deleted")
    ids = [v.preview_asset_id, *(v.sample_asset_ids or []), (v.consent or {}).get("consent_asset_id")]
    for aid in filter(None, ids):
        a = s.get(Asset, aid)
        if a:
            storage.delete_asset_files(a)
            s.delete(a)
    import shutil

    from ..engines.chatterbox_engine import voice_dir

    shutil.rmtree(voice_dir(voice_id), ignore_errors=True)
    s.delete(v)


@router.post("/voices/clone", tags=["voices"], status_code=202)
async def clone_voice(
    name: str = Form(..., min_length=1, max_length=200), description: str = Form(""), language: str = Form("en"),
    mode: Literal["instant", "professional"] = Form("instant"), gender: str = Form(""), accent: str = Form(""),
    speaker_name: str = Form(..., min_length=2), relationship: Literal["self", "authorized"] = Form("self"),
    statement: str = Form(..., min_length=20), attested: bool = Form(...),
    samples: list[UploadFile] = File(...), consent_recording: UploadFile = File(...),
) -> dict[str, Any]:
    if not attested:
        raise HTTPException(422, "You must confirm you have the right to clone this voice")
    if speaker_name.lower() not in statement.lower():
        raise HTTPException(422, "The consent statement must include the speaker's name")
    max_mb = int(settings_store.get("max_upload_mb"))
    sample_ids = [(await storage.save_upload(f, kind="voice-sample", origin="sample", max_mb=max_mb))["id"] for f in samples]
    consent = await storage.save_upload(consent_recording, kind="consent", origin="sample", max_mb=max_mb)
    params = dict(name=name.strip(), description=description, language=language, mode=mode, gender=gender, accent=accent,
                  sample_ids=sample_ids, consent_asset_id=consent["id"], speaker_name=speaker_name.strip(), relationship=relationship, statement=statement)

    def run(ctx: JobContext) -> dict[str, Any]:
        return create_clone(ctx, **params)

    return manager.submit("voice-clone", params, run)


@router.post("/voices/consent/check", tags=["voices"], status_code=202)
async def consent_check(
    recording: UploadFile = File(...), speaker_name: str = Form(..., min_length=2), statement: str = Form(..., min_length=20),
    samples: list[UploadFile] | None = File(None),
) -> dict[str, Any]:
    """Analyze a consent recording *before* cloning: level, transcript, which statement words and name tokens
    were heard, and (if samples are given) voice similarity. Nothing is stored; this never approves cloning —
    POST /api/voices/clone re-runs the same verification server-side.
    """
    from ..services import consent

    rec = await storage.save_temp_upload(recording)
    sample_paths = []
    try:
        for f in samples or []:
            sample_paths.append(await storage.save_temp_upload(f))
    except BaseException:
        for pth in [rec, *sample_paths]:
            pth.unlink(missing_ok=True)
        raise

    def run(ctx: JobContext) -> dict[str, Any]:
        try:
            ctx.progress(0.05, "Analyzing the recording…")
            audio16, _ = A.load_audio(rec, sr=16000)
            sample16 = [A.load_audio(p, sr=16000)[0] for p in sample_paths]
            return consent.analyze(audio16, statement, speaker_name, sample16, progress=ctx.sub(0.1, 0.9))
        finally:
            for pth in [rec, *sample_paths]:
                pth.unlink(missing_ok=True)

    return manager.submit("consent-check", {"speaker_name": speaker_name, "samples": len(sample_paths)}, run)


class DesignBody(BaseModel):
    description: str = Field(..., min_length=10, max_length=600)
    text: str = Field(..., min_length=5, max_length=400)
    variants: int = Field(3, ge=1, le=4)


@router.post("/voices/design/preview", tags=["voices"], status_code=202)
def design_preview(body: DesignBody) -> dict[str, Any]:
    e = resources.get("parler-mini")
    ok, why = e.available()
    if not ok:
        raise HTTPException(503, f"Voice Design is not available: {why}. See docs/MODELS.md → Voice Design.")

    def run(ctx: JobContext) -> dict[str, Any]:
        out = []
        for i in range(body.variants):
            ctx.progress(0.2 + 0.8 * i / body.variants, f"Generating candidate {i + 1}/{body.variants}…")
            for attempt in range(3):  # Parler occasionally samples a silent/truncated clip: retry with a new seed
                seed = int(np.random.randint(0, 2**31 - 1))
                audio, sr = resources.run_with_cpu_fallback("parler-mini", lambda p, s=seed: p.generate(body.description, body.text, s), ctx.sub(0, 0.2))
                dur = len(audio) / sr if sr else 0.0
                rms = float(np.sqrt(np.mean(np.square(audio)))) if len(audio) else 0.0
                if dur >= 0.5 and rms > 1e-3:
                    break
                ctx.progress(0.2 + 0.8 * i / body.variants, f"Candidate {i + 1} was silent or truncated – retrying…")
            else:
                raise RuntimeError("Parler-TTS produced silent or truncated audio three times; try a different description or text.")
            audio = A.peak_normalize(audio, 0.9)
            out.append(storage.save_array(audio, sr, kind="design", title=f"Design candidate {i + 1}", origin="sample",
                                          meta={"description": body.description, "seed": seed, "engine": "parler-tts-mini-v1"}))
        return {"assets": out}

    return manager.submit("voice-design", body.model_dump(), run)


class DesignSave(BaseModel):
    asset_id: str
    name: str = Field(..., min_length=1, max_length=200)
    description: str = ""


@router.post("/voices/design/save", tags=["voices"], status_code=201)
def design_save(body: DesignSave, s: Session = Depends(get_session)) -> dict[str, Any]:
    a = storage.get_asset(s, body.asset_id)
    if a.kind != "design":
        raise HTTPException(422, "Only Voice Design candidates can be saved as designed voices")
    audio, sr = A.load_audio(storage.abs_path(a), sr=24000)
    ref = storage.save_array(audio, 24000, kind="reference", title=f"{body.name} reference", origin="sample")
    v = Voice(name=body.name.strip(), description=body.description, engine="chatterbox", kind="designed", language="en",
              tags=["designed"], category="designed", preview_asset_id=ref["id"], sample_asset_ids=[ref["id"]],
              settings={"design_prompt": body.description, "seed": (a.meta or {}).get("seed")})
    s.add(v)
    s.flush()
    return voice_dict(v)


# Registered after the /voices/design/* routes so "design" is never captured as a voice id.
class PreviewBody(BaseModel):
    text: str = Field("Hello! This is a quick preview of how I sound.", max_length=500)
    language: str | None = None


@router.post("/voices/{voice_id}/preview", tags=["voices"], status_code=202)
def preview_voice(voice_id: str, body: PreviewBody) -> dict[str, Any]:
    v = get_voice(voice_id)

    def run(ctx: JobContext) -> dict[str, Any]:
        p = tts_service.TtsParams(text=body.text, voice_id=v.id, language=body.language or v.language)
        audio, meta = tts_service.synthesize(p, progress=ctx.progress, cancelled=lambda: ctx.cancelled)
        return {"asset": storage.save_array(audio, tts_service.SR, kind="preview", title=f"{v.name} preview", origin="sample", meta=meta)}

    return manager.submit("voice-preview", {"voice_id": voice_id}, run)


@router.post("/voices/{voice_id}/reference", tags=["voices"], status_code=202)
def build_reference(voice_id: str) -> dict[str, Any]:
    """Generate the reference clip that lets a preset voice be used with cloning engines and VC."""
    v = get_voice(voice_id)
    if v.kind != "preset":
        raise HTTPException(400, "Only preset voices need a generated reference")
    return manager.submit("voice-reference", {"voice_id": voice_id}, lambda ctx: {"asset": make_preset_reference(v)})


# --- text to speech ------------------------------------------------------------------------

class TtsBody(BaseModel):
    text: str = Field(..., min_length=1, max_length=100_000)
    voice_id: str
    engine: Literal["kokoro", "chatterbox", "chatterbox-multilingual", "chatterbox-turbo"] | None = None
    language: str = "en"
    speed: float = Field(1.0, ge=0.5, le=2.0)
    exaggeration: float = Field(0.5, ge=0.0, le=2.0)
    cfg_weight: float = Field(0.5, ge=0.0, le=1.0)
    temperature: float = Field(0.8, ge=0.05, le=2.0)
    seed: int | None = Field(None, ge=0)
    split: Literal["sentence", "paragraph"] = "sentence"
    title: str | None = None
    project_id: str | None = None

    def params(self) -> tts_service.TtsParams:
        return tts_service.TtsParams(text=self.text, voice_id=self.voice_id, engine=self.engine, language=self.language, speed=self.speed,
                                     exaggeration=self.exaggeration, cfg_weight=self.cfg_weight, temperature=self.temperature, seed=self.seed, split=self.split)


def _tts_title(text: str) -> str:
    t = " ".join(text.split())
    return t[:70] + ("…" if len(t) > 70 else "")


@router.post("/tts", tags=["text-to-speech"], status_code=202)
def tts(body: TtsBody) -> dict[str, Any]:
    v = get_voice(body.voice_id)
    tts_service.resolve_engine(v, body.engine, body.language)  # validate early

    def run(ctx: JobContext) -> dict[str, Any]:
        audio, meta = tts_service.synthesize(body.params(), progress=ctx.progress, cancelled=lambda: ctx.cancelled)
        ctx.check()
        return {"asset": storage.save_array(audio, tts_service.SR, kind="tts", title=body.title or _tts_title(body.text), project_id=body.project_id, meta=meta)}

    return manager.submit("tts", body.model_dump(), run)


class BatchItem(BaseModel):
    text: str = Field(..., min_length=1, max_length=20_000)
    title: str | None = None
    voice_id: str | None = None


class BatchBody(TtsBody):
    text: str = ""
    items: list[BatchItem] = Field(..., min_length=1, max_length=200)


@router.post("/tts/batch", tags=["text-to-speech"], status_code=202)
def tts_batch(body: BatchBody) -> dict[str, Any]:
    def run(ctx: JobContext) -> dict[str, Any]:
        out = []
        n = len(body.items)
        for i, it in enumerate(body.items):
            ctx.check()
            p = body.params()
            p.text, p.voice_id = it.text, it.voice_id or body.voice_id
            audio, meta = tts_service.synthesize(p, progress=ctx.sub(i / n, (i + 1) / n), cancelled=lambda: ctx.cancelled)
            out.append(storage.save_array(audio, tts_service.SR, kind="tts", title=it.title or _tts_title(it.text), project_id=body.project_id, meta={**meta, "batch_index": i}))
        return {"assets": out}

    return manager.submit("tts-batch", body.model_dump(), run)


@router.post("/tts/stream", tags=["text-to-speech"])
async def tts_stream(body: TtsBody, format: Literal["pcm", "wav"] = "wav") -> StreamingResponse:  # noqa: A002
    """Synchronous streaming: audio bytes are sent as each sentence finishes.

    `wav` streams a WAV header (unknown length) followed by PCM16 mono 24 kHz; `pcm` streams raw PCM16LE.
    """
    get_voice(body.voice_id)
    q: queue.Queue = queue.Queue(maxsize=64)
    stop = threading.Event()

    def produce() -> None:
        try:
            for audio, *_ in tts_service.synthesize_stream(body.params(), cancelled=stop.is_set):
                q.put(A.pcm16_bytes(audio))
        except Exception as e:  # noqa: BLE001
            log.error("tts stream failed: %s", e)
        finally:
            q.put(None)

    threading.Thread(target=produce, daemon=True).start()

    async def gen():  # noqa: ANN202
        if format == "wav":
            yield _wav_header(tts_service.SR)
        try:
            while True:
                chunk = await asyncio.to_thread(q.get)
                if chunk is None:
                    break
                yield chunk
        finally:
            stop.set()

    return StreamingResponse(gen(), media_type="audio/wav" if format == "wav" else "audio/L16;rate=24000;channels=1")


def _wav_header(sr: int) -> bytes:
    import struct

    big = 0xFFFFFFFF - 36
    return b"RIFF" + struct.pack("<I", big + 36) + b"WAVEfmt " + struct.pack("<IHHIIHH", 16, 1, 1, sr, sr * 2, 2, 16) + b"data" + struct.pack("<I", big)


# --- voice conversion ------------------------------------------------------------------

class VcBody(BaseModel):
    source_asset_id: str
    voice_id: str
    isolate_first: bool = False
    project_id: str | None = None


@router.post("/vc", tags=["voice-conversion"], status_code=202)
def voice_convert(body: VcBody) -> dict[str, Any]:
    _require_asset(body.source_asset_id)
    v = get_voice(body.voice_id)

    def run(ctx: JobContext) -> dict[str, Any]:
        if body.isolate_first:
            vocals, _, msr = processing.separate(body.source_asset_id, "htdemucs", ctx.sub(0, 0.35))
            src16 = A.resample(A.to_mono(vocals), msr, 16000)
        else:
            src16, _ = storage.load_asset_audio(body.source_asset_id, sr=16000)
        ref, _ = reference_paths(v)
        out_parts = []
        seg = 16000 * 20  # convert in 20 s windows to bound memory
        n = max(1, int(np.ceil(len(src16) / seg)))
        for i in range(n):
            ctx.progress(0.4 + 0.55 * i / n, f"Converting {i + 1}/{n}…")
            with resources.use("chatterbox-vc", ctx.sub(0.35, 0.4)) as e:
                e.set_target(ref)
                out_parts.append(A.fade_edges(e.convert_array(src16[i * seg:(i + 1) * seg]), 24000, 4))
        audio = np.concatenate(out_parts)
        title = processing.storage_title(body.source_asset_id)
        return {"asset": storage.save_array(audio, 24000, kind="vc", title=f"{title} → {v.name}", project_id=body.project_id,
                                            meta={"voice_id": v.id, "voice_name": v.name, "source": body.source_asset_id, "engine": "chatterbox-vc"})}

    return manager.submit("vc", body.model_dump(), run)


# --- speech to text & audio intelligence ---------------------------------------------------

class SttBody(BaseModel):
    asset_id: str
    language: str | None = None
    model_size: Literal["tiny", "base", "small", "medium", "large-v3-turbo"] | None = None
    task: Literal["transcribe", "translate"] = "transcribe"
    word_timestamps: bool = True
    diarize: bool = False
    num_speakers: int | None = Field(None, ge=1, le=12)
    project_id: str | None = None


@router.post("/stt", tags=["speech-to-text"], status_code=202)
def stt(body: SttBody) -> dict[str, Any]:
    _require_asset(body.asset_id)
    return manager.submit("stt", body.model_dump(), processing.stt_job)


class DiarizeBody(BaseModel):
    asset_id: str
    num_speakers: int | None = Field(None, ge=1, le=12)


@router.post("/diarize", tags=["speech-to-text"], status_code=202)
def diarize(body: DiarizeBody) -> dict[str, Any]:
    _require_asset(body.asset_id)
    return manager.submit("diarize", body.model_dump(), processing.diarize_job)


class IsolateBody(BaseModel):
    asset_id: str
    model: Literal["htdemucs", "htdemucs_ft"] = "htdemucs"
    project_id: str | None = None


@router.post("/audio/isolate", tags=["audio"], status_code=202)
def isolate(body: IsolateBody) -> dict[str, Any]:
    _require_asset(body.asset_id)
    return manager.submit("isolate", body.model_dump(), processing.isolate_job)


class EnhanceBody(BaseModel):
    asset_id: str
    denoise: bool = True
    denoise_strength: float = Field(0.85, ge=0.0, le=1.0)
    normalize: bool = True
    target_lufs: float = Field(-16, ge=-40, le=-5)
    highpass: bool = True
    trim_silence: bool = False
    project_id: str | None = None


@router.post("/audio/enhance", tags=["audio"], status_code=202)
def enhance(body: EnhanceBody) -> dict[str, Any]:
    _require_asset(body.asset_id)
    return manager.submit("enhance", body.model_dump(), processing.enhance_job)


class SfxBody(BaseModel):
    prompt: str = Field(..., min_length=3, max_length=500)
    negative_prompt: str = "low quality, distorted"
    duration: float = Field(5, ge=1, le=20)
    steps: int = Field(100, ge=10, le=250)
    variants: int = Field(1, ge=1, le=4)
    seed: int | None = Field(None, ge=0)
    project_id: str | None = None


@router.post("/sfx", tags=["sound-effects"], status_code=202)
def sfx(body: SfxBody) -> dict[str, Any]:
    return manager.submit("sfx", body.model_dump(), processing.sfx_job)


class EditBody(BaseModel):
    asset_id: str
    ops: list[dict[str, Any]] = Field(..., min_length=1, max_length=100)
    project_id: str | None = None


@router.post("/audio/edit", tags=["audio"], status_code=202)
def edit(body: EditBody) -> dict[str, Any]:
    _require_asset(body.asset_id)
    return manager.submit("edit", body.model_dump(), processing.edit_job, pool="cpu")


class MergeBody(BaseModel):
    asset_ids: list[str] = Field(..., min_length=2, max_length=100)
    crossfade: float = Field(0, ge=0, le=10)
    gap: float = Field(0, ge=0, le=10)
    project_id: str | None = None


@router.post("/audio/merge", tags=["audio"], status_code=202)
def merge(body: MergeBody) -> dict[str, Any]:
    for a in body.asset_ids:
        _require_asset(a)
    return manager.submit("merge", body.model_dump(), processing.merge_job, pool="cpu")


class ConvertBody(BaseModel):
    asset_id: str
    format: Literal["wav", "mp3", "flac", "ogg", "m4a"] = "mp3"
    sample_rate: int | None = Field(None, ge=8000, le=192000)
    channels: Literal[1, 2] | None = None
    bitrate: str | None = Field(None, pattern=r"^\d{2,3}k$")
    project_id: str | None = None


@router.post("/audio/convert", tags=["audio"], status_code=202)
def convert(body: ConvertBody) -> dict[str, Any]:
    _require_asset(body.asset_id)
    return manager.submit("convert", body.model_dump(), processing.convert_job, pool="cpu")


# --- dubbing & subtitles -------------------------------------------------------------------

class DubAnalyze(BaseModel):
    asset_id: str
    source_language: str | None = None
    target_language: str
    diarize: bool = True
    project_id: str | None = None


class DubSegment(BaseModel):
    start: float = Field(..., ge=0)
    end: float = Field(..., ge=0)
    speaker: str | None = None
    text: str = ""
    translation: str = ""


class DubRender(BaseModel):
    asset_id: str
    target_language: str
    segments: list[DubSegment] = Field(..., min_length=1)
    voice_assignments: dict[str, str] = {}
    keep_background: bool = True
    burn_subtitles: bool = False
    project_id: str | None = None


class DubAuto(BaseModel):
    asset_id: str
    source_language: str | None = None
    target_language: str
    voice_id: str | None = None
    keep_background: bool = True
    burn_subtitles: bool = True
    project_id: str | None = None


@router.post("/dubbing/analyze", tags=["dubbing"], status_code=202)
def dub_analyze(body: DubAnalyze) -> dict[str, Any]:
    _require_asset(body.asset_id)
    return manager.submit("dub-analyze", body.model_dump(), dubbing.analyze_job)


@router.post("/dubbing/render", tags=["dubbing"], status_code=202)
def dub_render(body: DubRender) -> dict[str, Any]:
    _require_asset(body.asset_id)
    for vid in body.voice_assignments.values():
        if vid and vid != "clone":
            get_voice(vid)
    return manager.submit("dub-render", body.model_dump(), dubbing.render_job)


@router.post("/dubbing/auto", tags=["dubbing"], status_code=202)
def dub_auto(body: DubAuto) -> dict[str, Any]:
    _require_asset(body.asset_id)
    if body.voice_id:
        get_voice(body.voice_id)
    return manager.submit("dub-auto", body.model_dump(), dubbing.auto_job)


class SubtitleBody(BaseModel):
    asset_id: str
    language: str | None = None
    translate_to: str | None = None
    burn_in: bool = False
    max_chars: int = Field(42, ge=20, le=100)
    model_size: Literal["tiny", "base", "small", "medium", "large-v3-turbo"] | None = None
    project_id: str | None = None


@router.post("/subtitles", tags=["dubbing"], status_code=202)
def subtitles(body: SubtitleBody) -> dict[str, Any]:
    _require_asset(body.asset_id)
    return manager.submit("subtitles", body.model_dump(), dubbing.subtitles_job)


# --- agents --------------------------------------------------------------------------------

class AgentBody(BaseModel):
    name: str = Field(..., min_length=1, max_length=200)
    description: str = ""
    system_prompt: str = Field("", max_length=20_000)
    first_message: str = Field("", max_length=1000)
    voice_id: str | None = None
    llm_model: str = ""
    language: str = "en"
    temperature: float = Field(0.7, ge=0, le=2)


def agent_dict(a: Agent) -> dict[str, Any]:
    return {"id": a.id, "name": a.name, "description": a.description, "system_prompt": a.system_prompt, "first_message": a.first_message,
            "voice_id": a.voice_id, "llm_model": a.llm_model or llm.default_model(), "language": a.language, "temperature": a.temperature,
            "created_at": iso(a.created_at)}


@router.get("/agents", tags=["agents"])
def list_agents(s: Session = Depends(get_session)) -> list[dict[str, Any]]:
    return [agent_dict(a) for a in s.query(Agent).order_by(Agent.created_at.desc())]


@router.post("/agents", tags=["agents"], status_code=201)
def create_agent(body: AgentBody, s: Session = Depends(get_session)) -> dict[str, Any]:
    if body.voice_id:
        get_voice(body.voice_id)
    a = Agent(**body.model_dump())
    s.add(a)
    s.flush()
    return agent_dict(a)


@router.get("/agents/{agent_id}", tags=["agents"])
def get_agent(agent_id: str, s: Session = Depends(get_session)) -> dict[str, Any]:
    a = s.get(Agent, agent_id)
    if not a:
        raise HTTPException(404, "Agent not found")
    return agent_dict(a)


@router.patch("/agents/{agent_id}", tags=["agents"])
def patch_agent(agent_id: str, body: AgentBody, s: Session = Depends(get_session)) -> dict[str, Any]:
    a = s.get(Agent, agent_id)
    if not a:
        raise HTTPException(404, "Agent not found")
    for k, v in body.model_dump().items():
        setattr(a, k, v)
    return agent_dict(a)


@router.delete("/agents/{agent_id}", tags=["agents"], status_code=204)
def delete_agent(agent_id: str, s: Session = Depends(get_session)) -> None:
    a = s.get(Agent, agent_id)
    if not a:
        raise HTTPException(404, "Agent not found")
    s.delete(a)


def conversation_dict(c: Conversation) -> dict[str, Any]:
    return {"id": c.id, "agent_id": c.agent_id, "title": c.title, "messages": c.messages or [], "created_at": iso(c.created_at)}


@router.get("/conversations", tags=["agents"])
def list_conversations(agent_id: str | None = None, limit: int = 200, s: Session = Depends(get_session)) -> list[dict[str, Any]]:
    q = s.query(Conversation)
    if agent_id:
        q = q.filter(Conversation.agent_id == agent_id)
    return [conversation_dict(c) for c in q.order_by(Conversation.created_at.desc()).limit(limit)]


@router.get("/conversations/{cid}", tags=["agents"])
def get_conversation(cid: str, s: Session = Depends(get_session)) -> dict[str, Any]:
    c = s.get(Conversation, cid)
    if not c:
        raise HTTPException(404, "Conversation not found")
    return conversation_dict(c)


@router.delete("/conversations/{cid}", tags=["agents"], status_code=204)
def delete_conversation(cid: str, s: Session = Depends(get_session)) -> None:
    c = s.get(Conversation, cid)
    if not c:
        raise HTTPException(404, "Conversation not found")
    s.delete(c)
