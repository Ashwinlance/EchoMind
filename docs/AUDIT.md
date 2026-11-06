# EchoMind — Phase 1 Audit & Implementation Plan

Date: 2026-11-06

## 1. Repository structure

There was no existing EchoMind codebase. The other files found on the development machine were unrelated to EchoMind and were left untouched.

EchoMind is therefore a greenfield project:

```
echomind/
  backend/          FastAPI app, model adapters, job queue, SQLite
    echomind/
      api/          REST + WebSocket routers
      engines/      one adapter per model family (lazy-loaded)
      core/         config, db, storage, resource manager, auth
      services/     dubbing pipeline, agent loop, audio editing
    tests/
  frontend/         React + TypeScript + Vite + Tailwind + Lucide
  docs/             audit, feature checklist, guides
  scripts/          Windows install / start scripts
  data/             (gitignored) db, voices, outputs, projects, models
```

## 2. Existing technology stack (host)

| Item | Found |
|---|---|
| OS | Windows 11 64-bit |
| CPU | Intel i7-11800H (8C/16T) |
| RAM | 15.7 GB |
| GPU | RTX 3050 Ti Laptop, **4 GB VRAM**, driver 592, CUDA 13.1 runtime support |
| Disk | 555 GB free |
| Python | 3.12, 3.13 system; 3.11 provisioned via uv for the backend venv |
| Node | 24.20 / npm 11.21 |
| Ollama | 0.40.2 with `gemma4:26b` (18 GB — too large for real-time use) and `qwen2.5-coder:3b` (code model) |
| FFmpeg | **not installed** → bundled via `imageio-ffmpeg` |
| espeak-ng | **not installed** → needed by Kokoro for non-English phonemisation |
| Network | TLS interception detected (uv required `--native-tls`); HF Hub reachable |

## 3. Current implementation

None. Nothing to reuse or migrate.

## 4. Missing functionality

Everything in the specification. Tracked in [FEATURES.md](FEATURES.md).

## 5. Hardware limitations (4 GB VRAM)

| Model | Approx. VRAM | Fits alone? | Plan |
|---|---|---|---|
| Kokoro-82M | <0.5 GB | yes | CPU or GPU; fast enough on CPU for real-time |
| faster-whisper small/medium int8 | 0.5–1.5 GB | yes | GPU int8_float16, CPU int8 fallback |
| Chatterbox (0.5B) | ~3–4 GB fp32 | marginal | GPU when nothing else loaded; CPU fallback (slow) |
| Parler-TTS mini | ~2 GB fp16 | yes | load on demand |
| Demucs htdemucs | ~1–2 GB (segmented) | yes | segmented inference |
| AudioLDM2 | ~2.5 GB fp16 | yes, alone | load on demand, CPU offload |
| LLM via Ollama (4B Q4) | ~3 GB | contends | Ollama owns its VRAM; heavy TTS unloaded while agent runs |

**Policy:** a central `ResourceManager` allows at most one *heavy* GPU engine at a time, unloads least-recently-used engines before loading another, and falls back to CPU when CUDA is unavailable or a load fails with OOM. Light engines (Kokoro, Whisper int8) may coexist.

Consequences to be clear about:

- **Real-time voice conversion** with zero-shot models is not real-time on this GPU. The real-time path is chunked over WebSocket with ~1–2 s latency; true low-latency conversion requires a trained RVC model per voice.
- **Professional voice cloning** (fine-tuning) on 4 GB is slow. EchoMind implements it as (a) a multi-sample curated profile that improves zero-shot quality, and (b) an optional RVC training job for users willing to wait or use a cloud GPU.
- The conversational agent needs a small chat LLM (e.g. `qwen3:4b`, ~2.5 GB). `gemma4:26b` runs from system RAM and is too slow for live conversation.

## 6. Recommended architecture

