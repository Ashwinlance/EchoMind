"""Engines that run in the auxiliary `.venv-aux` environment as a subprocess.

Chatterbox pins transformers 5.x / diffusers 0.29, which cannot import AudioLDM 2, and Parler-TTS
needs transformers 4.x. These engines therefore run in a second venv (see requirements-aux.txt) via
`aux_worker.py`. Unloading kills the worker process, which frees all of its GPU memory.
"""
from __future__ import annotations

import json
import logging
import os
import subprocess
import threading
from pathlib import Path
from typing import Any, Callable

import numpy as np

from .base import Engine, EngineInfo
from .hf import hf_cached, hf_delete, hf_download

log = logging.getLogger(__name__)


class AuxProcessEngine(Engine):
    WORKER_ENGINE = ""
    EXTRA_PACKAGE = ""  # importable package that must exist in .venv-aux
    INSTALL_HINT = "run scripts\\install.ps1"

    @staticmethod
    def aux_venv() -> Path:
        from ..config import BACKEND_DIR

        return BACKEND_DIR / ".venv-aux"

    @classmethod
    def aux_python(cls) -> Path:
        """Path of the venv launcher (may be missing — see venvtools)."""
        from ..venvtools import launcher_path

        return launcher_path(cls.aux_venv())

    def available(self):
        from ..venvtools import find_venv_python, has_package

        venv = self.aux_venv()
        if not (venv / "pyvenv.cfg").exists():
            return False, f"the auxiliary environment (backend\\.venv-aux) does not exist — {self.INSTALL_HINT}"
        if find_venv_python(venv) is None:
            return False, ("the auxiliary environment exists but no usable Python interpreter was found "
                           "(its launcher is missing and the base interpreter in pyvenv.cfg is not available) — run scripts\\install.ps1")
        if not has_package(venv, self.EXTRA_PACKAGE):
            return False, f"'{self.EXTRA_PACKAGE}' is not installed in backend\\.venv-aux — {self.INSTALL_HINT}"
        return True, None

    def _call(self, progress: Callable[[float, str | None], None] | None = None, **req: Any) -> dict:
        proc: subprocess.Popen = self.model
        proc.stdin.write(json.dumps(req) + "\n")
        proc.stdin.flush()
        while True:
            line = proc.stdout.readline()
            if not line:
                raise RuntimeError(f"{self.info.name} worker exited unexpectedly: {self._stderr_tail()}")
            msg = json.loads(line)
            if "progress" in msg:
                if progress:
                    progress(float(msg["progress"]), msg.get("message"))
                continue
            if not msg.get("ok"):
                raise RuntimeError(f"{self.info.name} worker error: {msg.get('error')}")
            return msg

    def _stderr_tail(self) -> str:
        return "".join(getattr(self, "_err", [])[-30:])[-2000:]

    def load(self, device: str) -> None:
        from ..config import MODELS_DIR
        from ..venvtools import find_venv_python

        vp = find_venv_python(self.aux_venv())
        if vp is None:
            raise RuntimeError(self.available()[1] or "auxiliary environment unavailable")
        if not vp.via_launcher:
            log.warning("%s: venv launcher missing; starting the base interpreter %s for %s", self.info.id, vp.executable, vp.venv)
        worker = Path(__file__).with_name("aux_worker.py")
        env = vp.environ()
        env.update({"PYTHONIOENCODING": "utf-8", "HF_HOME": os.environ.get("HF_HOME", str(MODELS_DIR / "huggingface"))})
        # never let the main environment's own launcher variable leak into the worker
        if vp.via_launcher:
            env.pop("__PYVENV_LAUNCHER__", None)
        proc = subprocess.Popen(
            vp.command("-u", str(worker)), stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            text=True, encoding="utf-8", errors="replace", env=env, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        # drain stderr continuously so a chatty library can never block the pipe
        self._err: list[str] = []
        threading.Thread(target=lambda: [self._err.append(l) for l in proc.stderr], daemon=True).start()  # noqa: E741
        self.model = proc
        try:
            rep = self._call(cmd="load", engine=self.WORKER_ENGINE, device=device)
            prefix = rep.get("prefix", "")
            if os.path.normcase(os.path.abspath(prefix)) != os.path.normcase(os.path.abspath(self.aux_venv())):
                raise RuntimeError(f"{self.info.name} worker started in the wrong environment ({prefix!r}); expected {self.aux_venv()}")
            self.worker_device = rep.get("device", device)
        except Exception:
            proc.kill()
            self.model = None
            raise

    def unload(self) -> None:
        proc = self.model
        if proc is not None:
            try:
                proc.stdin.write(json.dumps({"cmd": "quit"}) + "\n")
                proc.stdin.flush()
                proc.wait(timeout=5)
            except Exception:
                pass
            if proc.poll() is None:
                proc.kill()
        super().unload()

    def _generate_files(self, progress=None, **req) -> tuple[list[np.ndarray], int]:  # noqa: ANN001, ANN003
        import soundfile as sf

        from ..config import CACHE_DIR
        from ..db import new_id

        rep = self._call(progress, cmd="generate", out=str(CACHE_DIR / f"aux-{new_id()}"), **req)
        audios = []
        for p in rep["paths"]:
            a, _ = sf.read(p, dtype="float32")
            audios.append(a)
            Path(p).unlink(missing_ok=True)
        return audios, int(rep["sr"])


class AudioLDM2Engine(AuxProcessEngine):
    REPO = "cvssp/audioldm2"
    WORKER_ENGINE = "audioldm2"
    EXTRA_PACKAGE = "diffusers"
    info = EngineInfo(
        id="audioldm2", name="AudioLDM 2", task="Sound effects",
        description="Latent diffusion text-to-audio. Environmental sounds, foley, ambience and cinematic effects at 16 kHz.",
        license="CC-BY-NC-SA-4.0", commercial_use=False, languages=["en"],
        capabilities={"max_seconds": 20, "negative_prompt": True, "seed": True}, vram_mb=1500, size_mb=4200, heavy=True,
        cpu_ok=True, requires=["diffusers (in .venv-aux)", "transformers 4.x"],
    )

    def installed(self) -> bool:
        return hf_cached(self.REPO, "model_index.json") and hf_cached(self.REPO, "unet/diffusion_pytorch_model.safetensors")

    def download(self, progress=None) -> None:
        hf_download(self.REPO, allow_patterns=["*.json", "*.txt", "*.model", "**/*.safetensors", "**/*.json", "**/*.txt", "**/*.model"])

    def uninstall(self) -> None:
        self.unload()
        hf_delete(self.REPO)

    def generate(self, prompt: str, negative: str, seconds: float, steps: int, n: int, seed: int | None, progress=None) -> tuple[list[np.ndarray], int]:  # noqa: ANN001
        return self._generate_files(progress, prompt=prompt, negative=negative, seconds=seconds, steps=steps, n=n, seed=seed)

    def clap_scores(self, path: Path, texts: list[str]) -> list[float]:
        """Audio–text similarity with the CLAP model bundled in AudioLDM 2 (higher = better match)."""
        from .. import audio as A
        from ..config import CACHE_DIR
        from ..db import new_id

        tmp = CACHE_DIR / f"clap-{new_id()}.wav"
        data, _ = A.load_audio(path, sr=48000)
        A.save_wav(tmp, data, 48000)
        try:
            return self._call(cmd="clap_score", path=str(tmp), texts=texts)["scores"]
        finally:
            tmp.unlink(missing_ok=True)


class ParlerEngine(AuxProcessEngine):
    REPO = "parler-tts/parler-tts-mini-v1"
    WORKER_ENGINE = "parler"
    EXTRA_PACKAGE = "parler_tts"
    info = EngineInfo(
        id="parler-mini", name="Parler-TTS Mini v1", task="Voice design",
        description="Generates a new voice from a natural-language description (gender, pitch, pace, accent, recording quality).",
        license="Apache-2.0", commercial_use=True, languages=["en"],
        capabilities={"text_described_voice": True}, vram_mb=2200, size_mb=3500, heavy=True, cpu_ok=True,
        requires=["parler-tts 0.2.3 in .venv-aux (optional: scripts\\install.ps1 -VoiceDesign)"],
    )
    INSTALL_HINT = "install it with scripts\\install.ps1 -VoiceDesign (or scripts\\install-voice-design.ps1)"

    def installed(self) -> bool:
        return hf_cached(self.REPO, "config.json") and hf_cached(self.REPO, "model.safetensors")

    def download(self, progress=None) -> None:
        hf_download(self.REPO)

    def uninstall(self) -> None:
        self.unload()
        hf_delete(self.REPO)

    def generate(self, description: str, text: str, seed: int) -> tuple[np.ndarray, int]:
        audios, sr = self._generate_files(description=description, text=text, seed=seed)
        return audios[0], sr
