"""Voice library: presets, reference audio, instant/professional cloning and consent verification."""
from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

import numpy as np
from fastapi import HTTPException

from .. import audio as A
from .. import storage
from ..db import Voice, iso, now, session_scope
from ..engines import resources
from ..engines.kokoro_engine import PRESETS

log = logging.getLogger(__name__)

REFERENCE_TEXT = {
    "en": "Hello there. I'm reading this passage so you can hear how my voice sounds. I speak clearly, at a natural pace, "
          "with a little warmth and expression. Thanks for listening, and I hope you enjoy the rest of the recording.",
    "es": "Hola. Estoy leyendo este texto para que puedas escuchar cómo suena mi voz, con claridad y a un ritmo natural. Gracias por escuchar.",
    "fr": "Bonjour. Je lis ce passage pour que vous puissiez entendre ma voix, claire et naturelle. Merci de votre écoute.",
    "hi": "नमस्ते। मैं यह अंश पढ़ रही हूँ ताकि आप सुन सकें कि मेरी आवाज़ कैसी लगती है। मैं साफ़ और स्वाभाविक गति से बोलती हूँ। सुनने के लिए धन्यवाद।",
    "it": "Ciao. Sto leggendo questo testo per farti sentire come suona la mia voce, chiara e naturale. Grazie per l'ascolto.",
    "pt": "Olá. Estou lendo este texto para que você possa ouvir como soa a minha voz, clara e natural. Obrigado por ouvir.",
    "ja": "こんにちは。私の声がどのように聞こえるか、この文章を読んでいます。聞いてくれてありがとう。",
    "zh": "你好。我正在朗读这段文字，让你听听我的声音。谢谢你的聆听。",
}


def voice_dict(v: Voice) -> dict[str, Any]:
    return {
        "id": v.id, "name": v.name, "description": v.description, "engine": v.engine, "kind": v.kind, "language": v.language,
        "gender": v.gender, "accent": v.accent, "tags": v.tags or [], "category": v.category, "favorite": v.favorite,
        "preview_asset_id": v.preview_asset_id, "sample_asset_ids": v.sample_asset_ids or [], "consent": v.consent,
        "settings": v.settings or {}, "created_at": iso(v.created_at),
    }


def seed_presets() -> None:
    with session_scope() as s:
        existing = {v.id for v in s.query(Voice.id).filter(Voice.kind == "preset")}
        for vid, name, gender, accent, lang, desc in PRESETS:
            pid = f"kokoro:{vid}"
            if pid in existing:
                continue
            s.add(Voice(
                id=pid, name=name, description=desc, engine="kokoro", kind="preset", language=lang, gender=gender, accent=accent,
                tags=[gender, accent.lower()], category="preset", settings={"kokoro_voice": vid},
            ))


def get_voice(voice_id: str) -> Voice:
    with session_scope() as s:
        v = s.get(Voice, voice_id)
        if not v:
            raise HTTPException(404, f"Voice '{voice_id}' not found")
        s.expunge(v)
        return v


def reference_paths(voice: Voice) -> tuple[Path, list[Path]]:
    """Reference clip for cloning engines (+ extra samples for professional voices).

    Preset voices get a reference generated once with Kokoro, so every preset can also be
    used with Chatterbox (emotion control, multilingual, voice conversion target).
    """
    if not voice.preview_asset_id:
        if voice.kind != "preset":
            raise HTTPException(422, f"Voice '{voice.name}' has no reference audio")
        make_preset_reference(voice)
        voice = get_voice(voice.id)
    ref = storage.asset_path(voice.preview_asset_id)
    extras: list[Path] = []
    if voice.kind == "professional":
        for aid in voice.sample_asset_ids or []:
            try:
                extras.append(storage.asset_path(aid))
            except HTTPException:
                pass
    return ref, extras


def make_preset_reference(voice: Voice) -> dict[str, Any]:
    kv = (voice.settings or {}).get("kokoro_voice")
    text = REFERENCE_TEXT.get(voice.language, REFERENCE_TEXT["en"])
    with resources.use("kokoro") as k:
        audio = k.synthesize(text, kv, voice.language, 1.0)
    asset = storage.save_array(audio, 24000, kind="reference", title=f"{voice.name} reference", origin="sample",
                               meta={"voice_id": voice.id, "generated_by": "kokoro"})
    with session_scope() as s:
        v = s.get(Voice, voice.id)
        v.preview_asset_id = asset["id"]
    return asset


# --- sample preparation ------------------------------------------------------------

def _speech_only(audio16: np.ndarray) -> np.ndarray:
    from ..engines.diarization import speech_regions

    regions = speech_regions(audio16)
    if not regions:
        return audio16
    gap = np.zeros(int(0.12 * 16000), dtype=np.float32)
    parts: list[np.ndarray] = []
    for s, e in regions:
        parts += [audio16[int(s * 16000):int(e * 16000)], gap]
    return np.concatenate(parts[:-1])


def _snr_db(audio16: np.ndarray) -> float:
    from ..engines.diarization import speech_regions

    regions = speech_regions(audio16)
    mask = np.zeros(len(audio16), dtype=bool)
    for s, e in regions:
        mask[int(s * 16000):int(e * 16000)] = True
    sp, nz = audio16[mask], audio16[~mask]
    if len(sp) == 0:
        return 0.0
    if len(nz) < 1600:
        return 40.0
    return float(10 * np.log10((np.mean(sp ** 2) + 1e-10) / (np.mean(nz ** 2) + 1e-10)))


