"""Engine registry. Import `resources` to acquire models."""
from .audio_engines import DeepFilterEngine, DemucsEngine
from .aux_engines import AudioLDM2Engine, ParlerEngine
from .base import Engine, EngineInfo, ResourceManager, cuda_available, gpu_memory, resources
from .chatterbox_engine import ChatterboxEN, ChatterboxMultilingual, ChatterboxTurbo, ChatterboxVCEngine
from .diarization import SpeakerEngine
from .kokoro_engine import KokoroEngine
from .whisper_engine import SIZES as WHISPER_SIZES
from .whisper_engine import WhisperEngine

_registered = False


def register_all() -> None:
    global _registered
    if _registered:
        return
    for e in (
        KokoroEngine(), ChatterboxEN(), ChatterboxMultilingual(), ChatterboxTurbo(), ChatterboxVCEngine(),
        *(WhisperEngine(s) for s in WHISPER_SIZES), SpeakerEngine(), DemucsEngine("htdemucs"), DemucsEngine("htdemucs_ft"),
        DeepFilterEngine(), AudioLDM2Engine(), ParlerEngine(),
    ):
        resources.register(e)
    _registered = True


__all__ = ["Engine", "EngineInfo", "ResourceManager", "resources", "register_all", "cuda_available", "gpu_memory"]
