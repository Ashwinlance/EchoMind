"""Auxiliary environment (AudioLDM 2, Parler-TTS) and consent-verification tests.

Model-free tests run by default; real inference is marked `models` (pytest -m models).
Synthetic speech comes from EchoMind's own Kokoro preset voices (no real person's voice is used).
"""
from __future__ import annotations

import io
import os
import subprocess
import time
from pathlib import Path

import numpy as np
import pytest
import soundfile as sf

from echomind import audio as A
from echomind import venvtools
from echomind.config import BACKEND_DIR

from .conftest import WEB, run_job, upload_array, wait_job

AUX = BACKEND_DIR / ".venv-aux"
NAME = "Lance Morgan"
STATEMENT = f"I, {NAME}, confirm that this is my voice and I consent to EchoMind creating a synthetic copy of it for my personal use."


# --- auxiliary environment (no models) ------------------------------------------------------------

def test_venv_interpreter_resolution_and_fallback(tmp_path):
    """A venv whose python.exe launcher is missing is run through the base interpreter in pyvenv.cfg."""
    if os.name != "nt":
        pytest.skip("launcher fallback is Windows-specific")
    vp = venvtools.find_venv_python(AUX)
    assert vp is not None, "auxiliary environment not found"
    ok, prefix = venvtools.verify(vp)
    assert ok, prefix
    # a throwaway venv that has pyvenv.cfg + site-packages but NO launcher
    home = venvtools.read_pyvenv_cfg(AUX)["home"]
    fake = tmp_path / "fakevenv"
    (fake / "Scripts").mkdir(parents=True)
    (fake / "Lib" / "site-packages").mkdir(parents=True)
    (fake / "pyvenv.cfg").write_text(f"home = {home}\ninclude-system-site-packages = false\nversion_info = 3.11\n", encoding="utf-8")
    fvp = venvtools.find_venv_python(fake)
    assert fvp is not None and not fvp.via_launcher and fvp.env["__PYVENV_LAUNCHER__"].endswith("python.exe")
    ok, prefix = venvtools.verify(fvp)
    assert ok, prefix
    assert venvtools.find_venv_python(tmp_path / "does-not-exist") is None


def test_aux_environment_imports():
    vp = venvtools.find_venv_python(AUX)
    code = ("import sys, importlib.metadata as m, torch, transformers, diffusers; from diffusers import AudioLDM2Pipeline; "
            "print(sys.prefix); print(m.version('transformers'), m.version('diffusers'), torch.__version__)")
    p = subprocess.run(vp.command("-c", code), capture_output=True, text=True, env=vp.environ(), timeout=300)
    assert p.returncode == 0, p.stderr[-2000:]
    lines = p.stdout.strip().splitlines()
    assert os.path.normcase(lines[0]) == os.path.normcase(str(AUX))
    assert lines[1].startswith("4.46.1 0.32.2")
    pp = subprocess.run(vp.command("-m", "pip", "--version"), capture_output=True, text=True, env=vp.environ(), timeout=120)
    assert pp.returncode == 0 and "pip" in pp.stdout, "pip must work in the auxiliary environment"


def test_cli_survives_redirected_output():
    """Regression: with stdout redirected on Windows (cp1252) the CLI crashed printing status symbols."""
    import sys

    env = {k: v for k, v in os.environ.items() if k not in ("PYTHONIOENCODING", "PYTHONUTF8")}
    p = subprocess.run([sys.executable, "-m", "echomind.cli", "download", "kokoro"], cwd=BACKEND_DIR, env=env,
                       capture_output=True, timeout=300)
    assert p.returncode == 0, p.stderr.decode("utf-8", "replace")[-1500:]
    assert "kokoro" in p.stdout.decode("utf-8", "replace")