def prepare_samples(sample_ids: list[str], professional: bool) -> tuple[np.ndarray, list[np.ndarray], dict[str, Any]]:
    """Clean samples and build the reference clip (24 kHz).

    Instant: the first ~15 s of speech from the first sample.
    Professional: samples ranked by SNR; light denoising for noisy ones; the best speech
    segments are concatenated into a ~12 s reference; every cleaned sample is kept for
    speaker-embedding averaging.
    """
    cleaned: list[tuple[float, np.ndarray]] = []
    report: list[dict[str, Any]] = []
    for aid in sample_ids:
        a16, _ = storage.load_asset_audio(aid, sr=16000)
        if len(a16) < 16000 * 2:
            raise HTTPException(422, "Each voice sample must contain at least 2 seconds of audio")
        snr = _snr_db(a16)
        a24, _ = storage.load_asset_audio(aid, sr=24000)
        if professional and snr < 18:
            from ..engines.audio_engines import spectral_gate

            a24 = spectral_gate(a24, 24000, 0.6)
        speech = _speech_only(A.resample(a24, 24000, 16000))
        speech24 = A.resample(speech, 16000, 24000)
        speech24 = A.peak_normalize(speech24, 0.9)
        cleaned.append((snr, speech24))
        report.append({"asset_id": aid, "snr_db": round(snr, 1), "speech_seconds": round(len(speech24) / 24000, 1)})
    total_speech = sum(len(c) for _, c in cleaned) / 24000
    if total_speech < 5:
        raise HTTPException(422, f"Only {total_speech:.1f}s of speech found across samples; provide at least 5–10 seconds of clear speech")
    if professional:
        cleaned.sort(key=lambda x: -x[0])
    budget = int((12 if professional else 15) * 24000)
    ref_parts: list[np.ndarray] = []
    used = 0
    for _, c in cleaned:
        take = c[: budget - used]
        ref_parts += [take, np.zeros(int(0.15 * 24000), dtype=np.float32)]
        used += len(take)
        if used >= budget or not professional:
            break
    reference = np.concatenate(ref_parts[:-1])
    return reference, [c for _, c in cleaned], {"samples": report, "speech_seconds": round(total_speech, 1)}


# --- consent verification ------------------------------------------------------------


def verify_consent(consent_asset_id: str, statement: str, speaker_name: str, sample_ids: list[str], progress=None) -> dict[str, Any]:  # noqa: ANN001
    """Check the consent recording says the statement and is spoken by the same person as the samples.

    Policy (unchanged): statement match >= 0.55, speaker name >= 0.6, speaker similarity >= 0.35,
    and a real (non-blank) transcript. See services/consent.py for the analysis and diagnostics.
    """
    from . import consent

    audio16, _ = storage.load_asset_audio(consent_asset_id, sr=16000)
    samples16 = [storage.load_asset_audio(a, sr=16000)[0] for a in sample_ids]
    report = consent.analyze(audio16, statement, speaker_name, samples16, progress=progress)
    if not report["passed"]:
        raise HTTPException(422, "Consent verification failed: " + "; ".join(report["problems"] or ["the recording did not pass verification"]) + ".")
    return {
        "transcript": report["transcript"], "statement_match": report["statement"]["score"], "name_match": report["name"]["score"],
        "speaker_similarity": report["speaker_similarity"], "audio": report["audio"], "missing_words": report["statement"]["missing"],
    }


def create_clone(ctx, *, name: str, description: str, language: str, mode: str, gender: str | None, accent: str | None,  # noqa: ANN001
                 sample_ids: list[str], consent_asset_id: str, speaker_name: str, relationship: str, statement: str) -> dict[str, Any]:
    professional = mode == "professional"
    if professional and len(sample_ids) < 3:
        raise HTTPException(422, "Professional cloning needs at least 3 samples")
    ctx.progress(0.05, "Verifying consent recording…")
    verification = verify_consent(consent_asset_id, statement, speaker_name, sample_ids, progress=ctx.sub(0.05, 0.45))
    ctx.progress(0.5, "Cleaning and analysing samples…")
    reference, cleaned, report = prepare_samples(sample_ids, professional)
    ref_asset = storage.save_array(reference, 24000, kind="reference", title=f"{name} reference", origin="sample")
    extra_ids: list[str] = []
    if professional:
        for i, c in enumerate(cleaned):
            extra_ids.append(storage.save_array(c, 24000, kind="voice-sample", title=f"{name} sample {i + 1} (cleaned)", origin="sample")["id"])
    with session_scope() as s:
        v = Voice(
            name=name, description=description, engine="chatterbox", kind=mode, language=language, gender=gender or None,
            accent=accent or None, tags=[t for t in [gender, accent, mode] if t], category="cloned",
            preview_asset_id=ref_asset["id"], sample_asset_ids=extra_ids or list(sample_ids),
            consent={
                "speaker_name": speaker_name, "relationship": relationship, "statement": statement, "attested": True,
                "consent_asset_id": consent_asset_id, "created_at": iso(now()), "verification": verification,
            },
            settings={"preparation": report},
        )
        s.add(v)
        s.flush()
        vid = v.id
    # warm the conditionals cache so the first generation is fast
    ctx.progress(0.8, "Building voice profile…")
    voice = get_voice(vid)
    ref, extras = reference_paths(voice)
    engine_id = "chatterbox" if language == "en" else "chatterbox-multilingual"
    with resources.use(engine_id, ctx.sub(0.8, 0.95)) as e:
        e.prepare(ref, extras, voice_id=vid)
    return {"voice": voice_dict(get_voice(vid)), "verification": verification, "preparation": report}
