"""Measure load time, inference speed and peak VRAM for each installed engine on this machine.

Usage:  .venv\\Scripts\\python benchmark.py   → writes ../docs/BENCHMARKS.md
"""
from __future__ import annotations

import os
import platform
import tempfile
import time
from pathlib import Path

os.environ.setdefault("ECHOMIND_DATA_DIR", tempfile.mkdtemp(prefix="echomind-bench-"))
_real = Path(__file__).resolve().parent.parent / "data" / "models"
os.environ.setdefault("HF_HOME", str(_real / "huggingface"))
os.environ.setdefault("TORCH_HOME", str(_real / "torch"))

import numpy as np  # noqa: E402
import torch  # noqa: E402

from echomind import db  # noqa: E402
from echomind.engines import register_all, resources  # noqa: E402
from echomind.services.voices import REFERENCE_TEXT  # noqa: E402

TEXT = "EchoMind runs every model locally. This sentence measures how quickly speech is generated on this computer."
rows: list[tuple[str, str, str, str, str]] = []


def peak_reset() -> None:
    if torch.cuda.is_available():
        torch.cuda.synchronize()
        torch.cuda.reset_peak_memory_stats()


def peak() -> str:
    return f"{torch.cuda.max_memory_allocated() / 2**30:.2f} GB" if torch.cuda.is_available() else "–"


def bench(eid: str, label: str, fn) -> None:  # noqa: ANN001
    e = resources.get(eid)
    if not e.available()[0] or not e.installed():
        rows.append((label, "not installed", "", "", ""))
        return
    resources.unload_all()
    peak_reset()
    t0 = time.perf_counter()
    resources.acquire(eid)
    load = time.perf_counter() - t0
    fn(e)  # warm-up
    t0 = time.perf_counter()
    audio_s = fn(e)
    took = time.perf_counter() - t0
    rtf = f"{took / audio_s:.2f}" if audio_s else "–"
    rows.append((label, e.device, f"{load:.1f} s", f"{took:.2f} s (RTF {rtf})", peak()))
    print(rows[-1], flush=True)


def main() -> None:
    db.init_db()
    register_all()
    import soundfile as sf

    ref = Path(tempfile.mkdtemp()) / "ref.wav"

    def kokoro(e):  # noqa: ANN001, ANN202
        a = e.synthesize(TEXT, "af_heart", "en", 1.0)
        sf.write(ref, a, 24000) if not ref.exists() else None
        return len(a) / 24000

    bench("kokoro", "Kokoro 82M — TTS", kokoro)
    if not ref.exists():
        with resources.use("kokoro") as k:
            sf.write(ref, k.synthesize(REFERENCE_TEXT["en"], "af_heart", "en", 1.0), 24000)

    def cbx(lang):  # noqa: ANN001, ANN202
        def run(e):  # noqa: ANN001, ANN202
            e.prepare(ref)
            return len(e.generate(TEXT if lang == "en" else "नमस्ते, यह स्थानीय रूप से उत्पन्न आवाज़ है।", language=lang)) / 24000
        return run

    bench("chatterbox", "Chatterbox — cloned-voice TTS", cbx("en"))
    bench("chatterbox-multilingual", "Chatterbox Multilingual — Hindi", cbx("hi"))
    bench("chatterbox-turbo", "Chatterbox Turbo — cloned-voice TTS", cbx("en"))
    speech16, _ = __import__("echomind.audio", fromlist=["load_audio"]).load_audio(ref, sr=16000)

    def vc(e):  # noqa: ANN001, ANN202
        e.set_target(ref)
        e.convert_array(speech16)
        return len(speech16) / 16000

    bench("chatterbox-vc", "Chatterbox VC — speech to speech", vc)
    for size in ("small", "large-v3-turbo"):
        bench(f"whisper-{size}", f"Whisper {size} — transcription", lambda e: (e.transcribe(speech16, word_timestamps=True), len(speech16) / 16000)[1])
    mix = np.stack([np.tile(speech16, 3)] * 2, axis=1)

    def demucs(e):  # noqa: ANN001, ANN202
        e.separate(mix, 16000)
        return len(mix) / 16000

    bench("demucs-htdemucs", "HT-Demucs — voice isolation", demucs)
    bench("deepfilternet", "DeepFilterNet 3 — denoise", lambda e: (e.enhance(np.tile(speech16, 3), 16000, 0.9), len(speech16) * 3 / 16000)[1])
    bench("ecapa", "ECAPA — speaker embedding", lambda e: (e.embed(speech16), len(speech16) / 16000)[1])
    bench("audioldm2", "AudioLDM 2 — 5 s sound effect, 50 steps", lambda e: (e.generate("rain on a window", "", 5, 50, 1, 0), 5.0)[1])

    gpu = torch.cuda.get_device_name(0) if torch.cuda.is_available() else "none"
    out = ["# Benchmarks", "", f"Measured by `backend/benchmark.py` on {platform.processor() or platform.machine()}, GPU: {gpu}, torch {torch.__version__}.",
           "Load = cold load from disk. Inference = second run after warm-up. RTF = processing time ÷ audio duration (< 1 is faster than real time).", "",
           "| Engine | Device | Load | Inference | Peak VRAM (torch) |", "|---|---|---|---|---|"]
    out += [f"| {a} | {b} | {c} | {d} | {e} |" for a, b, c, d, e in rows]
    Path(__file__).resolve().parent.parent.joinpath("docs", "BENCHMARKS.md").write_text("\n".join(out) + "\n", encoding="utf-8")
    print("\n".join(out))


if __name__ == "__main__":
    main()
