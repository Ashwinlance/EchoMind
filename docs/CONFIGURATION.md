# Installation & Configuration

## Install

```powershell
powershell -ExecutionPolicy Bypass -File scripts\install.ps1 [-Cpu] [-SkipModels] [-PullLlm] [-VoiceDesign] [-Only <components>]
```

| Flag | Effect |
|---|---|
| `-Cpu` | Install CPU-only PyTorch, even if an NVIDIA GPU is present |
| `-SkipModels` | Skip the ~7 GB essential model download; models then download on first use |
| `-PullLlm` | Run `ollama pull gemma3:4b`, used for agents and dubbing translation |
| `-VoiceDesign` | Also install the optional Voice Design engine (Parler-TTS 0.2.3, pinned PyPI releases) and its 3.5 GB model |
| `-Only a,b,…` | Install or repair only some components: `main`, `aux`, `voice-design`, `frontend`, `models`, `verify`. Accepts `aux,verify`, `aux, verify` or `aux verify`; unknown names are rejected. |

Examples:

```powershell
scripts\install.ps1 -Only aux,verify                 # repair the auxiliary environment (Sound Effects / Voice Design runtime)
scripts\install.ps1 -Only voice-design,verify        # add Voice Design to an existing install
scripts\install.ps1 -Only verify                     # just check both environments
```

**Safe to re-run.** Existing environments are reused, satisfied packages are not reinstalled, and `npm ci` runs only when `package-lock.json` changed (a hash is kept in `node_modules\.echomind-lock.sha256`). Models that are already downloaded are skipped. Every run writes a full log to `data\logs\install-<date>-<time>.log`. If a step fails, the installer names the step and points to that log.

**Install location:** keep the folder path short (≤ 90 characters, e.g. `C:\echomind` or `C:\Users\<you>\echomind`) unless Windows long-path support is enabled. The installer checks this and stops with instructions.

