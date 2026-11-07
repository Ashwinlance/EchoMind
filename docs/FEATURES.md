# EchoMind Feature Checklist

Status labels: **Completed and tested** · **Implemented but not fully tested** · **Partially implemented** · **Blocked** · **Not implemented**.

A feature is *Completed and tested* only if its real processing path passed an automated test on the target machine (Windows 11 · i7-11800H · 16 GB RAM · RTX 3050 Ti 4 GB). Evidence was last refreshed on 2026-11-07.

| Suite | Result (latest run) |
|---|---|
| Backend unit + API (`pytest`) | 45 passed |
| Backend real inference (`pytest -m models`) | 42 passed (including Parler-TTS). The one failure in the full run was a test-premise bug (an idle Ollama model was reclaimable VRAM), fixed and re-run; the two skips needed a quiet GPU and passed on re-run |
| Front-end unit (`vitest`) + TypeScript (`tsc -b`) | 8 passed · 0 type errors |
| Browser E2E (`playwright`: smoke + workflows + consent + voice design) | 59 / 59 passed (one selector fix re-run) |

| # | Feature | Engine / component | Status | Evidence |
|---|---|---|---|---|
| 1 | App shell, sidebar, routing, dark theme | React/Vite/Tailwind | **Completed and tested** | All 29 pages render with no console errors or failed API calls, on both the production build (:8765) and the dev server (:5173) |
| 2 | Dashboard | `/api/system/stats` | **Completed and tested** | E2E; live GPU/RAM/disk stats |
| 3 | Text to speech: preset voices | Kokoro | **Completed and tested** | Whisper round-trip > 85 % match; E2E generate, play, download WAV + MP3 (headers checked) |
| 4 | Emotion / stability / creativity / seed | Chatterbox | **Completed and tested** | `test_chatterbox_with_preset_reference_and_emotion` |
| 5 | Speed control | Kokoro native / time-stretch | **Completed and tested** | Duration and pitch-preservation tests |
| 6 | Multilingual TTS | Kokoro (8), Chatterbox Multilingual (23) | **Completed and tested** | Whisper detects Hindi (Kokoro and Chatterbox-ML); E2E Hindi through the UI |
| 7 | Chatterbox Turbo + paralinguistic tags | Chatterbox Turbo | **Completed and tested** | Cloned-voice speech transcribes back; `[laugh]` is performed, not read |
| 8 | Streaming TTS (WebSocket + HTTP) | `/ws/tts`, `/api/tts/stream` | **Completed and tested** | WS and HTTP streaming tests; WS through the Vite proxy |
| 9 | Batch generation, WAV/MP3/FLAC/OGG/M4A export | jobs + FFmpeg | **Completed and tested** | Batch E2E; format conversion tests; MP3 headers checked |
| 10 | Instant voice cloning | Chatterbox | **Completed and tested** | Clone output is closer to the sample speaker than to another voice; E2E clone created through the browser microphone |
| 11 | Professional voice cloning | Sample curation + averaged speaker embedding | **Completed and tested** | `test_professional_clone_multi_sample`. Does **not** fine-tune weights (documented) |
| 12 | Voice design from text | Parler-TTS 0.2.3 (`.venv-aux`) | **Completed and tested** | Female-described voice 239 Hz vs male-described 126 Hz; the speech matches the text (Whisper); the saved design drives Chatterbox TTS; E2E generate → play → save to library; ~2.1 GB VRAM, ≈6 s per warm candidate |
| 13 | **Consent verification** | Whisper + ECAPA, `services/consent.py` | **Completed and tested** | 9 inference tests (pass, browser WebM, silent, noise, too short, missing name, wrong speaker, quiet) + 2 invalid-file tests + 3 browser-microphone E2E tests. See [CONSENT.md](CONSENT.md) |
| 14 | Voice library | DB + storage | **Completed and tested** | API tests (preset protection); E2E preview and "Use in TTS" |
| 15 | Speech to text + timestamps + exports | faster-whisper | **Completed and tested** | Word timestamps, SRT/VTT; E2E upload → transcript → SRT download |
| 16 | Subtitles (translation, burn-in) | Whisper + LLM + FFmpeg | **Completed and tested** | `test_subtitles_translated_and_burned` (Spanish subtitles burned into an MP4) |
| 17 | Speaker diarization / detection | Silero VAD + ECAPA + clustering | **Completed and tested** | Exactly 2 speakers found; E2E timeline |
| 18 | Speech to speech | Chatterbox VC | **Completed and tested** | Output embedding is closer to the target; words preserved; E2E |
| 19 | Real-time voice changer (chunked) | `/ws/vc` | **Completed and tested** | WS test; E2E with a fake microphone. Near-real-time on 4 GB (VC RTF 0.21) |
| 20 | Voice isolation | HT-Demucs | **Completed and tested** | SNR +6 dB or better; E2E |
| 21 | Noise removal / enhancement | DeepFilterNet 3 + FFmpeg | **Completed and tested** | SNR +3 dB or better; E2E |
| 22 | **Sound effects** | AudioLDM 2 (`.venv-aux`) | **Completed and tested** | GPU: 5 s clip, valid WAV + MP3, CLAP rates it closest to its prompt. CPU: 2 s / 10 steps in 30 s. OOM → CPU retry tested. E2E generate + download. Non-commercial licence |
| 23 | Audio editor (trim, cut, fade, gain, speed, reverse, normalize, merge, convert) | NumPy + FFmpeg | **Completed and tested** | Unit + job tests; E2E edit / merge / convert |
| 24 | Dubbing studio (analyze → edit → render, per-speaker voices, background, mux) | Whisper + LLM + Chatterbox-ML + Demucs + FFmpeg | **Completed and tested** | Spanish dub recognized as Spanish; E2E with line editing and voice assignment |
| 25 | Video translation (one-click) | `/api/dubbing/auto` | **Completed and tested** | French dub of a real MP4: speaker cloned, background kept, subtitles burned, durations match |
| 26 | Voice agents (builder, live call, interruption, history) | Whisper + Ollama gemma3:4b + Kokoro/Chatterbox | **Completed and tested** | WS text turn; E2E (the greeting survives barge-in); measured first audio 0.9–1.4 s warm |
| 27 | Model manager (download, load, unload, delete, true status) | ResourceManager | **Completed and tested** | E2E load/unload; statuses verified for every engine (the Demucs and aux-engine status bugs were fixed) |
| 28 | GPU memory management (lazy load, exclusivity, CPU fallback, OOM retry, LLM coordination) | `engines/base.py`, `engines/llm.py` | **Completed and tested** | `test_resources.py` 6/6; OOM-during-inference retry test; 5-round leak test (RAM flat at 0.8–0.9 GB) |
| 29 | System monitor | psutil + NVML/CUDA | **Completed and tested** | E2E; free VRAM = min(NVML, CUDA), measured correct on WDDM |
| 30 | API keys, auth, CSRF / DNS-rebinding protection | `security.py` | **Completed and tested** | Key lifecycle, require-key mode, host/origin, WS origin tests |
| 31 | OpenAPI docs + API playground | FastAPI | **Completed and tested** | 48+ documented paths; E2E |
| 32 | Projects, files, settings | DB + storage | **Completed and tested** | CRUD tests; E2E rename/move/delete; settings persist across reload |
| 33 | Restart persistence | SQLite + data dir | **Completed and tested** | All records identical after restart; files download; a cloned voice generates |
| 34 | Windows installer (create, repair, resume, selective) | `scripts\install.ps1` | **Completed and tested** | Clean source-only install (110 s, warm caches); long-path refusal; launcher-blocked repair (`-Only aux`, then re-run is a no-op); unknown component rejected; CLI encoding fix. **Not tested:** a cold install with empty caches |
| 35 | Venv launcher fallback | `venvtools.py`, `_common.ps1`, `echomind/__init__.py` | **Completed and tested** | Throwaway-venv fallback test; real `.venv` / `.venv-aux` run without `python.exe`; child processes stay in the venv |
| 36 | Resumable model downloads | `engines/hf.py` | **Completed and tested** | Killed mid-download → restarted with "resuming … at 272 MB of 3349 MB"; SHA-256 verified before use |
| 37 | One-click start, desktop shortcuts, stop | `start.bat` → `start.ps1`, `stop.ps1`, `create-shortcuts.ps1` | **Completed and tested** | 2026-11-07, launched through Explorer like a double-click. Cold start: backend ready in ~5–7 s; the browser opened the dashboard (its API calls logged); the servers outlived the launcher window, with no console windows. A second launch only opened the browser (same process ids); two simultaneous launches gave one backend and one web UI. Stop: servers and children ended, decoy Python/Node processes and other projects' Vite servers untouched; it also stopped servers started outside the launcher (by venv / project path). Port conflict and backend crash give clear errors and clean up. Not tested: `-EnableStartup` (deliberately not switched on). `dev.ps1` is parse-checked only |
| 38 | PostgreSQL | SQLAlchemy URL | **Implemented but not fully tested** | Portable schema; never run against a PostgreSQL server; no automated migrations |
| 39 | Optional cloud GPU | Same API remotely | **Implemented but not fully tested** | Documented (SSH tunnel / remote backend + API key); not tested against a remote host |
| 40 | Real-time voice conversion with trained per-voice models (RVC) | — | **Not implemented** | Zero-shot chunked conversion is used instead |
| 41 | Fine-tuned "professional" voices | — | **Not implemented** | Out of scope on 4 GB; documented in MODELS.md |

