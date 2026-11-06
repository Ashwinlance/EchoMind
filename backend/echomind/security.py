"""Local authentication.

Rules
-----
* Every request must target an allowed Host (loopback by default) — blocks DNS rebinding.
* A valid API key (``Authorization: Bearer em_…``, ``X-API-Key`` or ``?api_key=`` for WebSockets)
  always authenticates.
* Without a key, requests from this machine are trusted when ``require_api_key`` is off and:
    - the method is safe (GET/HEAD/OPTIONS), or
    - the request carries ``X-EchoMind-Client`` and any ``Origin`` is a loopback origin.
  Browsers cannot attach that header cross-origin without a CORS preflight, which this
  server never approves, so other websites cannot drive the API (CSRF protection).
* WebSockets (not covered by CORS) require a loopback ``Origin`` or an API key.
"""
from __future__ import annotations

import hashlib
import hmac
import secrets
from datetime import datetime, timezone
from urllib.parse import urlparse

from fastapi import Request, WebSocket
from starlette.responses import JSONResponse

from . import settings_store
from .config import ALLOWED_HOSTS
from .db import ApiKey, session_scope

LOOPBACK_HOSTS = {"127.0.0.1", "localhost", "::1", "[::1]"}
SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}
PUBLIC_PATHS = {"/api/health"}


def hash_key(secret: str) -> str:
    return hashlib.sha256(secret.encode()).hexdigest()


def new_key() -> tuple[str, str, str]:
    """Returns (secret, prefix, hash)."""
    secret = "em_" + secrets.token_urlsafe(32)
    return secret, secret[:10], hash_key(secret)


def _host_only(value: str) -> str:
    v = value.strip().lower()
    if v.startswith("["):
        return v.split("]")[0] + "]"
    return v.rsplit(":", 1)[0] if v.count(":") == 1 else v


def host_allowed(host_header: str | None) -> bool:
    if not host_header:
        return False
    h = _host_only(host_header)
    return h in LOOPBACK_HOSTS or h in ALLOWED_HOSTS


def origin_is_local(origin: str | None) -> bool:
    if not origin or origin == "null":
        return origin is None
    try:
        host = urlparse(origin).hostname or ""
    except ValueError:
        return False
    return host in LOOPBACK_HOSTS or host.strip("[]") in {"::1"} or host in ALLOWED_HOSTS


def client_is_local(client_host: str | None) -> bool:
    return client_host in {"127.0.0.1", "::1", "localhost", "testclient"}


def extract_key(headers, query) -> str | None:  # noqa: ANN001
    auth = headers.get("authorization", "")
    if auth.lower().startswith("bearer "):
        return auth[7:].strip()
    return headers.get("x-api-key") or query.get("api_key")


def check_key(secret: str | None) -> bool:
    if not secret or not secret.startswith("em_"):
        return False
    h = hash_key(secret)
    with session_scope() as s:
        k = s.query(ApiKey).filter(ApiKey.prefix == secret[:10], ApiKey.revoked.is_(False)).all()
        for row in k:
            if hmac.compare_digest(row.hash, h):
                row.last_used_at = datetime.now(timezone.utc)
                return True
    return False


def http_authorized(request: Request) -> tuple[bool, int, str]:
    if not host_allowed(request.headers.get("host")):
        return False, 421, "Host not allowed. Set ECHOMIND_ALLOWED_HOSTS to serve on other hostnames."
    path = request.url.path
    if not (path.startswith("/api") or path.startswith("/ws")) or path in PUBLIC_PATHS:
        return True, 200, ""  # SPA assets, /docs, /openapi.json
    key = extract_key(request.headers, request.query_params)
    if key:
        return (True, 200, "") if check_key(key) else (False, 401, "Invalid or revoked API key")
    if settings_store.get("require_api_key"):
        return False, 401, "An API key is required (Settings → Security)."
    if not client_is_local(request.client.host if request.client else None):
        return False, 401, "Remote clients must authenticate with an API key."
    if request.method in SAFE_METHODS:
        return True, 200, ""
    if request.headers.get("x-echomind-client") and origin_is_local(request.headers.get("origin")):
        return True, 200, ""
    return False, 403, "Cross-site request blocked. Use an API key for programmatic access."


async def auth_middleware(request: Request, call_next):  # noqa: ANN001, ANN201
    ok, code, msg = http_authorized(request)
    if not ok:
        return JSONResponse({"detail": msg}, status_code=code)
    return await call_next(request)


def ws_authorized(ws: WebSocket) -> bool:
    if not host_allowed(ws.headers.get("host")):
        return False
    key = extract_key(ws.headers, ws.query_params)
    if key:
        return check_key(key)
    if settings_store.get("require_api_key"):
        return False
    return client_is_local(ws.client.host if ws.client else None) and origin_is_local(ws.headers.get("origin"))
