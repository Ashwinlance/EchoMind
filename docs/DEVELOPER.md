# Developer Guide

## Architecture

```
frontend/ (React 19 · TypeScript · Vite 6 · Tailwind 4 · Lucide · wavesurfer.js)
  src/components/   shell (sidebar), ui kit, audio player/recorder, workflow widgets
  src/pages/        one module per sidebar section
  src/lib/          api client, job polling, PCM stream player, mic capture
        │  HTTP /api/*  ·  WebSocket /ws/*   (same origin; Vite proxies in dev)
backend/echomind/
  main.py           app factory, logging, SPA hosting, startup (db, engines, presets, job recovery)
  security.py       host check, API keys, CSRF-safe local trust, WebSocket origin check
  jobs.py           persistent job queue: 1 GPU worker thread + 2 CPU workers
  storage.py        uploads, generated assets, conversion cache, path safety
  audio.py          FFmpeg/NumPy helpers, text chunking
  engines/          model adapters + ResourceManager (GPU-aware lazy loading)
  services/         tts, voices (cloning/consent), processing, dubbing
  api/              core (system/files/projects/models), generation, ws
```

### Engine adapters

Every model family subclasses `engines.base.Engine` and declares an `EngineInfo`:

```python
class MyEngine(Engine):
    info = EngineInfo(id="my-engine", name="My Engine", task="Text to speech",
                      description="…", license="Apache-2.0", commercial_use=True,
                      languages=["en"], capabilities={"emotion": False},
                      vram_mb=1500, size_mb=900, heavy=True, cpu_ok=True, requires=["my-package"])

    def available(self): ...            # are the Python deps importable? → (bool, reason)
    def installed(self) -> bool: ...    # are the weights on disk?
    def download(self, progress=None): ...
    def load(self, device: str): ...    # set self.model
    def uninstall(self): ...            # optional; enables "Delete weights"
    # + task-specific methods (generate, transcribe, separate…)
```

Register it in `engines/__init__.py::register_all()`. Use it from a service:

```python
with resources.use("my-engine", progress) as e:   # loads lazily; holds the inference lock
    audio = e.generate(...)
```

`ResourceManager` guarantees:
- only one *heavy* engine is on CUDA at a time
- engines go on CUDA only when NVML reports enough free VRAM, which accounts for other processes such as Ollama
- a CUDA out-of-memory during load falls back to CPU when `cpu_ok`

It holds a single re-entrant lock while a model is in use, so a WebSocket stream can never have its model evicted mid-inference.

**Dependency isolation.** An engine whose dependencies conflict with the main environment runs in `backend\.venv-aux` as a subprocess, behind the same interface. Subclass `engines.aux_engines.AuxProcessEngine` and add the `load`/`generate` functions to `engines/aux_worker.py`. The worker speaks newline-delimited JSON and can stream `{"progress": …}` lines. AudioLDM 2 and Parler-TTS work this way. Unloading kills the process, so its VRAM is freed completely.

**External GPU users.** `engines/llm.py` coordinates with Ollama: `make_room_for_llm()` runs before LLM calls, `unload_llm()` after batch translation, and `release_ollama_vram()` runs when a heavy engine needs the GPU and no agent session is live. On Windows, always read free VRAM through `engines.base.gpu_memory()`, which combines NVML and CUDA. Neither alone is accurate on WDDM.

### Jobs

Heavy endpoints return **202** with a job, `{id, status, progress, message, result, error}`. Job functions receive a `JobContext`:

```python
def my_job(ctx: JobContext) -> dict:
    ctx.progress(0.1, "Loading…")       # persisted (throttled) and checks for cancellation
    sub = ctx.sub(0.1, 0.9)             # map a sub-task's 0..1 into a slice of the bar
    ...
    return {"asset": storage.save_array(audio, sr, kind="my-kind", title="…", project_id=ctx.project_id)}
```

Submit a job with `manager.submit(type, params, fn, pool="gpu"|"cpu")`. Use the `cpu` pool for FFmpeg-only work. Jobs left running when the server stops are marked failed on the next start.

## API

Full interactive reference: <http://127.0.0.1:8765/docs> (OpenAPI JSON at `/openapi.json`).

### Authentication

Create a key in **Developer Tools → API Documentation**. Send it as `Authorization: Bearer em_…`, `X-API-Key: em_…`, or `?api_key=` on WebSocket URLs.

