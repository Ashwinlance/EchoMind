# EchoMind

**Your Voice. Your Intelligence. Your Studio.**

EchoMind is a self-hosted AI voice platform. You can generate speech, clone and design voices, transcribe, dub, isolate, enhance and edit audio, and talk to voice agents. Everything runs on your own computer with open-source models. There are no subscriptions, credits or usage limits.

## Features

| Area | What you get | Engine |
|---|---|---|
| Text to speech | 26 preset voices; emotion, stability, speed and creativity controls; sentence streaming; batch; WAV and MP3 | Kokoro-82M, Chatterbox, Chatterbox Turbo |
| Multilingual | 23 languages with any voice, including Hindi, Arabic, Japanese and Chinese | Chatterbox Multilingual |
| Voice cloning | Instant (one sample) and professional (3+ samples, cleaned and averaged). Consent verification is required. | Chatterbox, ECAPA, Whisper |
| Voice design | New voices from a text description | Parler-TTS Mini (optional install) |
| Speech to speech | Re-voice a recording (offline), or convert live from your microphone | Chatterbox VC |
| Speech to text | 99 languages, word timestamps, speaker labels, TXT, SRT, VTT and JSON | faster-whisper |
| Speaker detection | Who spoke when, with RTTM export | Silero VAD + SpeechBrain ECAPA |
| Isolation and enhancement | Separate voice from music; neural denoise; loudness normalization | Demucs v4, DeepFilterNet 3, FFmpeg |
| Sound effects | Text to sound (ambience, foley, cinematic) | AudioLDM 2 |
| Dubbing | Transcribe, translate, review lines, assign voices per speaker, then render and mux the video | Whisper + local LLM + Chatterbox |
| Subtitles | Captions, optionally translated, burned into the video | Whisper + local LLM + FFmpeg |
| Voice agents | Real-time voice conversations over WebSocket, with interruption and history | Whisper + Ollama + Kokoro/Chatterbox |
| Audio editor | Trim, cut, silence, fade, gain, normalize, speed, reverse, merge, convert | NumPy + FFmpeg |
| Developer tools | REST and WebSocket API, API keys, OpenAPI docs, playground, model manager, system monitor | FastAPI |

## Quick start (Windows)

You need **Python 3.10+**, **Node.js 20+**, about **25 GB** of free disk space, and optionally **Ollama** (used for agents and dubbing translation).

```powershell
cd echomind
powershell -ExecutionPolicy Bypass -File scripts\install.ps1 -PullLlm
powershell -ExecutionPolicy Bypass -File scripts\create-shortcuts.ps1
```

The last command puts **EchoMind** and **Stop EchoMind** shortcuts on your desktop.

- Double-click **EchoMind** (or run `scripts\start.bat`). It starts EchoMind in the background, waits until it's ready, and opens <http://127.0.0.1:8766> in your browser. If EchoMind is already running, it just opens the browser.
- Double-click **Stop EchoMind** (or run `scripts\stop.bat`) to stop it. Only EchoMind's own processes are stopped.
- Starting EchoMind when you sign in to Windows is off by default. Turn it on with `scripts\create-shortcuts.ps1 -EnableStartup`.

The installer:
- detects an NVIDIA GPU and installs CUDA PyTorch, or CPU PyTorch if there's no GPU
- builds the web UI
- downloads the essential models (about 7 GB)

Other models download the first time you use them. You can also download them from **Developer Tools → Model Manager**.

**Optional:** install Voice Design with `scripts\install-voice-design.ps1`. See [docs/MODELS.md](docs/MODELS.md#voice-design) for why it is a separate step.

## Hardware

EchoMind was developed and tested on an **i7-11800H, 16 GB RAM, RTX 3050 Ti (4 GB VRAM)**.

- A resource manager keeps at most one heavy model on the GPU at a time.
- It checks free VRAM before loading a model, which accounts for other apps such as Ollama.
- If a model doesn't fit, it unloads others first. If the GPU runs out of memory, it falls back to the CPU.

Every feature also works CPU-only, just slower. Measured timings are in [docs/MODELS.md](docs/MODELS.md).

## Documentation

- [Installation & configuration](docs/CONFIGURATION.md) (environment variables: [`.env.example`](.env.example))
- [Models, licences & hardware notes](docs/MODELS.md)
- [Developer guide, API & testing](docs/DEVELOPER.md)
- [Troubleshooting](docs/TROUBLESHOOTING.md)
- [Voice-cloning consent verification](docs/CONSENT.md)
- [Feature checklist & test status](docs/FEATURES.md)
- [Phase 1 audit](docs/AUDIT.md)

## Responsible use

- **Consent is required for cloning.** Every cloned voice needs a recorded consent statement. EchoMind checks the recording against the statement and the speaker's name, and compares speaker embeddings to confirm the samples come from the same person.
- **Outputs are watermarked.** Chatterbox outputs carry Resemble AI's imperceptible Perth watermark.
- **One model is non-commercial.** AudioLDM 2 (sound effects) weights are CC-BY-NC-SA-4.0, so personal and non-commercial use only. The Model Manager flags this.

EchoMind is an independent project. It isn't affiliated with, and doesn't use code or assets from, any commercial voice platform.
