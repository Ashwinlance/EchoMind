"""Kokoro-82M (Apache-2.0): fast, high quality preset voices. Runs well on CPU."""
from __future__ import annotations

import importlib.util
import logging
from typing import Iterator

import numpy as np

from .base import Engine, EngineInfo
from .hf import hf_cached, hf_download, hf_delete

log = logging.getLogger(__name__)

REPO = "hexgrad/Kokoro-82M"
SR = 24000

# language code -> Kokoro pipeline lang_code
LANG_CODES = {"en-us": "a", "en-gb": "b", "es": "e", "fr": "f", "hi": "h", "it": "i", "ja": "j", "pt": "p", "zh": "z"}
LANGUAGES = ["en", "es", "fr", "hi", "it", "ja", "pt", "zh"]

# (voice_id, display name, gender, accent, language, description)
PRESETS = [
    ("af_heart", "Heart", "female", "American", "en", "Warm, friendly and expressive. The most natural Kokoro voice."),
    ("af_bella", "Bella", "female", "American", "en", "Bright, upbeat and engaging."),
    ("af_nicole", "Nicole", "female", "American", "en", "Soft, intimate, close-mic delivery."),
    ("af_sarah", "Sarah", "female", "American", "en", "Clear and professional."),
    ("af_sky", "Sky", "female", "American", "en", "Light and youthful."),
    ("am_michael", "Michael", "male", "American", "en", "Deep, steady narrator."),
    ("am_adam", "Adam", "male", "American", "en", "Casual and conversational."),
    ("am_fenrir", "Fenrir", "male", "American", "en", "Strong and confident."),
    ("am_puck", "Puck", "male", "American", "en", "Playful and lively."),
    ("bf_emma", "Emma", "female", "British", "en", "Polished British narrator."),
    ("bf_isabella", "Isabella", "female", "British", "en", "Warm British storyteller."),
    ("bm_george", "George", "male", "British", "en", "Mature, authoritative British voice."),
    ("bm_lewis", "Lewis", "male", "British", "en", "Relaxed British delivery."),
    ("ef_dora", "Dora", "female", "Spanish", "es", "Natural Spanish voice."),
    ("em_alex", "Alex", "male", "Spanish", "es", "Friendly Spanish voice."),
    ("ff_siwis", "Siwis", "female", "French", "fr", "Clear French voice."),
    ("hf_alpha", "Ananya", "female", "Hindi", "hi", "Natural Hindi voice."),
    ("hf_beta", "Diya", "female", "Hindi", "hi", "Soft Hindi voice."),
    ("hm_omega", "Arjun", "male", "Hindi", "hi", "Steady Hindi voice."),
    ("hm_psi", "Rohan", "male", "Hindi", "hi", "Warm Hindi voice."),
    ("if_sara", "Sara", "female", "Italian", "it", "Italian voice."),
    ("im_nicola", "Nicola", "male", "Italian", "it", "Italian voice."),
    ("pf_dora", "Dora (PT)", "female", "Brazilian", "pt", "Brazilian Portuguese voice."),
    ("pm_alex", "Alex (PT)", "male", "Brazilian", "pt", "Brazilian Portuguese voice."),
    ("jf_alpha", "Aiko", "female", "Japanese", "ja", "Japanese voice (needs misaki[ja])."),
    ("zf_xiaobei", "Xiaobei", "female", "Mandarin", "zh", "Mandarin voice (needs misaki[zh])."),
]


def lang_code_for(language: str, voice_id: str) -> str:
    if language == "en":
        return "b" if voice_id.startswith("b") else "a"
    return LANG_CODES.get(language, voice_id[0])


class KokoroEngine(Engine):
    info = EngineInfo(
        id="kokoro", name="Kokoro 82M", task="Text to speech",
        description="Lightweight preset-voice TTS. Real-time on CPU; supports speed control and 8 languages.",
        license="Apache-2.0", commercial_use=True, languages=LANGUAGES,
        capabilities={"preset_voices": True, "cloning": False, "speed": True, "emotion": False, "streaming": True},
        vram_mb=350, size_mb=330, heavy=False, cpu_ok=True, requires=["kokoro", "misaki[en]"],
    )

    def __init__(self) -> None:
        super().__init__()
        self.pipelines: dict[str, object] = {}

    def available(self):
        if importlib.util.find_spec("kokoro") is None:
            return False, "Python package 'kokoro' is not installed"
        return True, None

    def installed(self) -> bool:
        return hf_cached(REPO, "kokoro-v1_0.pth")

    def download(self, progress=None) -> None:
        hf_download(REPO, ["kokoro-v1_0.pth", "config.json"])

    def uninstall(self) -> None:
        self.unload()
        hf_delete(REPO)

    def load(self, device: str) -> None:
        from kokoro import KModel

        self.model = KModel(repo_id=REPO).to(device).eval()
        self.pipelines = {}

    def unload(self) -> None:
        self.pipelines = {}
        super().unload()

    def _pipeline(self, lang: str):
        from kokoro import KPipeline

        if lang not in self.pipelines:
            self.pipelines[lang] = KPipeline(lang_code=lang, repo_id=REPO, model=self.model)
        return self.pipelines[lang]

    def synthesize(self, text: str, voice_id: str, language: str = "en", speed: float = 1.0) -> np.ndarray:
        parts = list(self.stream(text, voice_id, language, speed))
        return np.concatenate(parts) if parts else np.zeros(0, dtype=np.float32)

    def stream(self, text: str, voice_id: str, language: str = "en", speed: float = 1.0) -> Iterator[np.ndarray]:
        import torch

        pipe = self._pipeline(lang_code_for(language, voice_id))
        with torch.inference_mode():
            for result in pipe(text, voice=voice_id, speed=float(speed), split_pattern=r"\n+"):
                audio = result.audio if hasattr(result, "audio") else result[2]
                if audio is not None:
                    yield audio.detach().cpu().numpy().astype(np.float32)
