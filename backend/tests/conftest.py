"""Test configuration.

Tests use a throwaway data directory (database, assets) but share the real model cache, so
model tests (``-m models``) exercise actual inference without re-downloading weights.
"""
from __future__ import annotations

import os
import tempfile
import time
from pathlib import Path

import numpy as np
import pytest

_REAL_DATA = Path(__file__).resolve().parents[2] / "data"
_TMP = Path(tempfile.mkdtemp(prefix="echomind-test-"))
os.environ["ECHOMIND_DATA_DIR"] = str(_TMP)
os.environ.setdefault("HF_HOME", str(_REAL_DATA / "models" / "huggingface"))
os.environ.setdefault("TORCH_HOME", str(_REAL_DATA / "models" / "torch"))
os.environ["ECHOMIND_ALLOWED_HOSTS"] = "testserver"

from fastapi.testclient import TestClient  # noqa: E402

from echomind.main import app  # noqa: E402

WEB = {"X-EchoMind-Client": "web"}


@pytest.fixture(scope="session")
def client():
    with TestClient(app) as c:
        yield c


def wait_job(client: TestClient, job: dict, timeout: float = 1800) -> dict:
    t0 = time.time()
    while True:
        j = client.get(f"/api/jobs/{job['id']}").json()
        if j["status"] in ("succeeded", "failed", "cancelled"):
            return j
        if time.time() - t0 > timeout:
            raise TimeoutError(f"job {job['id']} did not finish: {j}")
        time.sleep(0.25)


def run_job(client: TestClient, path: str, body: dict, timeout: float = 1800) -> dict:
    r = client.post(path, json=body, headers=WEB)
    assert r.status_code == 202, r.text
    j = wait_job(client, r.json(), timeout)
    assert j["status"] == "succeeded", j.get("error")
    return j["result"]


def tone(seconds: float = 2.0, sr: int = 24000, freq: float = 220.0, amp: float = 0.3) -> np.ndarray:
    t = np.arange(int(seconds * sr)) / sr
    return (amp * np.sin(2 * np.pi * freq * t)).astype(np.float32)


def upload_array(client: TestClient, audio: np.ndarray, sr: int, name: str = "clip.wav") -> dict:
    import io

    import soundfile as sf

    buf = io.BytesIO()
    sf.write(buf, audio, sr, format="WAV", subtype="PCM_16")
    r = client.post("/api/assets", files={"file": (name, buf.getvalue(), "audio/wav")}, headers=WEB)
    assert r.status_code == 201, r.text
    return r.json()