### Example: text to speech (Python)

```python
import time, requests
API, H = "http://127.0.0.1:8765", {"Authorization": "Bearer em_…"}
job = requests.post(f"{API}/api/tts", headers=H, json={
    "text": "Hello from my own voice studio.", "voice_id": "kokoro:af_heart", "speed": 1.0}).json()
while (job := requests.get(f"{API}/api/jobs/{job['id']}", headers=H).json())["status"] not in ("succeeded", "failed"):
    time.sleep(0.5)
asset = job["result"]["asset"]
open("hello.mp3", "wb").write(requests.get(f"{API}/api/assets/{asset['id']}/content?format=mp3", headers=H).content)
```

### Synchronous streaming over HTTP

```bash
curl -X POST "http://127.0.0.1:8765/api/tts/stream?format=wav" -H "Authorization: Bearer em_…" \
     -H "Content-Type: application/json" -d '{"text":"Streams sentence by sentence.","voice_id":"kokoro:am_michael"}' -o out.wav
```

### Main endpoints

| Method & path | Purpose |
|---|---|
| `GET /api/voices` · `PATCH/DELETE /api/voices/{id}` | Voice library |
| `POST /api/voices/clone` (multipart) | Instant or professional clone; needs `samples[]`, `consent_recording`, `speaker_name`, `statement`, `attested` |
| `POST /api/voices/{id}/preview` · `/reference` | Preview audio, or build a preset's reference clip |
| `POST /api/voices/design/preview` · `/design/save` | Voice Design (Parler-TTS) |
| `POST /api/tts` · `/api/tts/batch` · `/api/tts/stream` | Speech generation |
| `GET /api/tts/engines` | Engines with their supported controls and languages |
| `POST /api/vc` | Speech to speech |
| `POST /api/stt` · `/api/diarize` | Transcription (+ diarization), speaker detection |
| `POST /api/audio/isolate` · `/enhance` · `/edit` · `/merge` · `/convert` | Audio processing |
| `POST /api/sfx` | Sound effects |
| `POST /api/dubbing/analyze` → `/api/dubbing/render`, or `/api/dubbing/auto` | Dubbing |
| `POST /api/subtitles` | Subtitles (optionally translated or burned in) |
| `GET/POST/PATCH/DELETE /api/agents` · `/api/conversations` | Agents and history |
| `GET /api/jobs` · `GET /api/jobs/{id}` · `POST /api/jobs/{id}/cancel` | Jobs |
| `GET/POST /api/assets` · `GET /api/assets/{id}/content?format=mp3&download=1` | Files |
| `GET /api/models` · `POST /api/models/{id}/install`, `/load`, `/unload`, `/uninstall` | Model manager |
| `GET /api/system/stats` · `GET/PATCH /api/settings` · `GET/POST/DELETE /api/keys` | System |

### WebSocket protocols

All WebSockets send JSON text frames for events and binary frames for audio: **PCM16 little-endian, mono**. The sample rate is announced in the `start` event.

**`/ws/tts`**
1. The client sends the same JSON body as `POST /api/tts`.
2. The server sends `{"type":"start","sample_rate":24000}`.
3. For each sentence, the server sends `{"type":"progress","index","total","text"}` and then a binary audio frame.
4. When finished, it sends `{"type":"done","asset":{…}}`. The full file is saved.

**`/ws/vc`**
1. The client sends `{"voice_id","sample_rate":16000,"chunk_seconds":2}`.
2. The server replies with `status`, then `start` (24 kHz).
3. The client streams PCM16 microphone frames.
4. The server returns converted chunks plus `{"type":"stats","chunks","latency","rtf","dropped"}`.
5. Send `{"type":"stop"}` to end. If the converter falls behind, stale chunks are dropped to bound latency.

**`/ws/agents/{agent_id}`**

| Direction | Message | Meaning |
|---|---|---|
| client → server | `{"type":"start"}` | Open the session |
| server → client | `start`, `status`, `ready` | Session ready; the agent then speaks its first message if it has one |
| client → server | PCM16 utterance frames, then `{"type":"end_of_utterance","sample_rate":16000}` | Spoken input |
| client → server | `{"type":"text","text":"…"}` | Typed input |
| server → client | `user_transcript` | What the user said |
| server → client | `assistant_delta` (streamed text) | The reply as it's generated |
| server → client | binary audio, one frame per sentence as soon as it's synthesized | The spoken reply |
| server → client | `assistant_done` (`interrupted` flag) | End of the reply |
| client → server | `{"type":"interrupt"}` | Stop the current reply. The browser client sends this automatically when it detects speech (barge-in). |

