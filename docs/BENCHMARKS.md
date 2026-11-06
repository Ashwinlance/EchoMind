# Benchmarks

Measured by `backend/benchmark.py` on Intel64 Family 6 Model 141 Stepping 1, GenuineIntel, GPU: NVIDIA GeForce RTX 3050 Ti Laptop GPU, torch 2.6.0+cu124.
Load = cold load from disk. Inference = second run after warm-up. RTF = processing time ÷ audio duration (< 1 is faster than real time).

| Engine | Device | Load | Inference | Peak VRAM (torch) |
|---|---|---|---|---|
| Kokoro 82M — TTS | cuda | 11.6 s | 0.21 s (RTF 0.03) | 0.67 GB |
| Chatterbox — cloned-voice TTS | cuda | 21.0 s | 8.46 s (RTF 1.24) | 3.36 GB |
| Chatterbox Multilingual — Hindi | cuda | 22.8 s | 6.09 s (RTF 1.65) | 3.34 GB |
| Chatterbox Turbo — cloned-voice TTS | cuda | 13.1 s | 3.83 s (RTF 0.61) | 2.96 GB |
| Chatterbox VC — speech to speech | cuda | 7.0 s | 1.52 s (RTF 0.21) | 1.37 GB |
| Whisper small — transcription | cuda | 2.6 s | 0.49 s (RTF 0.07) | 0.01 GB |
| Whisper large-v3-turbo — transcription | not installed |  |  |  |
| HT-Demucs — voice isolation | not installed |  |  |  |
| DeepFilterNet 3 — denoise | cuda | 0.2 s | 0.33 s (RTF 0.02) | 0.19 GB |
| ECAPA — speaker embedding | cuda | 1.5 s | 0.02 s (RTF 0.00) | 0.18 GB |
| AudioLDM 2 — 5 s sound effect, 50 steps | cuda | 20.6 s | 8.43 s (RTF 1.69) | 0.01 GB |

## Auxiliary-environment engines (measured through the running server, 2026-11-06/07)

These engines run in the `.venv-aux` worker process, so the table above (torch peak in the *main* process) cannot see their memory. They were measured with device-wide GPU memory instead.

| Engine | Device | Workload | Time | GPU memory |
|---|---|---|---|---|
| AudioLDM 2 | CUDA (fp16 + CPU offload) | 5 s effect, 50 steps | 31.4 s including the first load | peak 1.39 GB total (≈1.2 GB for the worker) |
| AudioLDM 2 | CPU (forced) | 2 s effect, 10 steps | 30.0 s | – |
| Parler-TTS Mini v1 | CUDA (fp16) | 1 candidate, cold (includes ~60 s model load) | 74.9 s | peak 3.08 GB total (≈2.1 GB for the worker) |
| Parler-TTS Mini v1 | CUDA (fp16) | 2 candidates, warm | 12.7 s (≈6 s per candidate) | as above |

The API stayed responsive throughout: `/api/health` had a median of 22–23 ms and a maximum of 68–232 ms during generation.

Voice design is semantically correct: a "young woman, high-pitched" description produced a median F0 of 239 Hz, and an "older man, very deep" description produced 126 Hz (`test_parler_voice_design_generates_described_voices`).