The installer creates two environments with [uv](https://github.com/astral-sh/uv), both Python 3.11. Python 3.10+ is only needed on PATH to run uv; uv downloads 3.11 itself.

| Environment | Holds | Pinned in |
|---|---|---|
| `backend\.venv` | the server and the main engines (Chatterbox, Kokoro, Whisper, Demucs, …) | `constraints.txt`: torch 2.6, transformers 5.2 (Chatterbox), numpy < 2, setuptools < 81 (the Perth watermarker imports `pkg_resources`) |
| `backend\.venv-aux` | AudioLDM 2 and optional Voice Design, run as a subprocess | `requirements-aux.txt` (transformers 4.46.1, diffusers 0.32.2, protobuf 4.x, pip) and `requirements-voice-design.txt` |

**If a venv's `python.exe` launcher is missing or blocked** (some security products quarantine it), the installer first tries to restore it. If Windows refuses, it says so clearly and continues through the base interpreter named in `pyvenv.cfg`. That base interpreter is what the launcher itself starts, and the installer verifies it via `sys.prefix`. `start.bat`, `start.ps1`, `dev.ps1` and the app (for the auxiliary worker) use the same fallback, so EchoMind keeps working. Restore the launcher from your security software's quarantine when convenient.

The installer finishes by importing every engine library in both environments and checking that `pip` works in the auxiliary one, so an incomplete install can't pass silently.

## Start

| Command | What it does |
|---|---|
| `scripts\start.bat`, or the **EchoMind** desktop shortcut | Checks the environments (installs nothing), starts the backend (:8765) and the web UI (:8766) in the background, waits until both answer, and opens <http://127.0.0.1:8766>. If EchoMind is already running, it only opens the browser. |
| `scripts\start.ps1 -Port 9000 -UiPort 9001 -NoBrowser` | Same, on other ports, without opening the browser |
| `scripts\stop.bat`, or the **Stop EchoMind** desktop shortcut | Stops EchoMind's backend and web UI (see below) |
| `scripts\create-shortcuts.ps1` | Creates the **EchoMind** and **Stop EchoMind** desktop shortcuts for this folder. `-EnableStartup` also starts EchoMind in the background when you sign in to Windows (off unless you run this); `-DisableStartup` turns that off again; `-Remove` deletes the shortcuts. |
| `scripts\dev.ps1` | Development: backend on :8765 and the Vite dev server with hot reload on <http://127.0.0.1:5173>; Ctrl+C stops both |
| `python -m echomind.cli models` (run in `backend` with the venv's interpreter) | List models and their status |
| `python -m echomind.cli download --essential` (or `--all`, or model ids such as `parler-mini`) | Download model weights; resumes after interruptions |

**How the launcher works.**

- **Background servers:** the servers run as background processes without windows, so they keep running after the launcher's window closes.
- **Logs and state:** the launcher records each server's process id, start time and program in `data\run\launcher.json`. It logs to `data\logs\launcher.log`, and each server's console output goes to `data\logs\backend.*.log` and `webui.*.log`.
- **No duplicates:** a second double-click finds the running EchoMind and only opens the browser. Two launches at the same moment wait for each other.
- **Ports:** the web UI uses port 8766 rather than Vite's usual 5173, so it doesn't collide with other Vite projects. `scripts\dev.ps1` still uses 5173. The backend also keeps serving the built UI (`frontend\dist`) on 8765.

**What Stop stops.** Only processes it can prove are EchoMind's:

- the servers recorded by the launcher (same process id, start time and program)
- an EchoMind backend started another way: Python running `echomind.cli serve` with this folder's `backend\.venv` loaded
- a web UI started another way: Vite running from this folder's `frontend`
- the children of those servers (FFmpeg, the sound-effects worker, esbuild)

Other Python and Node.js programs are never touched. A job that was still running is marked as failed the next time EchoMind starts.

## Environment variables

All are optional. EchoMind reads them from the process environment at startup. It does **not** load `.env` files, so set them in the shell that starts EchoMind (for example `$env:ECHOMIND_DATA_DIR = "D:\echomind-data"` in PowerShell). A commented template of every variable is in [`.env.example`](../.env.example).

`scripts\start.bat` and `scripts\start.ps1` set `ECHOMIND_PORT` from their `-Port` parameter (default 8765). With those scripts, use `-Port` rather than the variable.

| Variable | Default | Purpose |
|---|---|---|
| `ECHOMIND_DATA_DIR` | `echomind\data` | Database, uploads, outputs, model weights, logs |
| `ECHOMIND_HOST` | `127.0.0.1` | Bind address. Change it only together with `ECHOMIND_ALLOWED_HOSTS` and API keys. |
| `ECHOMIND_PORT` | `8765` | HTTP port |
| `ECHOMIND_ALLOWED_HOSTS` | (empty) | Extra hostnames accepted in the `Host` header, comma separated (e.g. `myserver.lan`) |
| `ECHOMIND_DATABASE_URL` | SQLite in the data dir | Any SQLAlchemy URL, e.g. `postgresql+psycopg://user:pass@host/echomind` (also run `pip install psycopg[binary]`) |
| `ECHOMIND_FRONTEND_DIST` | `frontend\dist` | Location of the built UI |
| `HF_HOME`, `TORCH_HOME` | inside the data dir | Model caches |
| `ECHOMIND_VRAM_OVERCOMMIT` | `0.85` on Windows, `1.0` elsewhere | Fraction of a model's VRAM requirement that must be free to place it on the GPU (Windows can spill a small overshoot to shared memory). `1.0` = strict. |
| `HF_HUB_DOWNLOAD_TIMEOUT` | `60` | Seconds without data before a model download is retried. |
| `HF_HUB_DISABLE_XET` | `1` | Use plain HTTP model downloads (honour the timeout, resume partial files). The hf_xet backend stalled mid-file on the development machine without timing out. Set `0` to opt back in. |

## In-app settings

Open **Workspace → Settings**.

- **Inference device:** *auto* uses the GPU and falls back to the CPU. *GPU only* or *CPU only* forces one. Changing this unloads all models.
- **Keep light models loaded:** keeps Kokoro and small Whisper models resident between jobs.
- **Default transcription model:** used by dubbing, subtitles, consent checks and agents. Agents cap it at `small` for latency.
- **Default LLM and Ollama URL:** the model used for translation and agents. Any Ollama chat model works. `gemma3:4b` is a good balance on a 4 GB GPU.
- **Require API key for every request:** when this is off, the browser UI on this computer is trusted. Scripts and other devices always need a key.
- **Hugging Face token:** only needed for gated models. It's stored in the local database and never returned by the API.
- **Max upload size:** limit for uploaded files.

## Data layout

```
data/
  echomind.db        SQLite database (projects, voices, jobs, agents, API keys, settings)
  assets/            uploads and generated files (UUID names)
  voices/            cached speaker conditionals per voice
  cache/             converted downloads, temporary files
  models/            Hugging Face and Torch caches
  logs/echomind.log  rotating application log
  bin/ffmpeg.exe     FFmpeg (copied from imageio-ffmpeg if not on PATH)
```

To back up, copy the `data` folder while EchoMind is stopped. The `models` subfolder can be skipped because it can be downloaded again.

## Optional: remote GPU

The UI and API are the same whether the backend runs locally or elsewhere. To use a rented GPU:

1. Run the backend on the GPU machine with `ECHOMIND_HOST=0.0.0.0` and `ECHOMIND_ALLOWED_HOSTS=<its hostname>`. Put it behind HTTPS (e.g. a reverse proxy or SSH tunnel).
2. Create an API key there, under Developer Tools → API Documentation.
3. Point a local development UI at it: `set ECHOMIND_BACKEND=https://gpu-host:8765` and run `npm run dev` in `frontend`. Scripts can call the remote API directly with the key.

Simplest of all is an SSH tunnel (`ssh -L 8765:127.0.0.1:8765 gpu-host`). The remote server then looks local, and no host or key changes are needed.

## PostgreSQL

Tables are created automatically on startup with SQLAlchemy `create_all`, using portable types (JSON, timestamps with time zones). To move from SQLite:

1. Start once with `ECHOMIND_DATABASE_URL` pointing at an empty PostgreSQL database.
2. Copy the rows across with any SQLite → PostgreSQL tool (e.g. `pgloader`).

Schema migrations aren't automated yet (see [FEATURES.md](FEATURES.md)).