def test_aux_engines_report_availability(client):
    models = {m["id"]: m for m in client.get("/api/models").json()}
    assert models["audioldm2"]["status"] in ("installed", "loaded"), models["audioldm2"]
    assert models["audioldm2"]["error"] is None
    assert models["audioldm2"]["commercial_use"] is False and "NC" in models["audioldm2"]["license"]
    assert models["parler-mini"]["status"] != "unavailable", models["parler-mini"]["error"]


# --- consent: model-free input validation ----------------------------------------------------------------

def _wav(audio: np.ndarray, sr: int = 24000) -> bytes:
    buf = io.BytesIO()
    sf.write(buf, audio, sr, format="WAV", subtype="PCM_16")
    return buf.getvalue()


def _check(client, rec_name: str, rec_bytes: bytes, samples: list[bytes] | None = None, name: str = NAME, statement: str = STATEMENT, mime="audio/wav"):
    files = [("recording", (rec_name, rec_bytes, mime))] + [("samples", (f"s{i}.wav", b, "audio/wav")) for i, b in enumerate(samples or [])]
    return client.post("/api/voices/consent/check", data={"speaker_name": name, "statement": statement}, files=files, headers=WEB)


def test_consent_check_rejects_invalid_and_empty_files(client):
    r = _check(client, "consent.wav", b"this is not audio at all " * 40)
    assert r.status_code == 422 and "audio" in r.json()["detail"]
    r = _check(client, "consent.wav", b"")
    assert r.status_code == 422 and "empty" in r.json()["detail"]
    r = _check(client, "consent.exe", b"MZ\x90\x00")
    assert r.status_code == 415


def test_clone_rejects_invalid_consent_file(client):
    files = [("samples", ("s.wav", _wav(0.1 * np.sin(np.arange(48000) / 10).astype(np.float32)), "audio/wav")),
             ("consent_recording", ("c.wav", b"garbage-bytes" * 50, "audio/wav"))]
    r = client.post("/api/voices/clone", data={"name": "X", "speaker_name": NAME, "statement": STATEMENT, "attested": "true"}, files=files, headers=WEB)
    assert r.status_code == 422


# --- consent: real inference ---------------------------------------------------------------------------

def _say(client, text: str, voice: str = "kokoro:am_michael") -> np.ndarray:
    a = run_job(client, "/api/tts", {"text": text, "voice_id": voice})["asset"]
    data, sr = sf.read(io.BytesIO(client.get(a["url"]).content), dtype="float32")
    return data


@pytest.fixture(scope="module")
def speech(client):
    return {
        "statement": _say(client, STATEMENT),
        "no_name": _say(client, STATEMENT.replace(f"I, {NAME}, confirm", "I confirm")),
        "sample": _say(client, "I like walking by the river in the morning and reading the newspaper with a cup of tea before work."),
        "other_voice": _say(client, STATEMENT, "kokoro:af_bella"),
    }


def _report(client, r) -> dict:
    assert r.status_code == 202, r.text
    j = wait_job(client, r.json())
    assert j["status"] == "succeeded", j["error"]
    return j["result"]


@pytest.mark.models
def test_consent_positive_wav_and_browser_webm(client, speech, tmp_path):
    rep = _report(client, _check(client, "consent.wav", _wav(speech["statement"]), [_wav(speech["sample"])]))
    assert rep["passed"] and rep["statement"]["score"] >= 0.55 and rep["name"]["score"] >= 0.6 and rep["speaker_similarity"] >= 0.35
    assert rep["transcript"] and not rep["problems"]
    # the browser path: MediaRecorder produces WebM/Opus (48 kHz stereo) — encode exactly that and re-check
    src = tmp_path / "s.wav"
    A.save_wav(src, speech["statement"], 24000)
    webm = tmp_path / "recording-123.webm"
    A.run_ffmpeg(["-y", "-i", str(src), "-ac", "2", "-ar", "48000", "-c:a", "libopus", "-b:a", "48k", str(webm)])
    rep = _report(client, _check(client, webm.name, webm.read_bytes(), [_wav(speech["sample"])], mime="audio/webm"))
    assert rep["passed"], rep["problems"]


