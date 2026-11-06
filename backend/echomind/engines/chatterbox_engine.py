"""Chatterbox (MIT, Resemble AI): zero-shot voice cloning TTS, multilingual TTS, Turbo, and voice conversion.

Outputs carry Resemble's imperceptible Perth watermark (applied inside the library).
"""
from __future__ import annotations

import hashlib
import importlib.util
import logging
import re
import threading
from pathlib import Path
from typing import Any

import numpy as np

from ..config import VOICES_DIR
from .base import Engine, EngineInfo
from .hf import hf_cached, hf_delete, hf_download

log = logging.getLogger(__name__)

SR = 24000
MTL_LANGUAGES = ["ar", "da", "de", "el", "en", "es", "fi", "fr", "he", "hi", "it", "ja", "ko", "ms", "nl", "no", "pl", "pt", "ru", "sv", "sw", "tr", "zh"]


def voice_dir(voice_id: str) -> Path:
    """Per-voice cache folder. Voice ids may contain ':' (e.g. kokoro:af_heart), invalid on Windows."""
    return VOICES_DIR / re.sub(r"[^A-Za-z0-9_.-]", "_", voice_id)


def _file_hash(paths: list[Path]) -> str:
    h = hashlib.sha1()
    for p in paths:
        st = p.stat()
        h.update(f"{p}:{st.st_size}:{st.st_mtime_ns}".encode())
    return h.hexdigest()[:16]


class _ChatterboxTTSBase(Engine):
    REPO = "ResembleAI/chatterbox"
    FILES: list[str] = []
    cls_path = ""

    def __init__(self) -> None:
        super().__init__()
        self._cond_key: str | None = None
        self._lock = threading.Lock()

    def available(self):
        if importlib.util.find_spec("chatterbox") is None:
            return False, "Python package 'chatterbox-tts' is not installed"
        return True, None

    def installed(self) -> bool:
        return all(hf_cached(self.REPO, f) for f in self.FILES)

    def download(self, progress=None) -> None:
        hf_download(self.REPO, self.FILES)

    # No uninstall: Chatterbox, Multilingual and VC share the ResembleAI/chatterbox download.

    def unload(self) -> None:
        self._cond_key = None
        super().unload()

    def load(self, device: str) -> None:
        mod, name = self.cls_path.rsplit(".", 1)
        cls = getattr(importlib.import_module(mod), name)
        self.model = cls.from_pretrained(device=device)
        self._cond_key = None

    # --- conditioning ----------------------------------------------------
    def prepare(self, reference: Path, extra_samples: list[Path] | None = None, exaggeration: float = 0.5, voice_id: str | None = None) -> None:
        """Prepare speaker conditionals from a reference clip, cached on disk per voice.

        For professional voices, `extra_samples` contribute to an averaged speaker
        embedding, which makes the timbre more stable than any single clip.
        """
        import torch

        paths = [reference, *(extra_samples or [])]
        key = f"{self.info.id}-{_file_hash(paths)}"
        if self._cond_key == key and self.model.conds is not None:
            return
        cache = (voice_dir(voice_id) / f"conds-{key}.pt") if voice_id else None
        cond_mod = importlib.import_module(self.cls_path.rsplit(".", 1)[0])
        if cache and cache.exists():
            try:
                self.model.conds = cond_mod.Conditionals.load(cache, map_location="cpu").to(self.device)
                self._cond_key = key
                return
            except Exception as e:  # stale cache from another library version
                log.warning("ignoring conditional cache %s: %s", cache, e)
        self.model.prepare_conditionals(str(reference), exaggeration=exaggeration)
        if extra_samples:
            import librosa

            wavs = [librosa.load(str(p), sr=16000)[0] for p in paths]
            wavs = [w for w in wavs if len(w) > 16000]
            if len(wavs) > 1:
                emb = torch.from_numpy(self.model.ve.embeds_from_wavs(wavs, sample_rate=16000, as_spk=False))
                emb = emb.mean(axis=0, keepdim=True)
                emb = emb / emb.norm(dim=-1, keepdim=True) * self.model.conds.t3.speaker_emb.norm(dim=-1, keepdim=True).cpu()
                self.model.conds.t3.speaker_emb = emb.to(self.device, dtype=self.model.conds.t3.speaker_emb.dtype)
        if cache:
            cache.parent.mkdir(parents=True, exist_ok=True)
            self.model.conds.save(cache)
        self._cond_key = key

    def generate(self, text: str, *, language: str = "en", exaggeration: float = 0.5, cfg_weight: float = 0.5, temperature: float = 0.8, seed: int | None = None) -> np.ndarray:
        import torch

        if seed is not None:
            torch.manual_seed(seed)
            if torch.cuda.is_available():
                torch.cuda.manual_seed_all(seed)
        kw: dict[str, Any] = dict(exaggeration=float(exaggeration), cfg_weight=float(cfg_weight), temperature=float(temperature))
        with torch.inference_mode():
            wav = self._generate(text, language, kw)
        return wav.squeeze(0).detach().cpu().numpy().astype(np.float32)

    def _generate(self, text: str, language: str, kw: dict[str, Any]):  # noqa: ANN202
        return self.model.generate(text, **kw)


class ChatterboxEN(_ChatterboxTTSBase):
    FILES = ["ve.safetensors", "t3_cfg.safetensors", "s3gen.safetensors", "tokenizer.json", "conds.pt"]
    cls_path = "chatterbox.tts.ChatterboxTTS"
    info = EngineInfo(
        id="chatterbox", name="Chatterbox", task="Text to speech",
        description="Zero-shot voice cloning from a short reference with emotion-exaggeration and stability (CFG) control. English.",
        license="MIT", commercial_use=True, languages=["en"],
        capabilities={"cloning": True, "emotion": True, "stability": True, "temperature": True, "seed": True, "streaming": True, "watermark": "Perth"},
        vram_mb=3400, size_mb=3200, heavy=True, cpu_ok=True, requires=["chatterbox-tts"],
    )