- **Frontend:** React 18 + TS + Vite + Tailwind + Lucide; wavesurfer.js for waveforms; React Router; one page per sidebar entry; dark theme with an original EchoMind identity.
- **Backend:** FastAPI. REST for CRUD and jobs, WebSockets for streaming TTS, live voice conversion and agents. OpenAPI/Swagger at `/docs`.
- **Engine adapters:** each model family implements a small interface (`capabilities`, `load`, `unload`, `vram_estimate`, operation methods). Capabilities are declared, not assumed — the UI only offers controls an engine reports.
- **Jobs:** in-process asyncio job queue with a single GPU worker plus CPU workers; status persisted in SQLite and pushed over WebSocket.
- **Database:** SQLAlchemy 2.0 on SQLite; `DATABASE_URL` accepts PostgreSQL. Alembic migrations.
- **Storage:** `data/` tree with UUID filenames, MIME/extension allow-list, size limits, path traversal protection. Voice samples stored separately with consent records.
- **Auth:** local API keys (hashed with SHA-256 + per-key prefix), created/revoked in the UI; the bundled UI uses a local session key; server binds to 127.0.0.1 by default.
- **Dependency isolation:** engines whose dependencies conflict run in a separate venv as a subprocess worker behind the same adapter interface.
- **Optional cloud GPU:** an adapter type that forwards to a remote EchoMind backend URL (e.g. a rented GPU running the same server). Never required.

## 7. Model licensing

| Component | License | Personal use | Commercial use | Notes |
|---|---|---|---|---|
| Kokoro-82M | Apache-2.0 | ✅ | ✅ | |
| Chatterbox / Chatterbox-Multilingual / Chatterbox-VC | MIT | ✅ | ✅ | Outputs carry an imperceptible Perth watermark |
| Parler-TTS mini | Apache-2.0 | ✅ | ✅ | used for voice design |
| F5-TTS | code MIT, **weights CC-BY-NC-4.0** | ✅ | ❌ | optional engine |
| XTTS-v2 | **Coqui Public Model License (non-commercial)** | ✅ | ❌ | not integrated by default; Coqui has shut down |
| Whisper / faster-whisper | MIT | ✅ | ✅ | |
| pyannote speaker-diarization | MIT, **gated on HF** (token + terms) | ✅ | ✅ | optional; default diarizer uses SpeechBrain ECAPA (Apache-2.0) + clustering, no token |
| Demucs | MIT | ✅ | ✅ | |
| DeepFilterNet | MIT / Apache-2.0 | ✅ | ✅ | |
| AudioLDM2 | **CC-BY-NC-SA-4.0** weights | ✅ | ❌ | |
| Stable Audio Open | Stability Community License, gated | ✅ | conditional | optional alternative |
| RVC | MIT | ✅ | ✅ | user-trained voices only |
| LiveKit | Apache-2.0 | ✅ | ✅ | not required locally; plain WebSockets used |
| Ollama | MIT | ✅ | ✅ | model license varies (Qwen3: Apache-2.0) |

The Model Manager page displays each model's license and flags non-commercial ones.

**Consent:** cloning requires an uploaded or recorded consent statement and an explicit attestation that the user owns the voice or has the speaker's permission; the consent record is stored with the voice and shown in the library.

## 8. Development roadmap

Follows the phases in the spec. Each phase ends with automated tests; a feature moves to *Completed* only after its real inference path is tested on this machine.

1. Audit (this document) ✅
2. UI shell, sidebar, dashboard, all pages, design system
3. Core engines: TTS (Kokoro, Chatterbox), STT, cloning, voice library, model manager
4. Advanced audio: VC, isolation, enhancement, diarization, dubbing, SFX, editor
5. Conversational agents over WebSocket
6. Developer platform: API keys, playground, docs, projects, files
7. Testing and optimization
8. Installer scripts, documentation

## 9. Estimated resource requirements

| Resource | Estimate |
|---|---|
| Python packages (torch CUDA + libs) | ~6–8 GB |
| Model weights, full set | ~12–15 GB |
| Node modules | ~300 MB |
| Runtime RAM | 4–10 GB depending on loaded engines |
| Runtime VRAM | ≤ 4 GB enforced by ResourceManager |
| First-time setup | 30–90 min depending on bandwidth |
