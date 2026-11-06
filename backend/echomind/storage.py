"""Asset storage: safe uploads, generated outputs, format conversion cache."""
from __future__ import annotations

import logging
import mimetypes
import re
from pathlib import Path
from typing import Any

import numpy as np
from fastapi import HTTPException, UploadFile
from sqlalchemy.orm import Session

from . import audio as A
from .config import ALLOWED_UPLOAD_EXT, ASSETS_DIR, CACHE_DIR, VIDEO_EXT
from .db import Asset, Project, iso, new_id, now, session_scope

log = logging.getLogger(__name__)

_SAFE = re.compile(r"[^A-Za-z0-9._ -]+")

MIME_BY_EXT = {
    ".wav": "audio/wav", ".mp3": "audio/mpeg", ".flac": "audio/flac", ".ogg": "audio/ogg", ".oga": "audio/ogg",
    ".opus": "audio/ogg", ".m4a": "audio/mp4", ".aac": "audio/aac", ".webm": "audio/webm", ".wma": "audio/x-ms-wma",
    ".mp4": "video/mp4", ".mkv": "video/x-matroska", ".mov": "video/quicktime", ".avi": "video/x-msvideo", ".m4v": "video/mp4",
    ".srt": "application/x-subrip", ".vtt": "text/vtt", ".txt": "text/plain", ".json": "application/json",
}


def safe_name(name: str, default: str = "file") -> str:
    name = Path(name or default).name
    name = _SAFE.sub("_", name).strip(" .") or default
    return name[:150]


def abs_path(asset: Asset) -> Path:
    p = (ASSETS_DIR / asset.path).resolve()
    if ASSETS_DIR not in p.parents:  # defence in depth against path traversal
        raise HTTPException(400, "Invalid asset path")
    return p


def asset_dict(a: Asset) -> dict[str, Any]:
    return {
        "id": a.id, "kind": a.kind, "title": a.title, "filename": a.filename, "mime": a.mime, "size": a.size,
        "duration": a.duration, "sample_rate": a.sample_rate, "origin": a.origin, "project_id": a.project_id,
        "meta": a.meta or {}, "created_at": iso(a.created_at), "url": f"/api/assets/{a.id}/content",
    }


def _touch_project(s: Session, project_id: str | None) -> str | None:
    if not project_id:
        return None
    p = s.get(Project, project_id)
    if not p:
        return None
    p.updated_at = now()
    return p.id


async def save_upload(file: UploadFile, *, kind: str = "upload", origin: str = "upload", project_id: str | None = None, max_mb: int = 1024) -> dict[str, Any]:
    original = safe_name(file.filename or "upload")
    ext = Path(original).suffix.lower()
    if not ext and file.content_type:
        ext = {"audio/webm": ".webm", "audio/ogg": ".ogg", "audio/wav": ".wav", "audio/mpeg": ".mp3", "video/mp4": ".mp4"}.get(file.content_type.split(";")[0], "")
        original += ext
    if ext not in ALLOWED_UPLOAD_EXT:
        raise HTTPException(415, f"Unsupported file type '{ext or file.content_type}'. Allowed: {', '.join(sorted(ALLOWED_UPLOAD_EXT))}")
    aid = new_id()
    rel = Path(aid[:2]) / f"{aid}{ext}"
    dest = ASSETS_DIR / rel
    dest.parent.mkdir(parents=True, exist_ok=True)
    limit = max_mb * 1024 * 1024
    size = 0
    try:
        with dest.open("wb") as f:
            while chunk := await file.read(1024 * 1024):
                size += len(chunk)
                if size > limit:
                    raise HTTPException(413, f"File exceeds the {max_mb} MB upload limit")
                f.write(chunk)
    except BaseException:
        dest.unlink(missing_ok=True)
        raise
    info = A.probe(dest)
    if not info["has_audio"] and not info["has_video"]:
        dest.unlink(missing_ok=True)
        raise HTTPException(422, "The file does not contain a readable audio or video stream")
    mime = MIME_BY_EXT.get(ext, "application/octet-stream")
    if ext == ".webm" and info["has_video"]:
        mime = "video/webm"
    if ext in VIDEO_EXT and not info["has_video"]:
        mime = mime.replace("video/", "audio/")
    with session_scope() as s:
        a = Asset(
            id=aid, kind=kind, origin=origin, title=Path(original).stem, filename=original, path=rel.as_posix(), mime=mime,
            size=size, duration=info["duration"], sample_rate=info["sample_rate"], project_id=_touch_project(s, project_id),
            meta={"channels": info["channels"], "has_video": info["has_video"]},
        )
        s.add(a)
        s.flush()
        return asset_dict(a)