## Testing

```powershell
cd backend
python -m pytest              # unit + API tests, no models (~20 s)
python -m pytest -m models    # real inference on the downloaded models (GPU/CPU; ~25 min)
python tests\make_e2e_fixtures.py   # generate the synthetic microphone WAVs for the consent E2E test (not stored in git; needs the Kokoro model)
cd ..\frontend
npx tsc -b                    # type check
npx vitest run                # front-end unit tests
npx playwright test           # E2E against a running server (scripts\start.ps1 -NoBrowser); ECHOMIND_URL overrides the URL
```

Run `python` with the main venv's interpreter: `backend\.venv\Scripts\python.exe`, or the base interpreter with `__PYVENV_LAUNCHER__` if the launcher is missing (see CONFIGURATION.md).

| Suite | What it proves |
|---|---|
| `tests/test_unit.py`, `tests/test_api.py` | Text segmentation, DSP, subtitles, editing, auth / CSRF / host checks, uploads, conversions, persistence |
| `tests/test_models.py` | Real inference: TTS round-trips through Whisper, cloning with consent, VC moves towards the target speaker, diarization finds 2 speakers, isolation/denoise raise SNR, sound effects are CLAP-rated closest to their prompt, dubbing output is recognized as the target language, agents answer over WebSocket |
| `tests/test_resources.py` | CPU-only mode, GPU placement, unload frees VRAM, heavy-model exclusivity, CPU fallback under VRAM pressure, Ollama + Chatterbox sharing the GPU |
| `tests/test_aux_and_consent.py` | Venv launcher fallback, auxiliary environment imports, AudioLDM 2 on CPU, CUDA-OOM retry on CPU, Parler-TTS voice design, and every consent case: pass, browser WebM/Opus, silent, noise-only, too short, missing name, wrong speaker, quiet-but-intelligible, invalid and empty files |
| `frontend/e2e/smoke.spec.ts` | Every page renders with no console errors or failed API calls; sidebar navigation; basic generation |
| `frontend/e2e/workflows.spec.ts` | 18 full user workflows: upload → configure → generate → play → download (WAV/MP3 checked by header) |
| `frontend/e2e/consent.spec.ts` | Consent through the real browser microphone path (Chromium plays a WAV as the mic → MediaRecorder WebM/Opus): verified recording and clone creation, silent microphone warning and block, missing-name highlighting |

The model tests check results, not just that something ran:

- TTS output is transcribed back and compared with the input text.
- Consent verification must reject a consent recording spoken by a different voice.
- Converted speech must be closer to the target speaker embedding than to the source.
- Diarization must find exactly two speakers in a two-voice dialogue.
- Isolation and enhancement must raise the SNR against the clean reference.
- Dubbing output must be recognized by Whisper as the target language.

### Consent check API

`POST /api/voices/consent/check` (multipart: `recording`, `speaker_name`, `statement`, optional `samples[]`) returns a job. Its result contains:

- `passed`, `problems[]` and `warnings[]`
- `audio` (status, duration, peak/RMS dBFS, speech seconds)
- `transcript`
- `statement` (score, word-by-word `heard` flags, missing words)
- `name` (per-token closest match)
- `speaker_similarity`

Nothing is stored, and passing this check never creates a voice. `POST /api/voices/clone` re-runs the same verification on the server.

## Security notes

- The server binds to `127.0.0.1`. Requests whose `Host` header isn't loopback (or in `ECHOMIND_ALLOWED_HOSTS`) are rejected, which blocks DNS rebinding.
- Unauthenticated writes from the browser must carry `X-EchoMind-Client` and a loopback `Origin`. Other websites can't add that header without a CORS preflight, which the server never grants, so they can't drive the API.
- WebSockets require a loopback `Origin` or an API key.
- API keys are stored as SHA-256 hashes, compared in constant time, and can be revoked.
- Uploads are limited by extension and size and probed for real media streams. They're stored under random UUID names, and every path is resolved inside the data directory.