@pytest.mark.models
def test_consent_silent_recording_is_explained(client, speech, tmp_path):
    # exactly what the failing browser recording contained: WebM/Opus of digital silence
    z = tmp_path / "z.wav"
    A.save_wav(z, np.zeros(24000 * 4, dtype=np.float32), 24000)
    webm = tmp_path / "recording-silent.webm"
    A.run_ffmpeg(["-y", "-i", str(z), "-ac", "2", "-ar", "48000", "-c:a", "libopus", str(webm)])
    rep = _report(client, _check(client, webm.name, webm.read_bytes(), mime="audio/webm"))
    assert not rep["passed"] and rep["audio"]["status"] == "silent" and rep["transcript"] == ""
    assert any("silent" in p and "microphone" in p for p in rep["problems"]), rep["problems"]
    # and the clone endpoint refuses it with the same explanation
    files = [("samples", ("s.wav", _wav(speech["sample"]), "audio/wav")), ("consent_recording", (webm.name, webm.read_bytes(), "audio/webm"))]
    j = wait_job(client, client.post("/api/voices/clone", data={"name": "Silent", "speaker_name": NAME, "statement": STATEMENT, "attested": "true"},
                                      files=files, headers=WEB).json())
    assert j["status"] == "failed" and "silent" in j["error"] and "match 0%" not in j["error"]


@pytest.mark.models
def test_consent_noise_only_never_passes(client):
    rng = np.random.default_rng(1)
    rep = _report(client, _check(client, "noise.wav", _wav((0.05 * rng.standard_normal(24000 * 6)).astype(np.float32))))
    assert not rep["passed"]


@pytest.mark.models
def test_consent_too_short(client, speech):
    rep = _report(client, _check(client, "short.wav", _wav(speech["statement"][: int(24000 * 1.5)])))
    assert not rep["passed"] and rep["audio"]["status"] == "too_short"
    assert any("only 1.5s long" in p for p in rep["problems"]), rep["problems"]


@pytest.mark.models
def test_consent_missing_speaker_name(client, speech):
    rep = _report(client, _check(client, "noname.wav", _wav(speech["no_name"]), [_wav(speech["sample"])]))
    assert not rep["passed"]
    assert rep["statement"]["score"] >= 0.55, "the rest of the statement is present"
    assert {"Lance", "Morgan"} <= set(rep["statement"]["missing"])
    assert any("was not heard" in p and "lance" in p for p in rep["problems"]), rep["problems"]


@pytest.mark.models
def test_consent_wrong_speaker_detected_in_check(client, speech):
    rep = _report(client, _check(client, "other.wav", _wav(speech["other_voice"]), [_wav(speech["sample"])]))
    assert not rep["passed"] and rep["speaker_similarity"] < 0.35
    assert any("does not match the voice samples" in p for p in rep["problems"])


@pytest.mark.models
def test_consent_quiet_but_intelligible_passes_with_warning(client, speech):
    rep = _report(client, _check(client, "quiet.wav", _wav(speech["statement"] * 0.006), [_wav(speech["sample"])]))
    assert rep["passed"] and rep["audio"]["status"] == "too_quiet" and rep["warnings"]


# --- AudioLDM 2 ----------------------------------------------------------------------------------------

@pytest.mark.models
def test_audioldm2_cpu_generation(client):
    """Forced CPU mode: AudioLDM 2 must still load in the auxiliary worker and produce valid audio."""
    from echomind import settings_store, storage
    from echomind.engines import resources

    before = settings_store.get("device_preference")
    try:
        settings_store.update({"device_preference": "cpu"})
        resources.unload("audioldm2")
        t0 = time.time()
        res = run_job(client, "/api/sfx", {"prompt": "A dog barking in a park", "duration": 2, "steps": 10, "variants": 1, "seed": 3}, timeout=900)
        took = time.time() - t0
        assert resources.get("audioldm2").device == "cpu" and resources.get("audioldm2").worker_device == "cpu"
        a = res["assets"][0]
        data, sr = sf.read(storage.asset_path(a["id"]), dtype="float32")
        assert sr == 16000 and 1.8 < len(data) / sr < 2.2 and np.isfinite(data).all() and np.sqrt(np.mean(data ** 2)) > 0.01
        print(f"AudioLDM2 CPU 2 s / 10 steps: {took:.1f}s")
    finally:
        settings_store.update({"device_preference": before})
        resources.unload("audioldm2")


