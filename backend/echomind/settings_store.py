"""Persistent user settings stored in the database."""
from __future__ import annotations

from typing import Any

from .db import Setting, session_scope

DEFAULTS: dict[str, Any] = {
    "device_preference": "auto",  # auto | cuda | cpu
    "whisper_default_model": "small",
    "llm_default_model": "",
    "ollama_url": "http://127.0.0.1:11434",
    "require_api_key": False,
    "keep_models_loaded": True,
    "hf_token": "",
    "max_upload_mb": 1024,
    "default_output_format": "wav",
}

_cache: dict[str, Any] | None = None


def get_all() -> dict[str, Any]:
    global _cache
    if _cache is None:
        with session_scope() as s:
            row = s.get(Setting, "app")
            stored = dict(row.value) if row else {}
        _cache = {**DEFAULTS, **{k: v for k, v in stored.items() if k in DEFAULTS}}
    return dict(_cache)


def get(key: str) -> Any:
    return get_all()[key]


def update(patch: dict[str, Any]) -> dict[str, Any]:
    global _cache
    current = get_all()
    for k, v in patch.items():
        if k in DEFAULTS and v is not None:
            current[k] = v
    with session_scope() as s:
        row = s.get(Setting, "app")
        if row:
            row.value = current
        else:
            s.add(Setting(key="app", value=current))
    _cache = current
    return dict(current)


def reset_cache() -> None:
    global _cache
    _cache = None
