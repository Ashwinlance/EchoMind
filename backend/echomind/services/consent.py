"""Consent-recording analysis for voice cloning.

The policy is unchanged and enforced server-side on every clone (see voices.verify_consent):
  * statement match  >= 0.55  (character similarity of the normalized transcript vs. the statement)
  * speaker name     >= 0.60  (every name token must be heard, fuzzy)
  * same speaker     >= 0.35  (ECAPA cosine similarity between consent audio and the samples)
A blank transcript can never pass. This module adds the diagnostics that explain *why* a recording
fails (silent microphone, too short, too quiet, unintelligible, missing words, missing name) and a
word-by-word view of which parts of the statement were heard.
"""
from __future__ import annotations

import difflib
import re
from typing import Any

import numpy as np

from .. import settings_store
from ..engines import resources

SR = 16000
STATEMENT_THRESHOLD = 0.55
NAME_THRESHOLD = 0.60
SPEAKER_THRESHOLD = 0.35
MIN_SECONDS = 3.0
SILENT_DBFS = -60.0
QUIET_DBFS = -40.0

_WORD = re.compile(r"[\w']+", re.UNICODE)


def _norm_token(t: str) -> str:
    return t.lower().replace("’", "'").replace("‘", "'").strip("'")


def norm_words(text: str) -> list[str]:
    return [w for w in (_norm_token(m.group()) for m in _WORD.finditer(text or "")) if w]


def _db(x: float) -> float:
    return float(20 * np.log10(max(x, 1e-12)))


def audio_quality(audio16: np.ndarray) -> dict[str, Any]:
    n = len(audio16)
    peak = float(np.max(np.abs(audio16))) if n else 0.0
    rms = float(np.sqrt(np.mean(np.square(audio16)))) if n else 0.0
    q: dict[str, Any] = {
        "duration": round(n / SR, 2), "peak_dbfs": round(_db(peak), 1), "rms_dbfs": round(_db(rms), 1),
        "nonzero_fraction": round(float(np.count_nonzero(np.abs(audio16) > 1e-6)) / n, 4) if n else 0.0,
        "clipped_fraction": round(float(np.count_nonzero(np.abs(audio16) >= 0.999)) / n, 4) if n else 0.0,
    }
    if n == 0 or q["peak_dbfs"] < SILENT_DBFS:
        q["status"] = "silent"
    elif q["duration"] < MIN_SECONDS:
        q["status"] = "too_short"
    elif q["peak_dbfs"] < QUIET_DBFS:
        q["status"] = "too_quiet"
    else:
        q["status"] = "ok"
    return q


def _normalize_gain(audio16: np.ndarray, max_gain_db: float = 30.0) -> np.ndarray:
    peak = float(np.max(np.abs(audio16))) if len(audio16) else 0.0
    if peak <= 1e-9:
        return audio16
    gain = min(0.9 / peak, 10 ** (max_gain_db / 20))
    return (audio16 * gain).astype(np.float32)


def transcribe(audio16: np.ndarray, quality: dict[str, Any], progress=None) -> dict[str, Any]:  # noqa: ANN001
    if quality["status"] == "silent":
        return {"text": "", "speech_seconds": 0.0, "vad_retry": False}
    from ..engines.diarization import speech_regions

    x = _normalize_gain(audio16)
    speech = sum(e - s for s, e in speech_regions(x))
    size = settings_store.get("whisper_default_model")
    with resources.use(f"whisper-{size}", progress) as w:
        text = w.transcribe(x, language="en", word_timestamps=False, vad=True)["text"].strip()
        retried = False
        if not text:  # VAD can drop quiet speech: retry once on the full clip (still must yield real words)
            text = w.transcribe(x, language="en", word_timestamps=False, vad=False)["text"].strip()
            retried = True
    return {"text": text, "speech_seconds": round(speech, 2), "vad_retry": retried}


def compare_statement(heard: str, statement: str) -> dict[str, Any]:
    heard_w, exp_w = norm_words(heard), norm_words(statement)
    # decision metric (unchanged): character similarity of the normalized word sequences
    score = difflib.SequenceMatcher(None, " ".join(heard_w), " ".join(exp_w)).ratio() if heard_w else 0.0
    # explanation: which statement words were heard (alignment tolerant to splits/merges/misspellings)
    matched = [False] * len(exp_w)
    sm = difflib.SequenceMatcher(None, exp_w, heard_w, autojunk=False)
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag == "equal":
            for k in range(i1, i2):
                matched[k] = True
        elif tag == "replace":
            if difflib.SequenceMatcher(None, "".join(exp_w[i1:i2]), "".join(heard_w[j1:j2])).ratio() >= 0.85:
                for k in range(i1, i2):
                    matched[k] = True
            else:
                for k in range(i1, i2):
                    matched[k] = any(difflib.SequenceMatcher(None, exp_w[k], h).ratio() >= 0.8 for h in heard_w[j1:j2])
    originals = [m.group() for m in _WORD.finditer(statement or "") if _norm_token(m.group())]
    words = [{"word": o, "heard": bool(h)} for o, h in zip(originals, matched)]
    return {"score": round(score, 3), "words": words, "missing": [w["word"] for w in words if not w["heard"]],
            "coverage": round(sum(matched) / len(matched), 3) if matched else 0.0}


