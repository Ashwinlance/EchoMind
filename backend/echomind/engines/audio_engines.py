"""Demucs source separation and DeepFilterNet / spectral-gating denoising."""
from __future__ import annotations

import importlib.util
import logging
from pathlib import Path

import numpy as np

from ..config import MODELS_DIR
from .base import Engine, EngineInfo
from .hf import hf_cached, hf_delete, hf_download

log = logging.getLogger(__name__)


# --- Demucs --------------------------------------------------------------------

class DemucsEngine(Engine):
    def __init__(self, variant: str = "htdemucs") -> None:
        super().__init__()
        self.variant = variant
        ft = variant == "htdemucs_ft"
        self.info = EngineInfo(
            id=f"demucs-{variant}", name="HT-Demucs fine-tuned" if ft else "HT-Demucs",
            task="Voice isolation", description="Hybrid Transformer Demucs v4. Separates vocals from music, drums, bass and noise."
            + (" Bag of 4 fine-tuned models: best quality, ~4× slower." if ft else ""),
            license="MIT", commercial_use=True, languages=["language independent"],
            capabilities={"stems": ["vocals", "drums", "bass", "other"]}, vram_mb=1000, size_mb=320 if ft else 80,
            heavy=True, cpu_ok=True, requires=["demucs"],
        )

    def available(self):
        if importlib.util.find_spec("demucs") is None:
            return False, "Python package 'demucs' is not installed"
        return True, None

    def _hf_repo(self) -> str:
        """Demucs ≥ 4.1 downloads bags of models from the Hugging Face hub (adefossez/HTDemucs…)."""
        from demucs.hf import DEFAULT_NAMESPACE, hf_repo_name

        return f"{DEFAULT_NAMESPACE}/{hf_repo_name(self.variant)}"

    def _ckpt_dir(self) -> Path:  # legacy (Demucs 4.0) Torch Hub location
        return Path(MODELS_DIR / "torch" / "hub" / "checkpoints")

    def installed(self) -> bool:
        try:
            if hf_cached(self._hf_repo(), f"{self.variant}.yaml"):
                return True
        except Exception:
            pass
        try:  # legacy Torch Hub checkpoints
            import yaml
            from demucs import pretrained

            spec = yaml.safe_load((Path(pretrained.__file__).parent / "remote" / f"{self.variant}.yaml").read_text())
            d = self._ckpt_dir()
            files = {p.name for p in d.iterdir()} if d.exists() else set()
            return bool(files) and all(any(f.startswith(sig) for f in files) for sig in spec.get("models", []))
        except Exception:
            return False

    def download(self, progress=None) -> None:
        from demucs.pretrained import get_model

        get_model(self.variant)  # Hugging Face hub (Demucs ≥ 4.1) or Torch Hub fallback

    def uninstall(self) -> None:
        self.unload()
        hf_delete(self._hf_repo())

    def load(self, device: str) -> None:
        from demucs.pretrained import get_model

        m = get_model(self.variant)
        m.to(device).eval()
        self.model = m

    def separate(self, audio: np.ndarray, sr: int, progress=None) -> dict[str, np.ndarray]:  # noqa: ANN001
        """audio: (n,) or (n, ch) float32 at `sr`. Returns stems at model.samplerate (stereo, (n, 2))."""
        import torch
        from demucs.apply import apply_model

        from ..audio import resample

        msr = self.model.samplerate
        x = audio if audio.ndim == 2 else np.stack([audio, audio], axis=1)
        if x.shape[1] == 1:
            x = np.repeat(x, 2, axis=1)
        x = resample(x[:, :2], sr, msr)
        wav = torch.from_numpy(x.T.copy()).float()
        ref = wav.mean(0)
        mean, std = ref.mean(), ref.std() + 1e-8
        wav = (wav - mean) / std
        with torch.inference_mode():
            out = apply_model(self.model, wav[None], device=self.device, split=True, overlap=0.25, progress=False,
                              segment=None, shifts=0)[0]
        out = out * std + mean
        stems = {name: out[i].cpu().numpy().T.astype(np.float32) for i, name in enumerate(self.model.sources)}
        return stems


# --- Denoising --------------------------------------------------------------------

class DeepFilterEngine(Engine):
    info = EngineInfo(
        id="deepfilternet", name="DeepFilterNet 3", task="Audio enhancement",
        description="Real-time-capable neural speech enhancement at 48 kHz. Falls back to spectral gating if unavailable.",
        license="MIT / Apache-2.0", commercial_use=True, languages=["language independent"],
        capabilities={"denoise": True, "attenuation_limit": True}, vram_mb=100, size_mb=10, heavy=False, cpu_ok=True,
        requires=["deepfilternet"],
    )

    def available(self):
        if importlib.util.find_spec("df") is None:
            return False, "Python package 'deepfilternet' is not installed (spectral gating will be used instead)"
        return True, None

    def installed(self) -> bool:
        try:
            from df.utils import get_cache_dir

            return (Path(get_cache_dir()) / "DeepFilterNet3").exists()
        except Exception:
            return False

    def download(self, progress=None) -> None:
        from df.enhance import maybe_download_model

        maybe_download_model("DeepFilterNet3")

    def uninstall(self) -> None:
        import shutil

        from df.utils import get_cache_dir

        self.unload()
        shutil.rmtree(Path(get_cache_dir()) / "DeepFilterNet3", ignore_errors=True)

    def load(self, device: str) -> None:
        from df.enhance import init_df

        model, state, _ = init_df(model_base_dir="DeepFilterNet3", log_level="ERROR", log_file=None, config_allow_defaults=True, epoch="best")
        self.model = (model.to(device).eval(), state)

    def enhance(self, audio: np.ndarray, sr: int, strength: float) -> tuple[np.ndarray, int]:
        import torch
        from df.enhance import enhance

        from ..audio import resample, to_mono

        model, state = self.model
        tsr = state.sr()
        x = resample(to_mono(audio), sr, tsr)
        atten = 6 + strength * 94  # dB; 100 == unlimited
        with torch.inference_mode():
            y = enhance(model, state, torch.from_numpy(x)[None], atten_lim_db=None if strength >= 0.99 else atten)
        return y.squeeze(0).cpu().numpy().astype(np.float32), tsr


def spectral_gate(audio: np.ndarray, sr: int, strength: float) -> np.ndarray:
    import noisereduce as nr

    from ..audio import to_mono

    return nr.reduce_noise(y=to_mono(audio), sr=sr, prop_decrease=float(strength), stationary=False, n_jobs=1).astype(np.float32)


