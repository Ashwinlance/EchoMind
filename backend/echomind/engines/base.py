"""Model adapter base class and the GPU-aware resource manager.

Every model family is wrapped in an ``Engine`` that declares its capabilities,
license, size and VRAM needs. Engines are loaded lazily on first use. The
``ResourceManager`` guarantees that:

* at most one *heavy* engine is resident on the GPU at a time,
* an engine is only placed on CUDA when NVML reports enough free VRAM
  (this accounts for other processes such as Ollama),
* a CUDA out-of-memory during load falls back to CPU when the engine supports it.
"""
from __future__ import annotations

import gc
import logging
import threading
import time
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Any, Iterator

log = logging.getLogger(__name__)


@dataclass
class EngineInfo:
    id: str
    name: str
    task: str
    description: str
    license: str
    commercial_use: bool
    languages: list[str] = field(default_factory=list)
    capabilities: dict[str, Any] = field(default_factory=dict)
    vram_mb: int = 0
    size_mb: int = 0
    heavy: bool = False
    cpu_ok: bool = True
    requires: list[str] = field(default_factory=list)


class Engine:
    info: EngineInfo

    def __init__(self) -> None:
        self.model: Any = None
        self.device: str | None = None
        self.error: str | None = None
        self.last_used = 0.0
        self.loading = False
        self.downloading = False

    # --- to implement -----------------------------------------------------
    def available(self) -> tuple[bool, str | None]:
        """Whether the Python dependencies are importable."""
        return True, None

    def installed(self) -> bool:
        """Whether the weights are present locally."""
        return True

    def download(self, progress=None) -> None:  # noqa: ANN001
        """Fetch weights without loading them."""

    def load(self, device: str) -> None:
        raise NotImplementedError

    def uninstall(self) -> None:
        """Delete downloaded weights (optional)."""

    # --- common -----------------------------------------------------------
    def unload(self) -> None:
        self.model = None
        self.device = None
        _free_memory()

    @property
    def loaded(self) -> bool:
        return self.model is not None

    def status(self) -> str:
        ok, _ = self.available()
        if not ok:
            return "unavailable"
        if self.loading:
            return "loading"
        if self.downloading:
            return "downloading"
        if self.loaded:
            return "loaded"
        if self.error:
            return "error"
        return "installed" if self.installed() else "not_installed"

    def to_dict(self) -> dict[str, Any]:
        ok, why = self.available()
        i = self.info
        return {
            "id": i.id, "name": i.name, "task": i.task, "description": i.description, "license": i.license,
            "commercial_use": i.commercial_use, "languages": i.languages, "capabilities": i.capabilities,
            "status": self.status(), "device": self.device, "vram_mb": i.vram_mb, "size_mb": i.size_mb,
            "heavy": i.heavy, "error": why if not ok else self.error, "requires": i.requires,
            "can_uninstall": type(self).uninstall is not Engine.uninstall,
        }


def _free_memory() -> None:
    gc.collect()
    try:
        import torch

        if torch.cuda.is_available():
            torch.cuda.empty_cache()
            torch.cuda.ipc_collect()
    except Exception:  # pragma: no cover
        pass


def cuda_available() -> bool:
    try:
        import torch

        return torch.cuda.is_available()
    except Exception:
        return False


def gpu_memory() -> tuple[int, int] | None:
    """(free_bytes, total_bytes) on GPU 0, or None — the conservative minimum of two views.

    On Windows (WDDM) neither API sees everything (both measured on an RTX 3050 Ti):
      * NVML sees memory *resident* in other processes (Ollama, the desktop, another EchoMind)
        but not this process's fresh reservations (a 1.5 GB allocation left NVML "free" unchanged).
      * cudaMemGetInfo sees this process's reservations but not other processes
        (it reported 3.2 GB free while another process held 3.4 GB of a 4 GB card).
    Taking the smaller "free" value is correct in both situations.
    """
    frees: list[int] = []
    total = 0
    try:
        import torch

        if torch.cuda.is_available():
            f, t = torch.cuda.mem_get_info()
            frees.append(int(f))
            total = int(t)
    except Exception:
        pass
    try:
        import pynvml

        pynvml.nvmlInit()
        m = pynvml.nvmlDeviceGetMemoryInfo(pynvml.nvmlDeviceGetHandleByIndex(0))
        frees.append(int(m.free))
        total = total or int(m.total)
    except Exception:
        pass
    return (min(frees), total) if frees else None