class ChatterboxMultilingual(_ChatterboxTTSBase):
    FILES = ["ve.pt", "t3_mtl23ls_v2.safetensors", "s3gen.pt", "grapheme_mtl_merged_expanded_v1.json", "conds.pt", "Cangjie5_TC.json"]
    cls_path = "chatterbox.mtl_tts.ChatterboxMultilingualTTS"
    info = EngineInfo(
        id="chatterbox-multilingual", name="Chatterbox Multilingual", task="Text to speech",
        description="Zero-shot cloning in 23 languages including Hindi, Arabic, Japanese, Chinese and most European languages.",
        license="MIT", commercial_use=True, languages=MTL_LANGUAGES,
        capabilities={"cloning": True, "emotion": True, "stability": True, "temperature": True, "seed": True, "streaming": True, "watermark": "Perth"},
        vram_mb=3500, size_mb=3300, heavy=True, cpu_ok=True, requires=["chatterbox-tts"],
    )

    def installed(self) -> bool:
        # file list differs between releases; consider it installed once the main checkpoint is cached
        return hf_cached(self.REPO, "t3_mtl23ls_v2.safetensors") and hf_cached(self.REPO, "s3gen.pt")

    def download(self, progress=None) -> None:
        hf_download(self.REPO, allow_patterns=["ve.pt", "t3_mtl23ls_v2.safetensors", "s3gen.pt", "grapheme_mtl_merged_expanded_v1.json", "conds.pt", "Cangjie5_TC.json"])

    def _generate(self, text: str, language: str, kw: dict[str, Any]):  # noqa: ANN202
        return self.model.generate(text, language_id=language, **kw)


class ChatterboxTurbo(_ChatterboxTTSBase):
    REPO = "ResembleAI/chatterbox-turbo"
    cls_path = "chatterbox.tts_turbo.ChatterboxTurboTTS"
    info = EngineInfo(
        id="chatterbox-turbo", name="Chatterbox Turbo", task="Text to speech",
        description="Faster 350M English model for low-latency cloning (agents, streaming). Supports tags like [laugh] and [cough]; no emotion/CFG controls.",
        license="MIT", commercial_use=True, languages=["en"],
        capabilities={"cloning": True, "emotion": False, "stability": False, "temperature": True, "seed": True, "streaming": True, "paralinguistic_tags": True, "watermark": "Perth"},
        vram_mb=3000, size_mb=3800, heavy=True, cpu_ok=True, requires=["chatterbox-tts"],
    )

    def installed(self) -> bool:
        return hf_cached(self.REPO, "tokenizer.json") or hf_cached(self.REPO, "vocab.json")

    def download(self, progress=None) -> None:
        hf_download(self.REPO, allow_patterns=["*.safetensors", "*.json", "*.txt", "*.pt", "*.model"])

    def uninstall(self) -> None:
        self.unload()
        hf_delete(self.REPO)

    def _generate(self, text: str, language: str, kw: dict[str, Any]):  # noqa: ANN202
        return self.model.generate(text, temperature=kw["temperature"])


class ChatterboxVCEngine(Engine):
    REPO = "ResembleAI/chatterbox"
    info = EngineInfo(
        id="chatterbox-vc", name="Chatterbox VC", task="Voice conversion",
        description="Zero-shot speech-to-speech: keeps words, timing and intonation, swaps the speaker's timbre to a target reference.",
        license="MIT", commercial_use=True, languages=["language independent"],
        capabilities={"zero_shot": True, "realtime_chunked": True, "watermark": "Perth"},
        vram_mb=1400, size_mb=1100, heavy=True, cpu_ok=True, requires=["chatterbox-tts"],
    )

    def __init__(self) -> None:
        super().__init__()
        self._ref_key: str | None = None

    def available(self):
        if importlib.util.find_spec("chatterbox") is None:
            return False, "Python package 'chatterbox-tts' is not installed"
        return True, None

    def installed(self) -> bool:
        return hf_cached(self.REPO, "s3gen.safetensors") or hf_cached(self.REPO, "s3gen.pt")

    def download(self, progress=None) -> None:
        hf_download(self.REPO, ["s3gen.safetensors", "conds.pt"])

    def load(self, device: str) -> None:
        from chatterbox.vc import ChatterboxVC

        self.model = ChatterboxVC.from_pretrained(device)
        self._ref_key = None

    def unload(self) -> None:
        self._ref_key = None
        super().unload()

    def set_target(self, reference: Path) -> None:
        key = _file_hash([reference])
        if self._ref_key != key:
            self.model.set_target_voice(str(reference))
            self._ref_key = key

    def convert_array(self, audio_16k: np.ndarray) -> np.ndarray:
        """Convert a 16 kHz mono float array; returns 24 kHz float32."""
        import torch
        from chatterbox.models.s3tokenizer import S3_SR  # noqa: F401 - 16000

        m = self.model
        with torch.inference_mode():
            x = torch.from_numpy(audio_16k.astype(np.float32)).to(self.device)[None]
            tokens, _ = m.s3gen.tokenizer(x)
            wav, _ = m.s3gen.inference(speech_tokens=tokens, ref_dict=m.ref_dict)
            wav = wav.squeeze(0).detach().cpu().numpy()
        return m.watermarker.apply_watermark(wav, sample_rate=m.sr).astype(np.float32)
