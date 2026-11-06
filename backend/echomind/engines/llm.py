"""Local LLM access through Ollama's HTTP API (used for translation and voice agents)."""
from __future__ import annotations

import json
import logging
import re
from typing import Any, AsyncIterator

import httpx

from .. import settings_store

log = logging.getLogger(__name__)

PREFERRED = ["gemma3:4b", "qwen3:4b", "llama3.2:3b", "gemma3:12b", "qwen2.5:7b", "llama3.1:8b", "mistral:7b"]


def base_url() -> str:
    return settings_store.get("ollama_url").rstrip("/")


def list_models() -> tuple[bool, list[str]]:
    try:
        r = httpx.get(f"{base_url()}/api/tags", timeout=3)
        r.raise_for_status()
        return True, [m["name"] for m in r.json().get("models", [])]
    except Exception:
        return False, []


def default_model(models: list[str] | None = None) -> str:
    configured = settings_store.get("llm_default_model")
    if models is None:
        _, models = list_models()
    if configured and (not models or configured in models):
        return configured
    for p in PREFERRED:
        if p in models:
            return p
    general = [m for m in models if "coder" not in m and "embed" not in m]
    return (general or models or [""])[0]


def _options(temperature: float) -> dict[str, Any]:
    return {"temperature": temperature, "num_ctx": 4096}


def _strip_think(text: str) -> str:
    return re.sub(r"<think>.*?</think>", "", text, flags=re.S).strip()


def make_room_for_llm() -> None:
    """Unload EchoMind's heavy GPU models before Ollama loads its model.

    Ollama sizes its GPU offload from NVML, which on Windows (WDDM) does not see VRAM held by
    other processes. With Chatterbox resident, Ollama tries to load fully on the GPU and its
    llama-server crashes ("CUDA error: shared object initialization failed", HTTP 500).
    Light engines (Kokoro, small Whisper) stay loaded.
    """
    from .base import resources

    with resources.lock:
        for e in resources.engines.values():
            if e.loaded and e.device == "cuda" and e.info.heavy:
                log.info("unloading %s to make room for the LLM", e.info.id)
                e.unload()


def unload_llm(model: str | None) -> None:
    """Ask Ollama to free its VRAM now (used after batch work such as translation)."""
    if not model:
        return
    try:
        httpx.post(f"{base_url()}/api/generate", json={"model": model, "keep_alive": 0}, timeout=30)
    except Exception as e:  # noqa: BLE001
        log.debug("could not unload %s: %s", model, e)


active_agent_sessions = 0  # while > 0 the LLM is kept resident for low-latency conversation


def release_ollama_vram() -> bool:
    """Unload every model Ollama has resident (unless a voice agent is live). Returns True if anything was unloaded."""
    if active_agent_sessions > 0:
        return False
    try:
        r = httpx.get(f"{base_url()}/api/ps", timeout=3)
        running = [m["name"] for m in r.json().get("models", []) if m.get("size_vram", 0) > 0]
    except Exception:
        return False
    for name in running:
        log.info("asking Ollama to unload %s to free VRAM", name)
        unload_llm(name)
    return bool(running)


def _ollama_error(r: httpx.Response) -> RuntimeError:
    try:
        detail = r.json().get("error", r.text)
    except Exception:
        detail = r.text
    return RuntimeError(f"Ollama could not run the model (HTTP {r.status_code}): {str(detail)[:300]}. "
                        "If this mentions CUDA or memory, close other GPU apps or choose a smaller model in Settings.")


def chat(messages: list[dict[str, str]], model: str | None = None, temperature: float = 0.3, fmt: str | None = None, timeout: float = 600) -> str:
    model = model or default_model()
    if not model:
        raise RuntimeError("No local LLM available. Install Ollama and pull a model, e.g. `ollama pull gemma3:4b`.")
    body: dict[str, Any] = {"model": model, "messages": messages, "stream": False, "options": _options(temperature), "think": False}
    if fmt:
        body["format"] = fmt
    make_room_for_llm()
    try:
        for attempt in range(2):
            r = httpx.post(f"{base_url()}/api/chat", json=body, timeout=timeout)
            if r.status_code == 400 and "think" in r.text:
                body.pop("think")
                continue
            if r.status_code >= 500 and attempt == 0:  # a crashed llama-server is restarted by Ollama; retry once
                log.warning("Ollama returned %s, retrying once: %s", r.status_code, r.text[:200])
                continue
            break
        if r.status_code != 200:
            raise _ollama_error(r)
    except httpx.ConnectError as e:
        raise RuntimeError(f"Ollama is not running at {base_url()}. Start Ollama and try again.") from e
    return _strip_think(r.json()["message"]["content"])


