"""Runtime configuration. Everything is overridable with ECHOMIND_* environment variables."""
from __future__ import annotations

import os
from pathlib import Path

# Verify TLS against the operating system's certificate store instead of only certifi's
# bundle. Needed on networks/antivirus that inspect TLS with a locally trusted root CA.
try:
    import truststore

    truststore.inject_into_ssl()
except ImportError:  # pragma: no cover
    pass

BACKEND_DIR = Path(__file__).resolve().parent.parent
ROOT_DIR = BACKEND_DIR.parent

DATA_DIR = Path(os.environ.get("ECHOMIND_DATA_DIR", ROOT_DIR / "data")).resolve()
ASSETS_DIR = DATA_DIR / "assets"
VOICES_DIR = DATA_DIR / "voices"
MODELS_DIR = DATA_DIR / "models"
CACHE_DIR = DATA_DIR / "cache"
LOG_DIR = DATA_DIR / "logs"
BIN_DIR = DATA_DIR / "bin"
FRONTEND_DIST = Path(os.environ.get("ECHOMIND_FRONTEND_DIST", ROOT_DIR / "frontend" / "dist")).resolve()

HOST = os.environ.get("ECHOMIND_HOST", "127.0.0.1")
PORT = int(os.environ.get("ECHOMIND_PORT", "8765"))
DATABASE_URL = os.environ.get("ECHOMIND_DATABASE_URL", f"sqlite:///{(DATA_DIR / 'echomind.db').as_posix()}")
# Extra hostnames allowed in the Host header (comma separated), e.g. for LAN/cloud deployments.
ALLOWED_HOSTS = {h.strip().lower() for h in os.environ.get("ECHOMIND_ALLOWED_HOSTS", "").split(",") if h.strip()}

for d in (DATA_DIR, ASSETS_DIR, VOICES_DIR, MODELS_DIR, CACHE_DIR, LOG_DIR, BIN_DIR):
    d.mkdir(parents=True, exist_ok=True)

# Keep every model download inside the EchoMind data directory.
os.environ.setdefault("HF_HOME", str(MODELS_DIR / "huggingface"))
os.environ.setdefault("TORCH_HOME", str(MODELS_DIR / "torch"))
os.environ.setdefault("HF_HUB_DISABLE_TELEMETRY", "1")
# Fail (and let callers retry) instead of hanging forever on a stalled connection.
os.environ.setdefault("HF_HUB_DOWNLOAD_TIMEOUT", "60")
os.environ.setdefault("HF_HUB_ETAG_TIMEOUT", "30")
# Use plain HTTP downloads rather than the hf_xet transfer backend: on the development machine hf_xet
# stalled twice mid-file without honouring HF_HUB_DOWNLOAD_TIMEOUT (so retries never fired) and could
# not resume. Plain HTTP honours the timeout and resumes `.incomplete` files. Set HF_HUB_DISABLE_XET=0 to opt back in.
os.environ.setdefault("HF_HUB_DISABLE_XET", "1")
os.environ.setdefault("TOKENIZERS_PARALLELISM", "false")
# Windows: symlinks in the HF cache need developer mode; fall back to copies silently.
os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")

ALLOWED_UPLOAD_EXT = {
    ".wav", ".mp3", ".flac", ".ogg", ".oga", ".opus", ".m4a", ".aac", ".webm", ".wma",
    ".mp4", ".mkv", ".mov", ".avi", ".m4v",
}
VIDEO_EXT = {".mp4", ".mkv", ".mov", ".avi", ".m4v"}
