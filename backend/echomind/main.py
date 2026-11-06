"""EchoMind FastAPI application."""
from __future__ import annotations

import logging
import logging.handlers
import sys
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from . import __version__, config
from . import audio as A
from .db import init_db


def setup_logging() -> None:
    # Libraries log emoji (e.g. Chatterbox's "✅ EOS token"); a cp1252 console/redirect cannot encode them.
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass
    fmt = logging.Formatter("%(asctime)s %(levelname)-7s %(name)s: %(message)s")
    root = logging.getLogger()
    if any(getattr(h, "_echomind", False) for h in root.handlers):
        return
    root.setLevel(logging.INFO)
    fh = logging.handlers.RotatingFileHandler(config.LOG_DIR / "echomind.log", maxBytes=5_000_000, backupCount=3, encoding="utf-8")
    fh.setFormatter(fmt)
    fh._echomind = True  # type: ignore[attr-defined]
    sh = logging.StreamHandler(sys.stdout)
    sh.setFormatter(fmt)
    sh._echomind = True  # type: ignore[attr-defined]
    root.addHandler(fh)
    root.addHandler(sh)
    for noisy in ("httpx", "httpcore", "urllib3", "huggingface_hub", "filelock", "numba", "matplotlib", "phonemizer"):
        logging.getLogger(noisy).setLevel(logging.WARNING)


@asynccontextmanager
async def lifespan(app: FastAPI):  # noqa: ANN201
    log = logging.getLogger("echomind")
    init_db()
    from .engines import register_all
    from .jobs import manager
    from .services.voices import seed_presets

    register_all()
    seed_presets()
    manager.recover()
    exe = A.ffmpeg_exe()
    log.info("EchoMind %s | data=%s | ffmpeg=%s", __version__, config.DATA_DIR, exe or "MISSING")
    yield
    manager.shutdown()


def create_app() -> FastAPI:
    setup_logging()
    app = FastAPI(
        title="EchoMind API",
        version=__version__,
        description="Self-hosted AI voice generation & audio intelligence. Heavy operations return a Job (202); poll `/api/jobs/{id}`.",
        lifespan=lifespan,
    )
    from .api import core, generation, ws
    from .security import auth_middleware

    app.middleware("http")(auth_middleware)
    app.include_router(core.router)
    app.include_router(generation.router)
    app.include_router(ws.router)

    @app.exception_handler(Exception)
    async def unhandled(request: Request, exc: Exception):  # noqa: ANN202
        logging.getLogger("echomind").exception("unhandled error on %s %s", request.method, request.url.path)
        return JSONResponse({"detail": f"Internal error: {exc}"}, status_code=500)

    dist = config.FRONTEND_DIST
    if (dist / "index.html").exists():
        app.mount("/assets", StaticFiles(directory=dist / "assets"), name="spa-assets")

        @app.get("/{path:path}", include_in_schema=False)
        async def spa(path: str):  # noqa: ANN202
            if path.startswith(("api/", "ws/")):
                return JSONResponse({"detail": "Not found"}, status_code=404)
            f = (dist / path).resolve()
            if path and dist in f.parents and f.is_file():
                return FileResponse(f)
            return FileResponse(dist / "index.html")

    return app


app = create_app()


def run() -> None:
    import uvicorn

    uvicorn.run("echomind.main:app", host=config.HOST, port=config.PORT, log_level="info", ws_max_size=32 * 1024 * 1024)


if __name__ == "__main__":
    run()
