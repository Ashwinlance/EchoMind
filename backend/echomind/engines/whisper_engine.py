"""faster-whisper (MIT): transcription, language ID, word timestamps, translation to English."""
from __future__ import annotations

import importlib.util
import logging
from typing import Any, Callable

import numpy as np

from .base import Engine, EngineInfo
from .hf import hf_cached, hf_delete, hf_download

log = logging.getLogger(__name__)

SIZES = {
    "tiny": ("Systran/faster-whisper-tiny", 75),
    "base": ("Systran/faster-whisper-base", 145),
    "small": ("Systran/faster-whisper-small", 485),
    "medium": ("Systran/faster-whisper-medium", 1530),
    "large-v3-turbo": ("mobiuslabsgmbh/faster-whisper-large-v3-turbo", 1620),
}


class WhisperEngine(Engine):
    """One engine object per model size so each appears separately in the Model Manager."""

    def __init__(self, size: str) -> None:
        super().__init__()
        self.size = size
        repo, mb = SIZES[size]
        self.repo = repo
        self.info = EngineInfo(
            id=f"whisper-{size}", name=f"Whisper {size}", task="Speech recognition",
            description="faster-whisper (CTranslate2) with int8 quantization. 99 languages, VAD, word timestamps.",
            license="MIT", commercial_use=True, languages=["99 languages"],
            capabilities={"timestamps": True, "word_timestamps": True, "translate_to_english": True, "language_id": True},
            vram_mb={"tiny": 150, "base": 200, "small": 320, "medium": 900, "large-v3-turbo": 1100}[size],
            size_mb=mb, heavy=size in {"medium", "large-v3-turbo"}, cpu_ok=True, requires=["faster-whisper"],
        )

    def available(self):
        if importlib.util.find_spec("faster_whisper") is None:
            return False, "Python package 'faster-whisper' is not installed"
        return True, None

    def installed(self) -> bool:
        return hf_cached(self.repo, "model.bin")

    def download(self, progress=None) -> None:
        hf_download(self.repo)

    def uninstall(self) -> None:
        self.unload()
        hf_delete(self.repo)

    def load(self, device: str) -> None:
        try:
            import torch  # noqa: F401 - makes torch's bundled cuDNN/cuBLAS DLLs discoverable on Windows
        except Exception:
            pass
        from faster_whisper import WhisperModel

        compute = "int8_float16" if device == "cuda" else "int8"
        self.model = WhisperModel(self.repo, device=device, compute_type=compute, download_root=None)

    def transcribe(
        self, audio: np.ndarray | str, *, language: str | None = None, task: str = "transcribe", word_timestamps: bool = True,
        vad: bool = True, progress: Callable[[float, str | None], None] | None = None, initial_prompt: str | None = None,
    ) -> dict[str, Any]:
        segments_iter, info = self.model.transcribe(
            audio, language=language or None, task=task, word_timestamps=word_timestamps, vad_filter=vad,
            vad_parameters={"min_silence_duration_ms": 400}, beam_size=5, condition_on_previous_text=False,
            initial_prompt=initial_prompt,
        )
        total = float(info.duration or 0) or 1.0
        segs: list[dict[str, Any]] = []
        for s in segments_iter:
            seg = {"start": round(s.start, 3), "end": round(s.end, 3), "text": s.text.strip()}
            if word_timestamps and s.words:
                seg["words"] = [{"start": round(w.start, 3), "end": round(w.end, 3), "word": w.word, "probability": round(w.probability, 3)} for w in s.words]
            if seg["text"]:
                segs.append(seg)
            if progress:
                progress(min(0.99, s.end / total), f"Transcribing… {s.end:.0f}s / {total:.0f}s")
        return {
            "language": info.language, "language_probability": float(info.language_probability), "duration": float(info.duration),
            "segments": segs, "text": " ".join(s["text"] for s in segs).strip(),
        }