def compare_name(heard: str, speaker_name: str) -> dict[str, Any]:
    heard_w = norm_words(heard)
    # also compare against adjacent pairs, so a name split by the transcriber ("mc donald") still matches
    candidates = heard_w + [a + b for a, b in zip(heard_w, heard_w[1:])]
    tokens = []
    for t in norm_words(speaker_name):
        best, best_h = 0.0, ""
        for h in candidates:
            r = difflib.SequenceMatcher(None, t, h).ratio()
            if r > best:
                best, best_h = r, h
        tokens.append({"token": t, "best_match": best_h, "score": round(best, 3), "heard": best >= NAME_THRESHOLD})
    score = min((t["score"] for t in tokens), default=0.0)
    return {"score": round(score, 3), "tokens": tokens}


def analyze(audio16: np.ndarray, statement: str, speaker_name: str, sample_audio16: list[np.ndarray] | None = None,
            progress=None) -> dict[str, Any]:  # noqa: ANN001
    """Full consent analysis. `passed` is True only if every policy check genuinely passes."""
    quality = audio_quality(audio16)
    tr = transcribe(audio16, quality, progress)
    stmt = compare_statement(tr["text"], statement)
    name = compare_name(tr["text"], speaker_name)
    report: dict[str, Any] = {
        "audio": {**quality, "speech_seconds": tr["speech_seconds"]}, "transcript": tr["text"], "vad_retry": tr["vad_retry"],
        "statement": stmt, "name": name, "speaker_similarity": None,
        "thresholds": {"statement": STATEMENT_THRESHOLD, "name": NAME_THRESHOLD, "speaker": SPEAKER_THRESHOLD},
    }
    problems: list[str] = []
    warnings: list[str] = []
    st = quality["status"]
    if st == "silent":
        problems.append(
            "the consent recording is silent (peak level {0} dBFS{1}) - your microphone delivered no sound. Check Windows "
            "Settings > Privacy & security > Microphone (allow access for your browser), the selected input device and any "
            "mute switch, then record again".format(quality["peak_dbfs"], ", every sample is zero" if quality["nonzero_fraction"] == 0 else ""))
    elif st == "too_short":
        problems.append(f"the consent recording is only {quality['duration']:.1f}s long - read the whole statement (about 8-12 seconds)")
    elif st == "too_quiet":  # a warning only: quiet but intelligible consent still satisfies the policy
        warnings.append(f"the consent recording is very quiet (peak {quality['peak_dbfs']} dBFS) - move closer to the microphone or raise its input volume")
    if st != "silent" and not tr["text"]:
        problems.append("speech-to-text recognized no words in the consent recording" +
                        (" although sound was detected - speak clearly, closer to the microphone, with less background noise" if tr["speech_seconds"] > 0
                         else " - no speech was detected, only noise"))
    if tr["text"] and stmt["score"] < STATEMENT_THRESHOLD:
        missing = ", ".join(stmt["missing"][:12]) + ("…" if len(stmt["missing"]) > 12 else "")
        problems.append(f"the recording does not match the consent statement (match {stmt['score']:.0%}, at least "
                        f"{STATEMENT_THRESHOLD:.0%} required; missing: {missing}; heard: “{tr['text'][:160]}”)")
    if name["score"] < NAME_THRESHOLD and tr["text"]:  # with no words at all, the cause above is the actionable message
        miss = [t for t in name["tokens"] if not t["heard"]]
        detail = "; ".join(f"“{t['token']}” (closest heard: “{t['best_match'] or 'nothing'}”)" for t in miss) if miss else ""
        problems.append(f"the speaker's name “{speaker_name}” was not heard in the recording" + (f" - {detail}" if detail and tr["text"] else ""))
    if sample_audio16:
        from .voices import _speech_only

        samples = np.concatenate([s[: SR * 20] for s in sample_audio16 if len(s)])
        if st != "silent" and len(samples) > SR:
            with resources.use("ecapa") as spk:
                sim = spk.similarity(_speech_only(audio16), _speech_only(samples))
            report["speaker_similarity"] = round(sim, 3)
            if sim < SPEAKER_THRESHOLD:
                problems.append(f"the consent voice does not match the voice samples (similarity {sim:.2f}, at least "
                                f"{SPEAKER_THRESHOLD:.2f} required; the same person must record both)")
    # never pass without a real transcript, a statement match and the name
    report["passed"] = bool(tr["text"]) and stmt["score"] >= STATEMENT_THRESHOLD and name["score"] >= NAME_THRESHOLD and \
        st not in ("silent", "too_short") and not problems
    report["problems"] = problems
    report["warnings"] = warnings
    return report
