# Troubleshooting

The application log is at `data\logs\echomind.log`. Every failed job also shows its error in **Home → Activity**.

| Symptom | Cause / fix |
|---|---|
| `CERTIFICATE_VERIFY_FAILED` / `invalid peer certificate: UnknownIssuer` while downloading | Antivirus or a corporate proxy is inspecting HTTPS. EchoMind uses `truststore` (the Windows certificate store) for model downloads. For installs, set `UV_SYSTEM_CERTS=1` (the installer does this). |
| "The GPU ran out of memory" | Close other GPU applications (games, browsers with hardware acceleration, large Ollama models). Unload models in **Model Manager**. Or set the device to *CPU only* in Settings. With 4 GB, avoid running an LLM larger than ~4B while generating speech. |
| First generation is slow | The model is downloading or loading. Later runs reuse the loaded model. Pre-download with `python -m echomind.cli download --essential`. |
| Kokoro fails with "No package installer found" (spaCy) | The `en_core_web_sm` wheel is missing. Re-run `scripts\install.ps1`, which installs it from `requirements.txt`. |
| Chatterbox fails with `'NoneType' object is not callable` | `setuptools` ≥ 81 removed `pkg_resources`, which the Perth watermarker needs. Fix: `python -m uv pip install --python backend\.venv "setuptools<81"`. |
| `python.exe` vanished from `backend\.venv\Scripts` / `.venv-aux\Scripts`, and re-creating it fails with "Access is denied" | Most likely a security product quarantined the venv launcher and now blocks its file name. On the development machine Windows Defender logged nothing, and the responsible product could not be identified. EchoMind keeps working: the scripts and the app start the base interpreter named in `pyvenv.cfg`. To restore the launcher, release it from your security software's quarantine or add an exclusion for the EchoMind folder, then run `scripts\install.ps1 -Only main,aux,verify`. |
| Installer stops with "The EchoMind folder path is too long" | Windows long-path support is off, and some Python files sit ~163 characters below the project folder. Move EchoMind to a short path such as `C:\echomind`, or enable long paths (the message shows the command) and re-run. |
| Installer stops at "Verifying the installation" | One of the Python environments is incomplete. Read the import error shown. Most often a network drop interrupted a download: just re-run `scripts\install.ps1`, which is safe to repeat. |
| `error resolving DNS` / `No such host is known` during install | A temporary network or DNS failure. Re-run the installer; already downloaded packages are reused from the uv cache. |
| Dubbing / subtitles fail with "Ollama could not run the model (HTTP 500)" | Ollama's model server crashed while loading. On Windows this happens when the GPU is already full, because Ollama can't see other processes' VRAM. EchoMind unloads its own heavy models before every LLM call. If it still happens, close other GPU apps or pick a smaller model in Settings. Ollama's own log is `%LOCALAPPDATA%\Ollama\server.log`. |
| "AudioLDM 2 is not available: the auxiliary environment (backend\.venv-aux) is not installed" or "Voice Design needs Parler-TTS … the auxiliary environment … is not installed" | Older EchoMind builds decided this solely from whether `backend\.venv-aux\Scripts\python.exe` exists. If a security product removes that launcher, the environment is intact but was reported as missing. Current builds run the base interpreter from `pyvenv.cfg` instead, verified via `sys.prefix`. Run `scripts\install.ps1 -Only aux,verify` to repair or confirm the environment. |
| Speech is slow although a GPU is present | Another app (often Ollama right after an agent session) is holding VRAM, so the model went to the CPU. **System Monitor** shows where each model is loaded. Wait for Ollama's 5-minute keep-alive to expire (EchoMind also asks it to unload), or unload models in Model Manager. |
| Voice agents / dubbing: "Ollama is not running" or "No local LLM available" | Install Ollama from <https://ollama.com>, start it, then run `ollama pull gemma3:4b`. Check the URL in Settings. |
| Agent replies are slow | Use a small model (`gemma3:4b`, `llama3.2:3b`) and a preset (Kokoro) voice for the agent. Large models such as `gemma4:26b` run mostly on CPU. |
| Agent keeps interrupting itself | Use headphones, or raise **Mic sensitivity** on the Agent Testing page. |
| Voice changer lags | Zero-shot conversion on 4 GB runs at about real-time speed per chunk. Use 2–3 s chunks. The page shows RTF; values > 1 mean it can't keep up. |
| "Consent verification failed: the consent recording is silent … your microphone delivered no sound" | The browser recorded pure silence: every sample was zero. Check Windows **Settings → Privacy & security → Microphone**, making sure "Let apps access your microphone" and "Let desktop apps access your microphone" are on. Pick the right input in the microphone selector next to **Record**, and check any hardware mute switch. While recording, the level meter should move; EchoMind warns "No sound is reaching the browser" after 2 s of silence. Play the recording back before submitting. |
| "Consent verification failed: the recording does not match the consent statement" or "the speaker's name … was not heard" | The panel shows exactly which words were heard and which are missing (struck through), plus the closest word heard for each name part. Read the full statement, including the name exactly as typed (check for typos in the name field), then **Record again**. Uploading other audio (e.g. generated speech) instead of the speaker reading the statement is rejected by design. |
| "Only X s of speech found" when cloning | Provide at least 10 s of clear, single-speaker speech. |
| Subtitles can't be burned in | The FFmpeg build lacks libass. Download the SRT/VTT instead, or put a full FFmpeg build on `PATH` (it takes precedence). |
| Voice Design: "Parler-TTS is not installed in backend\.venv-aux" | Run `scripts\install.ps1 -Only voice-design,verify`. This installs pinned PyPI releases (parler-tts 0.2.3) and downloads the 3.5 GB model; the download resumes if interrupted. |
| Port 8765 already in use | `scripts\start.ps1 -Port 9000` |
| `Host not allowed` (421) | You're accessing EchoMind through a hostname other than localhost. Add it to `ECHOMIND_ALLOWED_HOSTS`. |
| `Cross-site request blocked` (403) from a script | Scripts must authenticate with an API key: `Authorization: Bearer em_…`. |
| Jobs show "Interrupted: the server was restarted" | Jobs run in-process. Re-run them after a restart. |

## Resetting

- **Reset the database:** stop EchoMind and delete `data\echomind.db`. Generated files remain in `data\assets`.
- **Re-download a model:** use **Delete weights** in Model Manager, or delete it from `data\models\huggingface\hub`.