class ResourceManager:
    MARGIN_MB = 200  # values below are measured peaks incl. CUDA context; small extra headroom

    def __init__(self) -> None:
        self.engines: dict[str, Engine] = {}
        self.lock = threading.RLock()

    def register(self, engine: Engine) -> None:
        self.engines[engine.info.id] = engine

    def get(self, engine_id: str) -> Engine:
        if engine_id not in self.engines:
            raise KeyError(f"Unknown engine '{engine_id}'")
        return self.engines[engine_id]

    def loaded_ids(self) -> list[str]:
        return [e.info.id for e in self.engines.values() if e.loaded]

    def _preference(self) -> str:
        from .. import settings_store

        return settings_store.get("device_preference")

    def _choose_device(self, e: Engine) -> str:
        pref = self._preference()
        if pref == "cpu" or not cuda_available():
            if not e.info.cpu_ok:
                raise RuntimeError(f"{e.info.name} requires a CUDA GPU.")
            return "cpu"
        if e.info.vram_mb == 0:
            return "cuda"
        mem = gpu_memory()
        need = (e.info.vram_mb + self.MARGIN_MB) * 1024 * 1024
        if mem and mem[0] < need:
            # make room: unload our own GPU engines, least recently used first
            for other in sorted(self.engines.values(), key=lambda x: x.last_used):
                if other is not e and other.loaded and other.device == "cuda":
                    log.info("unloading %s to free VRAM for %s", other.info.id, e.info.id)
                    other.unload()
                    mem = gpu_memory()
                    if mem and mem[0] >= need:
                        break
        if mem and mem[0] < need and e.info.heavy:
            # an idle Ollama model may still be holding VRAM (keep-alive); release it
            from .llm import release_ollama_vram

            if release_ollama_vram():
                import time as _t

                for _ in range(20):  # Ollama frees asynchronously
                    _t.sleep(0.25)
                    mem = gpu_memory()
                    if mem and mem[0] >= need:
                        break
        # On Windows the NVIDIA driver can spill a small overshoot into shared system memory.
        # Measured on an RTX 3050 Ti 4 GB: Chatterbox at 89 % of its VRAM need ran at RTF 1.31 on
        # CUDA vs RTF 6.68 on CPU, so a near-fit is far better on the GPU than on the CPU.
        if mem and mem[0] < need * self.overcommit() and pref == "auto" and e.info.cpu_ok:
            log.warning("not enough free VRAM for %s (%.2f GB free, %.2f GB needed) – using CPU", e.info.id, mem[0] / 2**30, need / 2**30)
            return "cpu"
        if mem and mem[0] < need:
            log.info("%s: %.2f GB free of %.2f GB needed – using CUDA with driver memory overcommit", e.info.id, mem[0] / 2**30, need / 2**30)
        return "cuda"

    @staticmethod
    def overcommit() -> float:
        """Fraction of the VRAM requirement that must be free to choose CUDA (env ECHOMIND_VRAM_OVERCOMMIT)."""
        import os

        default = "0.85" if os.name == "nt" else "1.0"
        try:
            return min(1.0, max(0.5, float(os.environ.get("ECHOMIND_VRAM_OVERCOMMIT", default))))
        except ValueError:
            return float(default)

    def acquire(self, engine_id: str, progress=None, force_device: str | None = None) -> Engine:  # noqa: ANN001
        """Return a loaded engine, loading (and evicting others) as needed.

        `force_device="cpu"` reloads the engine on the CPU (used to retry after a CUDA
        out-of-memory error during generation).
        """
        e = self.get(engine_id)
        ok, why = e.available()
        if not ok:
            raise RuntimeError(f"{e.info.name} is not available: {why}")
        with self.lock:
            e.last_used = time.monotonic()
            if e.loaded and force_device and e.device != force_device:
                log.info("reloading %s on %s", e.info.id, force_device)
                e.unload()
            if e.loaded:
                return e
            if e.info.heavy:
                for other in self.engines.values():
                    if other is not e and other.loaded and other.info.heavy and other.device == "cuda":
                        log.info("unloading heavy engine %s before loading %s", other.info.id, e.info.id)
                        other.unload()
            if not e.installed():
                if progress:
                    progress(0.0, f"Downloading {e.info.name} (first use, ~{e.info.size_mb} MB)…")
                e.downloading = True
                try:
                    e.download(progress)
                finally:
                    e.downloading = False
            device = force_device or self._choose_device(e)
            if progress:
                progress(0.0, f"Loading {e.info.name} on {device.upper()}…")
            e.loading = True
            e.error = None
            try:
                t0 = time.perf_counter()
                try:
                    e.load(device)
                    e.device = device
                except Exception as ex:  # CUDA OOM → retry on CPU
                    if device == "cuda" and e.info.cpu_ok and _is_oom(ex) and self._preference() == "auto":
                        log.warning("OOM loading %s on CUDA, retrying on CPU", e.info.id)
                        e.model = None
                        _free_memory()
                        e.load("cpu")
                        e.device = "cpu"
                    else:
                        raise
                log.info("loaded %s on %s in %.1fs", e.info.id, e.device, time.perf_counter() - t0)
            except Exception as ex:
                e.model = None
                e.device = None
                e.error = str(ex)[:500]
                _free_memory()
                raise
            finally:
                e.loading = False
            return e

    @contextmanager
    def use(self, engine_id: str, progress=None, force_device: str | None = None) -> Iterator[Engine]:  # noqa: ANN001
        """Acquire an engine and hold the inference lock while it is used.

        All model inference is serialized through this lock so another thread can
        never evict a model that is mid-inference. The lock is re-entrant, so a
        pipeline may hold several engines at once.
        """
        with self.lock:
            e = self.acquire(engine_id, progress, force_device)
            e.last_used = time.monotonic()
            yield e

    def run_with_cpu_fallback(self, engine_id: str, fn, progress=None):  # noqa: ANN001, ANN201
        """Run `fn(engine)`; if CUDA runs out of memory during inference, reload on CPU and retry once."""
        try:
            with self.use(engine_id, progress) as e:
                return fn(e)
        except Exception as ex:
            e = self.get(engine_id)
            if not (_is_oom(ex) and e.info.cpu_ok and self._preference() != "cuda"):
                raise
            log.warning("CUDA out of memory during %s inference – retrying on CPU", engine_id)
            if progress:
                progress(0.0, "GPU memory full – retrying on CPU (slower)…")
            with self.lock:
                e.unload()
                _free_memory()
            with self.use(engine_id, progress, force_device="cpu") as e2:
                return fn(e2)

    def unload(self, engine_id: str) -> None:
        with self.lock:
            self.get(engine_id).unload()

    def unload_all(self) -> None:
        with self.lock:
            for e in self.engines.values():
                if e.loaded:
                    e.unload()


def _is_oom(ex: Exception) -> bool:
    s = str(ex).lower()
    return "out of memory" in s or "cudaerrormemoryallocation" in s or "cublas_status_alloc_failed" in s


resources = ResourceManager()
