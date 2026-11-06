"""Standalone worker run inside the auxiliary .venv-aux environment (transformers 4.x).

Engines whose dependencies conflict with Chatterbox's (transformers 5.x / diffusers 0.29) run here.
Protocol: one JSON object per line on stdin; one JSON reply per line on stdout.
  {"cmd": "load", "engine": "audioldm2" | "parler", "device": "cuda"}
  {"cmd": "generate", ...engine-specific fields..., "out": "C:/.../x.wav"}
  {"cmd": "quit"}
Progress for long operations is reported as {"progress": 0.4, "message": "..."} lines before the reply.
This file must not import echomind: it runs under a different interpreter.
"""
from __future__ import annotations

import json
import sys
import traceback

try:  # verify TLS with the OS certificate store (antivirus / proxy TLS inspection)
    import truststore

    truststore.inject_into_ssl()
except ImportError:
    pass

state: dict = {}


def send(**kw) -> None:  # noqa: ANN003
    sys.stdout.write(json.dumps(kw) + "\n")
    sys.stdout.flush()


# --- AudioLDM 2 --------------------------------------------------------------------

def load_audioldm2(device: str) -> None:
    import torch
    from diffusers import AudioLDM2Pipeline

    dtype = torch.float16 if device == "cuda" else torch.float32
    pipe = AudioLDM2Pipeline.from_pretrained("cvssp/audioldm2", torch_dtype=dtype, use_safetensors=True)
    if device == "cuda":
        pipe.enable_model_cpu_offload()  # only the active sub-model sits in VRAM
    else:
        pipe.to("cpu")
    state.update(model=pipe, device=device)


def gen_audioldm2(req: dict) -> dict:
    import soundfile as sf
    import torch

    steps = int(req["steps"])
    seed = req.get("seed")
    g = torch.Generator("cpu").manual_seed(int(seed) if seed is not None else int(torch.seed() % 2**31))

    def cb(step, timestep, latents):  # noqa: ANN001 - AudioLDM2 uses the legacy callback API
        send(progress=(step + 1) / max(1, steps), message=f"Diffusion step {step + 1}/{steps}")

    out = state["model"](
        req["prompt"], negative_prompt=req.get("negative") or None, num_inference_steps=steps,
        audio_length_in_s=float(req["seconds"]), num_waveforms_per_prompt=int(req["n"]), generator=g, callback=cb, callback_steps=1,
    )
    paths = []
    for i, a in enumerate(out.audios):
        p = f"{req['out']}.{i}.wav"
        sf.write(p, a, 16000)
        paths.append(p)
    return {"paths": paths, "sr": 16000}


def clap_score(req: dict) -> dict:
    """Cosine similarity between an audio file and each text, using AudioLDM2's bundled CLAP model."""
    import soundfile as sf
    import torch

    pipe = state["model"]
    audio, sr = sf.read(req["path"], dtype="float32")  # caller provides 48 kHz mono
    assert sr == 48000, "clap_score expects 48 kHz audio"
    if "clap_cpu" not in state:  # separate fp32 CPU copy: the pipeline's copy is managed by CPU-offload hooks
        from transformers import ClapModel

        state["clap_cpu"] = ClapModel.from_pretrained("cvssp/audioldm2", subfolder="text_encoder", torch_dtype=torch.float32).eval()
    clap = state["clap_cpu"]
    with torch.inference_mode():
        feats = pipe.feature_extractor([audio], return_tensors="pt", sampling_rate=48000).input_features
        a = clap.get_audio_features(input_features=feats.float())
        tok = pipe.tokenizer(req["texts"], padding=True, return_tensors="pt")
        t = clap.get_text_features(**tok)
        a = a / a.norm(dim=-1, keepdim=True)
        t = t / t.norm(dim=-1, keepdim=True)
        return {"scores": (a @ t.T).squeeze(0).float().cpu().tolist()}


# --- Parler-TTS (voice design) -------------------------------------------------------------

def load_parler(device: str) -> None:
    import torch
    from parler_tts import ParlerTTSForConditionalGeneration
    from transformers import AutoTokenizer

    repo = "parler-tts/parler-tts-mini-v1"
    dtype = torch.float16 if device == "cuda" else torch.float32
    state.update(model=ParlerTTSForConditionalGeneration.from_pretrained(repo, torch_dtype=dtype).to(device).eval(),
                 tok=AutoTokenizer.from_pretrained(repo), device=device)


def gen_parler(req: dict) -> dict:
    import soundfile as sf
    import torch

    m, tok, dev = state["model"], state["tok"], state["device"]
    torch.manual_seed(int(req.get("seed", 0)))
    d = tok(req["description"], return_tensors="pt").to(dev)
    p = tok(req["text"], return_tensors="pt").to(dev)
    with torch.inference_mode():
        audio = m.generate(input_ids=d.input_ids, attention_mask=d.attention_mask, prompt_input_ids=p.input_ids,
                           prompt_attention_mask=p.attention_mask, do_sample=True, temperature=1.0)
    sr = int(m.config.sampling_rate)
    path = f"{req['out']}.0.wav"
    sf.write(path, audio.float().cpu().numpy().squeeze(), sr)
    return {"paths": [path], "sr": sr}


ENGINES = {"audioldm2": (load_audioldm2, gen_audioldm2), "parler": (load_parler, gen_parler)}


def main() -> None:
    for line in sys.stdin:
        try:
            req = json.loads(line)
            cmd = req.get("cmd")
            if cmd == "load":
                state["engine"] = req["engine"]
                ENGINES[req["engine"]][0](req.get("device", "cpu"))
                # the parent verifies this is really the auxiliary venv before trusting the worker
                send(ok=True, prefix=sys.prefix, device=state.get("device"), python=sys.version.split()[0])
            elif cmd == "generate":
                send(ok=True, **ENGINES[state["engine"]][1](req))
            elif cmd == "clap_score" and state.get("engine") == "audioldm2":
                send(ok=True, **clap_score(req))
            elif cmd == "quit":
                send(ok=True)
                return
            else:
                send(ok=False, error=f"unknown command {cmd}")
        except Exception as e:  # noqa: BLE001
            send(ok=False, error=f"{type(e).__name__}: {e}", trace=traceback.format_exc()[-2000:])


if __name__ == "__main__":
    main()