@pytest.mark.models
def test_cuda_oom_during_inference_retries_on_cpu(client):
    """run_with_cpu_fallback: a CUDA OOM raised during inference reloads the engine on CPU and retries."""
    from echomind import settings_store
    from echomind.engines import cuda_available, resources

    if not cuda_available():
        pytest.skip("needs CUDA")
    settings_store.update({"device_preference": "auto"})
    calls = []

    def fn(e):  # noqa: ANN001, ANN202
        calls.append(e.device)
        if e.device == "cuda":
            raise RuntimeError("CUDA out of memory. Tried to allocate 2.00 GiB")
        return e.synthesize("Fallback works.", "af_heart", "en", 1.0)

    resources.unload("kokoro")
    audio = resources.run_with_cpu_fallback("kokoro", fn)
    assert calls == ["cuda", "cpu"] and len(audio) > 12000
    assert resources.get("kokoro").device == "cpu"
    resources.unload("kokoro")


# --- Parler-TTS / Voice Design ------------------------------------------------------------------------------

def _f0(audio: np.ndarray, sr: int) -> float:
    import librosa

    f0, voiced, _ = librosa.pyin(audio.astype(np.float32), fmin=60, fmax=400, sr=sr)
    return float(np.nanmedian(f0[voiced])) if np.any(voiced) else float("nan")


@pytest.mark.models
def test_parler_voice_design_generates_described_voices(client):
    from echomind.engines import resources

    if not resources.get("parler-mini").installed():
        pytest.skip("parler-tts-mini-v1 weights not downloaded yet")
    text = "The museum opens at nine in the morning."
    fem = run_job(client, "/api/voices/design/preview", {"description": "A young woman with a high-pitched, bright voice speaks clearly in a quiet room. Very clear audio.", "text": text, "variants": 1})
    mal = run_job(client, "/api/voices/design/preview", {"description": "An older man with a very deep, low-pitched voice speaks slowly in a quiet room. Very clear audio.", "text": text, "variants": 1})
    fa, ma = fem["assets"][0], mal["assets"][0]
    fd, fsr = sf.read(io.BytesIO(client.get(fa["url"]).content), dtype="float32")
    md, msr = sf.read(io.BytesIO(client.get(ma["url"]).content), dtype="float32")
    assert fa["duration"] > 1.0 and ma["duration"] > 1.0
    f_f0, m_f0 = _f0(fd, fsr), _f0(md, msr)
    print(f"Parler F0: female-described {f_f0:.0f} Hz, male-described {m_f0:.0f} Hz")
    assert f_f0 > m_f0 + 40, (f_f0, m_f0)
    tr = run_job(client, "/api/stt", {"asset_id": fa["id"], "model_size": "small", "word_timestamps": False})
    import difflib
    import re

    norm = lambda t: " ".join(re.findall(r"[a-z']+", t.lower()))  # noqa: E731
    assert difflib.SequenceMatcher(None, norm(tr["text"]), norm(text)).ratio() > 0.75, tr["text"]
    # save the design as a library voice and use it for TTS with a cloning engine
    v = client.post("/api/voices/design/save", json={"asset_id": fa["id"], "name": "Bright Designer", "description": "test"}, headers=WEB).json()
    assert v["kind"] == "designed"
    out = run_job(client, "/api/tts", {"text": "Designed voices work with Chatterbox.", "voice_id": v["id"], "engine": "chatterbox"})["asset"]
    assert out["duration"] > 1.0
    resources.unload("parler-mini")
