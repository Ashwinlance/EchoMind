"""Text-to-speech orchestration shared by jobs, HTTP streaming and WebSocket streaming."""
from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any, Callable, Iterator

import numpy as np
from fastapi import HTTPException

from .. import audio as A
from ..db import Voice
from ..engines import resources
from ..engines.chatterbox_engine import MTL_LANGUAGES
from ..engines.kokoro_engine import LANGUAGES as KOKORO_LANGUAGES
from .voices import get_voice, reference_paths

log = logging.getLogger(__name__)

SR = 24000
CLONING_ENGINES = ("chatterbox", "chatterbox-multilingual", "chatterbox-turbo")


@dataclass
class TtsParams:
    text: str
    voice_id: str
    engine: str | None = None
    language: str = "en"
    speed: float = 1.0
    exaggeration: float = 0.5
    cfg_weight: float = 0.5
    temperature: float = 0.8
    seed: int | None = None
    split: str = "sentence"


def engine_catalog() -> list[dict[str, Any]]:
    out = []
    notes = {
        "kokoro": "Fastest. Preset voices with speed control; no emotion controls.",
        "chatterbox": "Best English quality. Emotion & stability controls. Works with every voice.",
        "chatterbox-multilingual": "23 languages with any voice. Emotion & stability controls.",
        "chatterbox-turbo": "Low-latency English cloning. Supports [laugh], [sigh], [cough] tags.",
    }
    for eid in ("kokoro", *CLONING_ENGINES):
        e = resources.get(eid)
        caps = e.info.capabilities
        out.append({
            "id": eid, "name": e.info.name, "status": e.status(), "languages": e.info.languages,
            "supports_cloned_voices": eid != "kokoro", "supports_preset_voices": True,
            "controls": {"speed": True, "emotion": bool(caps.get("emotion")), "stability": bool(caps.get("stability")),
                         "temperature": eid != "kokoro", "seed": eid != "kokoro"},
            "license": e.info.license, "note": notes[eid],
        })
    return out


def resolve_engine(voice: Voice, requested: str | None, language: str) -> str:
    if requested == "kokoro" or (not requested and voice.kind == "preset"):
        if voice.kind != "preset":
            raise HTTPException(422, "Kokoro only supports preset voices; choose a Chatterbox model for cloned voices")
        if language not in KOKORO_LANGUAGES:
            raise HTTPException(422, f"Kokoro does not support '{language}'. Use Chatterbox Multilingual.")
        return "kokoro"
    if requested in CLONING_ENGINES:
        eid = requested
        if eid in ("chatterbox", "chatterbox-turbo") and language != "en":
            eid = "chatterbox-multilingual"
    else:
        eid = "chatterbox" if language == "en" else "chatterbox-multilingual"
    if eid == "chatterbox-multilingual" and language not in MTL_LANGUAGES:
        raise HTTPException(422, f"Language '{language}' is not supported by Chatterbox Multilingual")
    return eid


def synthesize_stream(p: TtsParams, progress: Callable[[float, str | None], None] | None = None,
                      cancelled: Callable[[], bool] | None = None) -> Iterator[tuple[np.ndarray, int, int, str]]:
    """Yield (audio_chunk_24k, index, total, text) per text chunk, including trailing pauses."""
    if not p.text.strip():
        raise HTTPException(422, "Text is empty")
    voice = get_voice(p.voice_id)
    eid = resolve_engine(voice, p.engine, p.language)
    max_chars = 400 if eid == "kokoro" else 260
    chunks = A.chunk_text(p.text, p.split, max_chars=max_chars)
    total = len(chunks)
    ref = extras = None
    if eid != "kokoro":
        if progress:
            progress(0.0, "Preparing voice…")
        ref, extras = reference_paths(voice)
    for i, (chunk, para_end) in enumerate(chunks):
        if cancelled and cancelled():
            return
        with resources.use(eid, progress) as e:
            if progress:
                progress(i / total, f"Generating {i + 1}/{total}: {chunk[:48]}…" if len(chunk) > 48 else f"Generating {i + 1}/{total}: {chunk}")
            if eid == "kokoro":
                audio = e.synthesize(chunk, voice.settings["kokoro_voice"], p.language, p.speed)
            else:
                e.prepare(ref, extras, exaggeration=p.exaggeration, voice_id=voice.id)
                seed = None if p.seed is None else p.seed + i
                audio = e.generate(chunk, language=p.language, exaggeration=p.exaggeration, cfg_weight=p.cfg_weight,
                                   temperature=p.temperature, seed=seed)
        if eid != "kokoro" and abs(p.speed - 1.0) > 0.01:
            audio = A.time_stretch(audio, SR, p.speed)
        audio = A.fade_edges(_trim_silence(audio), SR, 5)
        pause = 0.45 if para_end and i < total - 1 else (0.14 if i < total - 1 else 0.0)
        yield np.concatenate([audio, A.silence(pause / max(0.5, p.speed), SR)]), i, total, chunk


def _trim_silence(audio: np.ndarray, thresh: float = 0.01, pad: int = int(0.04 * SR)) -> np.ndarray:
    idx = np.flatnonzero(np.abs(audio) > thresh)
    if not len(idx):
        return audio
    return audio[max(0, idx[0] - pad): min(len(audio), idx[-1] + pad)]


def synthesize(p: TtsParams, progress=None, cancelled=None) -> tuple[np.ndarray, dict[str, Any]]:  # noqa: ANN001
    parts = [a for a, *_ in synthesize_stream(p, progress, cancelled)]
    audio = np.concatenate(parts) if parts else np.zeros(0, dtype=np.float32)
    voice = get_voice(p.voice_id)
    meta = {"voice_id": voice.id, "voice_name": voice.name, "engine": resolve_engine(voice, p.engine, p.language), "language": p.language,
            "text": p.text[:2000], "speed": p.speed, "exaggeration": p.exaggeration, "cfg_weight": p.cfg_weight,
            "temperature": p.temperature, "seed": p.seed}
    return audio, meta