async def chat_stream(messages: list[dict[str, str]], model: str, temperature: float = 0.7) -> AsyncIterator[str]:
    import asyncio

    await asyncio.to_thread(make_room_for_llm)
    body = {"model": model, "messages": messages, "stream": True, "options": _options(temperature), "think": False}
    in_think = False
    async with httpx.AsyncClient(timeout=httpx.Timeout(600, connect=5)) as client:
        try:
            async with client.stream("POST", f"{base_url()}/api/chat", json=body) as r:
                if r.status_code != 200:
                    raise RuntimeError(f"Ollama error {r.status_code}: {(await r.aread()).decode(errors='replace')[:300]}")
                async for line in r.aiter_lines():
                    if not line:
                        continue
                    data = json.loads(line)
                    piece = data.get("message", {}).get("content", "")
                    # hide reasoning from models that emit <think> blocks
                    if "<think>" in piece:
                        in_think = True
                    if in_think:
                        if "</think>" in piece:
                            in_think = False
                            piece = piece.split("</think>", 1)[1]
                        else:
                            continue
                    if piece:
                        yield piece
                    if data.get("done"):
                        break
        except httpx.ConnectError as e:
            raise RuntimeError(f"Ollama is not running at {base_url()}.") from e


LANG_NAMES = {
    "en": "English", "hi": "Hindi", "es": "Spanish", "fr": "French", "de": "German", "it": "Italian", "pt": "Portuguese",
    "ru": "Russian", "ja": "Japanese", "ko": "Korean", "zh": "Chinese (Simplified)", "ar": "Arabic", "tr": "Turkish",
    "nl": "Dutch", "pl": "Polish", "sv": "Swedish", "da": "Danish", "no": "Norwegian", "fi": "Finnish", "el": "Greek",
    "he": "Hebrew", "ms": "Malay", "sw": "Swahili", "ta": "Tamil", "te": "Telugu", "bn": "Bengali", "mr": "Marathi",
    "gu": "Gujarati", "kn": "Kannada", "ml": "Malayalam", "pa": "Punjabi", "ur": "Urdu", "id": "Indonesian",
    "vi": "Vietnamese", "th": "Thai", "uk": "Ukrainian", "cs": "Czech", "ro": "Romanian", "hu": "Hungarian", "fa": "Persian",
}


def translate_lines(lines: list[str], source: str, target: str, model: str | None = None, for_dubbing: bool = True, progress=None) -> list[str]:  # noqa: ANN001
    """Translate a list of subtitle/dialogue lines, preserving count and order.

    Afterwards Ollama is asked to release its VRAM so the next pipeline step (speech
    generation) can use the GPU on a 4 GB card.
    """
    if not lines or source == target:
        return list(lines)
    model = model or default_model()
    try:
        return _translate_lines(lines, source, target, model, for_dubbing, progress)
    finally:
        unload_llm(model)


def _translate_lines(lines: list[str], source: str, target: str, model: str | None, for_dubbing: bool, progress) -> list[str]:  # noqa: ANN001
    src, tgt = LANG_NAMES.get(source, source), LANG_NAMES.get(target, target)
    out: list[str] = []
    batch = 12
    for i in range(0, len(lines), batch):
        chunk = lines[i:i + batch]
        context = lines[max(0, i - 3):i]
        numbered = {str(k + 1): t for k, t in enumerate(chunk)}
        sys = (
            f"You are a professional {'dubbing ' if for_dubbing else ''}translator. Translate each numbered line from {src} to {tgt}. "
            "Keep the meaning, tone and register. "
            + ("Keep each translation about as long as the original so it can be spoken in the same time. " if for_dubbing else "")
            + f"Write {tgt} in its native script. Return ONLY a JSON object mapping the same numbers to translated strings."
        )
        user = (f"Previous context (do not translate): {json.dumps(context, ensure_ascii=False)}\n" if context else "") + json.dumps(numbered, ensure_ascii=False)
        translated: dict[str, str] = {}
        for attempt in range(2):
            try:
                raw = chat([{"role": "system", "content": sys}, {"role": "user", "content": user}], model=model, temperature=0.2, fmt="json")
                translated = {str(k): str(v) for k, v in json.loads(raw).items()}
                if all(str(k + 1) in translated for k in range(len(chunk))):
                    break
            except (json.JSONDecodeError, AttributeError) as e:
                log.warning("translation batch parse failed (attempt %d): %s", attempt + 1, e)
        for k, t in enumerate(chunk):
            v = translated.get(str(k + 1))
            if not v:  # per-line fallback
                v = chat([{"role": "system", "content": f"Translate from {src} to {tgt}. Reply with the translation only."},
                          {"role": "user", "content": t}], model=model, temperature=0.2)
            out.append(v.strip().strip('"'))
        if progress:
            progress(min(1.0, (i + batch) / len(lines)), f"Translating… {min(len(lines), i + batch)}/{len(lines)} lines")
    return out