async def save_temp_upload(file: UploadFile, max_mb: int = 200) -> Path:
    """Validate an uploaded audio file and store it in the cache for one-off analysis (not registered as an asset).

    The caller must delete the returned path. Raises 415/413/422 like save_upload.
    """
    original = safe_name(file.filename or "upload")
    ext = Path(original).suffix.lower()
    if not ext and file.content_type:
        ext = {"audio/webm": ".webm", "audio/ogg": ".ogg", "audio/wav": ".wav", "audio/mpeg": ".mp3"}.get(file.content_type.split(";")[0], "")
    if ext not in ALLOWED_UPLOAD_EXT:
        raise HTTPException(415, f"Unsupported file type '{ext or file.content_type}'")
    dest = CACHE_DIR / f"tmp-{new_id()}{ext}"
    size, limit = 0, max_mb * 1024 * 1024
    try:
        with dest.open("wb") as f:
            while chunk := await file.read(1024 * 1024):
                size += len(chunk)
                if size > limit:
                    raise HTTPException(413, f"File exceeds the {max_mb} MB limit")
                f.write(chunk)
        if size == 0:
            raise HTTPException(422, "The uploaded recording is empty (0 bytes)")
        if not A.probe(dest)["has_audio"]:
            raise HTTPException(422, "The file does not contain a readable audio stream")
    except BaseException:
        dest.unlink(missing_ok=True)
        raise
    return dest


def save_array(audio: np.ndarray, sr: int, *, kind: str, title: str, origin: str = "generated", project_id: str | None = None, meta: dict | None = None) -> dict[str, Any]:
    aid = new_id()
    rel = Path(aid[:2]) / f"{aid}.wav"
    dest = ASSETS_DIR / rel
    dest.parent.mkdir(parents=True, exist_ok=True)
    A.save_wav(dest, audio, sr)
    dur = (audio.shape[0] / sr) if audio.size else 0.0
    with session_scope() as s:
        a = Asset(
            id=aid, kind=kind, origin=origin, title=title[:300] or kind, filename=f"{safe_name(title, kind)[:80]}.wav",
            path=rel.as_posix(), mime="audio/wav", size=dest.stat().st_size, duration=dur, sample_rate=sr,
            project_id=_touch_project(s, project_id), meta=meta or {},
        )
        s.add(a)
        s.flush()
        return asset_dict(a)


def save_file(src_path: Path, *, kind: str, title: str, ext: str, origin: str = "generated", project_id: str | None = None, meta: dict | None = None, move: bool = True) -> dict[str, Any]:
    """Register an already-written file (e.g. muxed video, SRT) as an asset."""
    aid = new_id()
    rel = Path(aid[:2]) / f"{aid}{ext}"
    dest = ASSETS_DIR / rel
    dest.parent.mkdir(parents=True, exist_ok=True)
    if move:
        Path(src_path).replace(dest)
    else:
        dest.write_bytes(Path(src_path).read_bytes())
    info = A.probe(dest) if ext not in {".srt", ".vtt", ".txt", ".json"} else {"duration": None, "sample_rate": None}
    with session_scope() as s:
        a = Asset(
            id=aid, kind=kind, origin=origin, title=title[:300], filename=f"{safe_name(title, kind)[:80]}{ext}", path=rel.as_posix(),
            mime=MIME_BY_EXT.get(ext, "application/octet-stream"), size=dest.stat().st_size, duration=info.get("duration"),
            sample_rate=info.get("sample_rate"), project_id=_touch_project(s, project_id), meta=meta or {},
        )
        s.add(a)
        s.flush()
        return asset_dict(a)


def save_text(text: str, *, kind: str, title: str, ext: str, project_id: str | None = None, meta: dict | None = None) -> dict[str, Any]:
    tmp = CACHE_DIR / f"{new_id()}{ext}"
    tmp.write_text(text, encoding="utf-8")
    return save_file(tmp, kind=kind, title=title, ext=ext, project_id=project_id, meta=meta)


def get_asset(s: Session, asset_id: str) -> Asset:
    a = s.get(Asset, asset_id)
    if not a:
        raise HTTPException(404, "Asset not found")
    return a


def asset_path(asset_id: str) -> Path:
    with session_scope() as s:
        a = get_asset(s, asset_id)
        p = abs_path(a)
    if not p.exists():
        raise HTTPException(410, "Asset file is missing from disk")
    return p


def load_asset_audio(asset_id: str, sr: int | None = None, mono: bool = True) -> tuple[np.ndarray, int]:
    return A.load_audio(asset_path(asset_id), sr=sr, mono=mono)


def converted_path(asset: Asset, fmt: str) -> Path:
    """Return a path to the asset in `fmt`, converting and caching on first request."""
    src = abs_path(asset)
    if src.suffix.lower() == f".{fmt}":
        return src
    out = CACHE_DIR / "converted" / f"{asset.id}.{fmt}"
    out.parent.mkdir(parents=True, exist_ok=True)
    if not out.exists() or out.stat().st_mtime < src.stat().st_mtime:
        tmp = out.with_suffix(f".tmp.{fmt}")
        A.encode(src, tmp, fmt)
        tmp.replace(out)
    return out


def delete_asset_files(asset: Asset) -> None:
    try:
        abs_path(asset).unlink(missing_ok=True)
    except HTTPException:
        pass
    for f in (CACHE_DIR / "converted").glob(f"{asset.id}.*"):
        f.unlink(missing_ok=True)


def guess_mime(path: Path) -> str:
    return MIME_BY_EXT.get(path.suffix.lower()) or mimetypes.guess_type(path.name)[0] or "application/octet-stream"
