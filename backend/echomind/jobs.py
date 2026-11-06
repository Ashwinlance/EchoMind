"""Background job queue.

Two executors:
  * ``gpu`` – a single worker thread, so model inference never runs concurrently
    and the ResourceManager can safely swap models in and out of VRAM.
  * ``cpu`` – a small pool for FFmpeg-only work (editing, conversion, muxing).
Job state is persisted to the database so it survives page reloads, and progress
updates are throttled to avoid hammering SQLite.
"""
from __future__ import annotations

import logging
import threading
import time
import traceback
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Callable

from fastapi import HTTPException

from .db import Job, iso, now, session_scope

log = logging.getLogger(__name__)


class JobCancelled(Exception):
    pass


class JobContext:
    def __init__(self, job_id: str, params: dict[str, Any]):
        self.job_id = job_id
        self.params = params
        self.project_id: str | None = params.get("project_id")
        self._last_write = 0.0
        self._progress = 0.0
        self._message = ""

    @property
    def cancelled(self) -> bool:
        return self.job_id in manager.cancel_requested

    def check(self) -> None:
        if self.cancelled:
            raise JobCancelled()

    def progress(self, p: float, message: str | None = None, force: bool = False) -> None:
        self._progress = float(max(0.0, min(1.0, p)))
        if message is not None:
            self._message = message
        t = time.monotonic()
        if force or message is not None or t - self._last_write > 0.5:
            self._last_write = t
            with session_scope() as s:
                j = s.get(Job, self.job_id)
                if j:
                    j.progress = self._progress
                    j.message = self._message
        self.check()

    def sub(self, start: float, end: float) -> Callable[[float, str | None], None]:
        """Return a progress callback mapping 0..1 into [start, end] of this job."""
        return lambda p, m=None: self.progress(start + (end - start) * max(0.0, min(1.0, p)), m)


JobFn = Callable[[JobContext], dict[str, Any]]


class JobManager:
    def __init__(self) -> None:
        self.gpu = ThreadPoolExecutor(max_workers=1, thread_name_prefix="em-gpu")
        self.cpu = ThreadPoolExecutor(max_workers=2, thread_name_prefix="em-cpu")
        self.cancel_requested: set[str] = set()
        self._lock = threading.Lock()
        self._counts = {"queued": 0, "running": 0}

    def recover(self) -> None:
        """Jobs that were queued/running when the server stopped can never finish."""
        with session_scope() as s:
            for j in s.query(Job).filter(Job.status.in_(["queued", "running"])):
                j.status = "failed"
                j.error = "Interrupted: the server was restarted before this job finished."
                j.finished_at = now()

    def submit(self, type_: str, params: dict[str, Any], fn: JobFn, *, pool: str = "gpu") -> dict[str, Any]:
        with session_scope() as s:
            j = Job(type=type_, params=_jsonable(params), project_id=params.get("project_id"), message="Queued")
            s.add(j)
            s.flush()
            job_id = j.id
            data = job_dict(j)
        with self._lock:
            self._counts["queued"] += 1
        (self.gpu if pool == "gpu" else self.cpu).submit(self._run, job_id, params, fn)
        return data

    def _run(self, job_id: str, params: dict[str, Any], fn: JobFn) -> None:
        with self._lock:
            self._counts["queued"] -= 1
            self._counts["running"] += 1
        try:
            if job_id in self.cancel_requested:
                raise JobCancelled()
            with session_scope() as s:
                j = s.get(Job, job_id)
                j.status, j.started_at, j.message = "running", now(), "Starting…"
            ctx = JobContext(job_id, params)
            t0 = time.perf_counter()
            result = fn(ctx)
            elapsed = time.perf_counter() - t0
            with session_scope() as s:
                j = s.get(Job, job_id)
                j.status, j.progress, j.result, j.finished_at = "succeeded", 1.0, _jsonable(result), now()
                j.message = f"Done in {elapsed:.1f}s"
            log.info("job %s (%s) succeeded in %.1fs", job_id, fn.__name__, elapsed)
        except JobCancelled:
            self._finish(job_id, "cancelled", "Cancelled by user")
        except HTTPException as e:
            self._finish(job_id, "failed", str(e.detail))
        except Exception as e:  # noqa: BLE001 - report every failure to the user
            log.error("job %s failed: %s\n%s", job_id, e, traceback.format_exc())
            self._finish(job_id, "failed", _friendly(e))
        finally:
            self.cancel_requested.discard(job_id)
            with self._lock:
                self._counts["running"] -= 1

    def _finish(self, job_id: str, status: str, error: str) -> None:
        with session_scope() as s:
            j = s.get(Job, job_id)
            if j:
                j.status, j.error, j.finished_at = status, error, now()
                j.message = error if status == "cancelled" else "Failed"

    def cancel(self, job_id: str) -> None:
        self.cancel_requested.add(job_id)

    def counts(self) -> dict[str, int]:
        with self._lock:
            return dict(self._counts)

    def shutdown(self) -> None:
        self.gpu.shutdown(wait=False, cancel_futures=True)
        self.cpu.shutdown(wait=False, cancel_futures=True)


def _friendly(e: Exception) -> str:
    msg = str(e) or e.__class__.__name__
    low = msg.lower()
    if "out of memory" in low or "cuda oom" in low:
        return "The GPU ran out of memory. Close other GPU apps, unload models in Model Manager, or switch the device to CPU in Settings."
    if isinstance(e, (ConnectionError, OSError)) and ("huggingface" in low or "connection" in low):
        return f"Could not download model files: {msg}"
    return msg[:2000]


def _jsonable(v: Any) -> Any:
    if isinstance(v, dict):
        return {str(k): _jsonable(x) for k, x in v.items()}
    if isinstance(v, (list, tuple)):
        return [_jsonable(x) for x in v]
    if isinstance(v, (str, int, float, bool)) or v is None:
        return v
    try:
        import numpy as np

        if isinstance(v, np.generic):
            return v.item()
    except ImportError:  # pragma: no cover
        pass
    return str(v)


def job_dict(j: Job) -> dict[str, Any]:
    return {
        "id": j.id, "type": j.type, "status": j.status, "progress": j.progress, "message": j.message or "",
        "params": j.params or {}, "result": j.result, "error": j.error, "project_id": j.project_id,
        "created_at": iso(j.created_at), "started_at": iso(j.started_at), "finished_at": iso(j.finished_at),
    }


manager = JobManager()
