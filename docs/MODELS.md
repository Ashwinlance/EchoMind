# Models, Licences & Hardware

Every model runs locally. Weights are stored in `data\models`. For measured speed and VRAM on the development machine, see [BENCHMARKS.md](BENCHMARKS.md).

Download sizes are the actual on-disk sizes after download. VRAM figures are peak usage measured during inference on an RTX 3050 Ti 4 GB, including the CUDA context.

| Model | Used for | Licence | Commercial use | Download | Peak VRAM (measured) | Languages | Status on dev machine |
|---|---|---|---|---|---|---|---|
| [Kokoro-82M](https://huggingface.co/hexgrad/Kokoro-82M) | Preset-voice TTS, agent speech | Apache-2.0 | ✅ | 330 MB | 0.32 GB (fast on CPU too) | en (US/UK), es, fr, hi, it, ja*, pt, zh* | tested |
| [Chatterbox](https://huggingface.co/ResembleAI/chatterbox) | Cloned-voice TTS with emotion & stability control | MIT | ✅ | 3.1 GB | 3.4–3.6 GB | en | tested |
| Chatterbox Multilingual | Cloned-voice TTS, dubbing | MIT | ✅ | 2.9 GB (same repo) | 3.3 GB | 23: ar da de el en es fi fr he hi it ja ko ms nl no pl pt ru sv sw tr zh | tested |
| [Chatterbox Turbo](https://huggingface.co/ResembleAI/chatterbox-turbo) | Low-latency English cloning, paralinguistic tags | MIT | ✅ | 3.8 GB | 3.0 GB | en | tested |
| Chatterbox VC | Speech to speech, live voice changer | MIT | ✅ | shared with Chatterbox | 1.0–1.4 GB | any | tested |
| [faster-whisper](https://github.com/SYSTRAN/faster-whisper) tiny → large-v3-turbo | Transcription, language ID, subtitles, consent check | MIT | ✅ | 75 MB – 1.6 GB | 0.3 GB (`small`, int8) | 99 | `small` tested; `base` load/unload tested; others download on first use |
| [SpeechBrain ECAPA](https://huggingface.co/speechbrain/spkrec-ecapa-voxceleb) | Diarization, consent voice match | Apache-2.0 | ✅ | 85 MB | 0.1–0.2 GB | any | tested |
| Silero VAD (bundled in faster-whisper) | Voice activity detection | MIT | ✅ | – | CPU | any | tested |
| [HT-Demucs v4](https://github.com/facebookresearch/demucs) (+ fine-tuned) | Voice isolation, dubbing background | MIT | ✅ | 80 / 320 MB | ~1 GB during separation | any | `htdemucs` tested; `htdemucs_ft` downloads on first use |
| [DeepFilterNet 3](https://github.com/Rikorose/DeepFilterNet) | Noise removal | MIT / Apache-2.0 | ✅ | 10 MB | 0.2 GB | any | tested |
| [AudioLDM 2](https://huggingface.co/cvssp/audioldm2) | Sound effects (runs in `.venv-aux`) | **CC-BY-NC-SA-4.0** (verified from the model card metadata and README) | ❌ **non-commercial only** | 4.2 GB | 1.2 GB (fp16 + CPU offload; 1.39 GB total GPU use measured) | en prompts | tested on GPU and CPU (CLAP-verified) |
| [Parler-TTS Mini v1](https://huggingface.co/parler-tts/parler-tts-mini-v1) *(optional)* | Voice Design (runs in `.venv-aux`) | Apache-2.0 (verified; its DAC codec `parler-tts/dac_44khZ_8kbps` is MIT) | ✅ | 3.3 GB | ~2.1 GB (fp16, measured) | en | installed and tested (`scripts\install.ps1 -VoiceDesign`) |
| Ollama LLM (default `gemma3:4b`) | Translation, voice agents | [Gemma Terms of Use](https://ai.google.dev/gemma/terms) | ✅ subject to Gemma terms and prohibited-use policy | 3.3 GB | ~1.6 GB GPU + rest on CPU (Ollama splits it) | multilingual | tested |

### Licence restrictions to be aware of

- **AudioLDM 2** weights are CC-BY-NC-SA-4.0: personal and non-commercial use only. Sound effects you generate inherit that restriction. The Model Manager flags it as non-commercial.
- **Gemma 3** is covered by Google's Gemma Terms of Use, which include a prohibited-use policy. Swap in an Apache-2.0 model (e.g. `qwen3:4b`) in Settings if you need different terms.
- **Chatterbox (MIT)** embeds an imperceptible watermark in every output (see below). Don't attempt to remove it.
- Everything else is MIT or Apache-2.0.

\* Japanese and Chinese Kokoro voices need `pip install misaki[ja]` / `misaki[zh]`.

**Watermarking.** Chatterbox embeds Resemble AI's imperceptible [Perth](https://github.com/resemble-ai/Perth) watermark in all generated audio. This happens inside the library.

## Capabilities: what each feature needs

EchoMind only shows controls that the selected engine actually supports. `GET /api/tts/engines` reports them.

| Control | Kokoro | Chatterbox | Multilingual | Turbo |
|---|---|---|---|---|
| Speed | native | post-processed (pitch-preserving time-stretch) | post-processed | post-processed |
| Emotion intensity (exaggeration) | – | ✅ | ✅ | – |
| Stability (CFG weight) | – | ✅ | ✅ | – |
| Creativity (temperature), seed | – | ✅ | ✅ | ✅ |
| Accent | via voice choice (US/UK/IN…) | from the reference audio | from the reference audio | from the reference audio |
| `[laugh]`, `[sigh]` tags | – | – | – | ✅ |

### Voice cloning: what is and isn't happening

- **Instant clone.** One sample, used zero-shot as the reference. No training.
- **Professional clone.** 3+ samples, processed as follows:
  1. Each sample is checked for signal-to-noise ratio and denoised if noisy.
  2. Non-speech is removed (VAD).
  3. The cleanest segments are concatenated into a 12 s reference.
  4. The speaker embedding is averaged across all samples. This gives a more stable timbre than any single clip.

  Model weights are **not** fine-tuned. Fine-tuning a TTS model needs far more VRAM and hours of data. That's out of scope for a 4 GB GPU, but it's possible on a rented GPU using the upstream projects' training scripts.
- **Preset voices with cloning engines.** The first time a preset is used with Chatterbox or voice conversion, EchoMind generates a reference clip with Kokoro. Every preset then gains emotion control and 23 languages.

### Real-time voice conversion

Zero-shot conversion runs chunk by chunk. On an RTX 3050 Ti, expect about chunk length + processing time of delay (roughly 2–3 s with 2 s chunks). This is near-real-time, not studio-monitor latency. True low-latency conversion needs a per-voice trained model such as RVC, which is not bundled.

## The auxiliary environment (`backend\.venv-aux`)

Chatterbox pins `transformers==5.2` and `diffusers==0.29`. With those versions, AudioLDM 2 can't even be imported (`cannot import name 'FLAX_WEIGHTS_NAME'`), and Parler-TTS needs `transformers==4.46.1` exactly.

Both engines therefore run in a second Python environment as a subprocess worker (`engines/aux_worker.py`). That environment is pinned in `backend
equirements-aux.txt`:

| Package | Version | Why |
|---|---|---|
| torch / torchaudio | 2.6.0 (+cu124 on NVIDIA) | Matches the main environment's CUDA build |
| transformers | **4.46.1** | The only version that satisfies both diffusers 0.32.2 and parler-tts 0.2.3 (AudioLDM 2 re-tested on it, including the CLAP semantic check) |
| diffusers | 0.32.2 | AudioLDM 2 pipeline |
| protobuf | 4.x | `descript-audiotools` requires < 5 |
| pip | latest | So `python -m pip` works for troubleshooting |

`scripts\install.ps1` creates and repairs this environment. When the environment is loaded, the worker reports its `sys.prefix`, and EchoMind refuses to use it unless that is `backend\.venv-aux`. Unloading an engine kills its worker process, which frees all of its VRAM.

**If `python.exe` disappears from a venv** (observed here: a security product removed the launcher from both venvs and blocked re-creating it), EchoMind and the scripts start the base interpreter named in `pyvenv.cfg`, with `__PYVENV_LAUNCHER__` set. That is exactly what the missing launcher does, and the result is verified via `sys.prefix`. The installer first tries to restore the launcher (`uv venv --allow-existing`) and reports clearly if Windows refuses.

## Voice Design

Voice Design is an **optional** install, because it adds about 3.5 GB of weights and around 60 extra packages:

```powershell
powershell -ExecutionPolicy Bypass -File scripts\install.ps1 -VoiceDesign          # full install incl. Voice Design
powershell -ExecutionPolicy Bypass -File scripts\install.ps1 -Only voice-design,verify   # add it to an existing install
```

It installs pinned PyPI releases listed in `backend
equirements-voice-design.txt`: `parler-tts==0.2.3`, `descript-audio-codec-unofficial==1.0.0` and `descript-audiotools-unofficial==0.7.4`. The last two are re-publications of Descript's MIT-licensed codec, released alongside parler-tts 0.2.3. All three were reviewed before adoption:

- Their SHA-256 matches PyPI.
- Their build scripts contain no install-time hooks, network access or shell commands.
- The only runtime download code points at Descript's own GitHub releases, and Parler-TTS does not use it.

Each request generates candidate voices from your description. Candidates that come out silent or truncated are retried with a new seed; they are never shown as results. Saved designs become reference voices, which you can use with Chatterbox for emotion control and 23 languages.

## Hardware strategy (4 GB VRAM)

| Mechanism | What it does |
|---|---|
| Lazy loading | Models load on first use. Nothing is loaded at startup. |
| Exclusive heavy models | Chatterbox, Demucs, AudioLDM 2, Parler and Whisper medium/large are "heavy". Loading one evicts the others from the GPU. |
| VRAM-aware placement | Before loading, free VRAM is compared with the model's measured peak (+200 MB). Least-recently-used EchoMind models are unloaded first. Then an *idle* Ollama model is asked to release VRAM. If it still doesn't fit, the model goes to the CPU (in *auto* mode). |
| Accurate free-VRAM reading on Windows | On WDDM, NVML misses this process's reservations and `cudaMemGetInfo` misses other processes, so EchoMind uses the smaller of the two (both measured, see `engines/base.py`). |
| Small overcommit on Windows | If at least 85 % of the requirement is free, the model still goes to the GPU. The driver spills the rest into shared memory: Chatterbox measured RTF 1.31 this way vs 6.68 on CPU. Set `ECHOMIND_VRAM_OVERCOMMIT=1.0` to disable. |
| OOM fallback | A CUDA out-of-memory during load retries on the CPU. |
| LLM coordination | Before every Ollama call, heavy EchoMind models are unloaded, because otherwise Ollama's llama-server crashed with `CUDA error: shared object initialization failed`. After batch translation Ollama is asked to unload (`keep_alive: 0`), so speech generation gets the GPU back. During live agent sessions the LLM stays resident. |
| Quantization | Whisper runs `int8_float16` on GPU and `int8` on CPU. AudioLDM 2 runs fp16 with model CPU-offload. Parler runs fp16. Chatterbox stays fp32: its code hard-codes fp32 inputs, so fp16/bf16 failed. |
| Single GPU worker | Inference is serialized, so two jobs never fight for VRAM. FFmpeg-only jobs run in parallel on CPU workers. |
| Agents | Kokoro (light) is used for preset-voice agents, and STT is capped at Whisper `small`. With `gemma3:4b` split 54 % CPU / 46 % GPU, warm replies start speaking in about 1 s. |

### What 4 GB means in practice

- **Chatterbox needs about 3.4–3.6 GB.** It gets the GPU only when little else is resident. With Ollama or other GPU apps active, it runs on the CPU, about 5× slower (RTF ~6.7). Kokoro, Whisper, ECAPA, DeepFilterNet and Demucs fit comfortably alongside each other.
- **Windows itself holds about 0.6–0.8 GB** for the desktop compositor and other apps, so roughly 3.2 GB is actually free at idle.

### Larger GPUs

Nothing needs changing. With 8 GB or more, several models simply stay resident and fewer swaps happen. Use the Model Manager to pre-load the models you use most.
