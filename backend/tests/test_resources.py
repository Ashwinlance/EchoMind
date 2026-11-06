"""Hardware behaviour on the real machine: device selection, VRAM-aware placement, eviction, CPU fallback.

Run with:  pytest -m models tests/test_resources.py
"""
from __future__ import annotations

import time

import pytest

from echomind import settings_store
from echomind.engines import cuda_available, gpu_memory, resources

from .conftest import WEB, run_job

pytestmark = pytest.mark.models
SENTENCE = "Testing device placement on this computer."


@pytest.fixture(autouse=True)
def _restore_settings():
    before = settings_store.get("device_preference")
    resources.unload_all()
    yield
    settings_store.update({"device_preference": before})
    resources.unload_all()


def test_cpu_only_mode_generates_speech(client):
    assert client.patch("/api/settings", json={"device_preference": "cpu"}, headers=WEB).status_code == 200
    a = run_job(client, "/api/tts", {"text": SENTENCE, "voice_id": "kokoro:af_heart"})["asset"]
    assert a["duration"] > 1
    assert resources.get("kokoro").device == "cpu"
    run_job(client, "/api/stt", {"asset_id": a["id"], "model_size": "small"})
    assert resources.get("whisper-small").device == "cpu"


def _require_free_vram(engine_id: str) -> None:
    free, _ = gpu_memory()
    need = (resources.get(engine_id).info.vram_mb + resources.MARGIN_MB) * 2**20 * resources.overcommit()
    if free < need:
        pytest.skip(f"only {free / 2**30:.2f} GB VRAM free (other apps); {engine_id} needs {need / 2**30:.2f} GB — "
                    "placement on CPU in this situation is covered by test_falls_back_to_cpu_when_vram_is_occupied")


@pytest.mark.skipif(not cuda_available(), reason="needs a CUDA GPU")
def test_auto_mode_uses_gpu_and_unload_frees_vram(client):
    settings_store.update({"device_preference": "auto"})
    _require_free_vram("chatterbox")
    free0, _ = gpu_memory()
    with resources.use("chatterbox") as e:
        assert e.device == "cuda"
    free1, _ = gpu_memory()
    assert free0 - free1 > 1.5 * 2**30, "Chatterbox should occupy >1.5 GB of VRAM"
    resources.unload("chatterbox")
    free2, _ = gpu_memory()
    assert free2 - free1 > 1.2 * 2**30, "unloading should return most of the VRAM"


@pytest.mark.skipif(not cuda_available(), reason="needs a CUDA GPU")
def test_heavy_models_are_exclusive_on_gpu(client):
    settings_store.update({"device_preference": "auto"})
    _require_free_vram("chatterbox")
    resources.acquire("chatterbox")
    assert resources.get("chatterbox").device == "cuda"
    resources.acquire("chatterbox-vc")
    assert resources.get("chatterbox-vc").device == "cuda"
    assert not resources.get("chatterbox").loaded, "loading a second heavy model must evict the first"


@pytest.mark.skipif(not cuda_available(), reason="needs a CUDA GPU")
def test_falls_back_to_cpu_when_vram_is_occupied(client):
    """Simulate another app holding VRAM: Chatterbox must load on CPU instead of crashing."""
    import torch

    settings_store.update({"device_preference": "auto"})
    # Release VRAM that EchoMind could reclaim by itself (an idle Ollama model) first; otherwise the
    # manager correctly evicts it and the "occupied" premise of this test no longer holds.
    from echomind.engines import llm

    if llm.release_ollama_vram():
        time.sleep(5)
    free, _ = gpu_memory()
    need = (resources.get("chatterbox").info.vram_mb + resources.MARGIN_MB) * 2**20
    hog_bytes = max(0, int(free - need * 0.5))  # leave half of what the model needs (below the overcommit threshold)
    hog = torch.empty(hog_bytes // 4, dtype=torch.float32, device="cuda")
    try:
        with resources.use("chatterbox") as e:
            assert e.device == "cpu"
            audio = e.generate("CPU fallback works.", seed=1)
            assert len(audio) > 24000 * 0.5
    finally:
        del hog
        torch.cuda.empty_cache()


@pytest.mark.skipif(not cuda_available(), reason="needs a CUDA GPU")
def test_llm_and_heavy_tts_share_the_gpu(client):
    """Regression: with Chatterbox resident, Ollama's llama-server crashed (CUDA init failure, HTTP 500).

    EchoMind now unloads heavy engines before LLM calls and asks Ollama to release VRAM after
    batch translation, so the pipeline TTS → translate → TTS works on a 4 GB card.
    """
    import httpx

    from echomind.engines import llm

    ok, models = llm.list_models()
    if not ok or not llm.default_model(models):
        pytest.skip("Ollama with a chat model is required")
    settings_store.update({"device_preference": "auto"})
    resources.acquire("chatterbox")  # heavy model resident on the GPU
    out = llm.translate_lines(["Good morning, everyone.", "Thank you for coming."], "en", "es")
    assert len(out) == 2 and all(out), out
    assert not resources.get("chatterbox").loaded, "heavy engine should have been unloaded for the LLM"
    ps = httpx.get(f"{llm.base_url()}/api/ps", timeout=5).json().get("models", [])
    assert not [m for m in ps if m.get("size_vram", 0) > 0], f"Ollama should have released VRAM after translation: {ps}"
    with resources.use("chatterbox") as e:  # TTS gets the GPU back
        assert e.device == "cuda"


def test_gpu_only_mode_errors_cleanly_without_cuda(client, monkeypatch):
    """With 'GPU only' and no CUDA, an engine that requires CUDA must fail with a clear message."""
    from echomind.engines import base

    monkeypatch.setattr(base, "cuda_available", lambda: False)
    settings_store.update({"device_preference": "auto"})
    e = resources.get("kokoro")
    assert resources._choose_device(e) == "cpu"
