"""Hugging Face Hub helpers: cache checks, resumable downloads with an optional token, deletion.

Why a custom downloader for large files: huggingface_hub >= 1.x writes every download to a fresh,
process-unique temp file (`<etag>.<random>.incomplete`, opened with "wb"), so any interruption restarts
the file from zero. On the development machine connections dropped ~20 minutes in, which made a 3.3 GB
file practically impossible to fetch. Large files are therefore downloaded by EchoMind into a *stable*
partial file with HTTP Range requests (resuming after every failure, across retries and restarts),
verified against the SHA-256 that the Hub publishes as the file's ETag, and placed in the cache's
`blobs/<etag>` slot — where huggingface_hub finds and links it without downloading anything.
"""
from __future__ import annotations

import fnmatch
import hashlib
import logging
import os
import re
import shutil
import time
from pathlib import Path

log = logging.getLogger(__name__)

LARGE_FILE_BYTES = 200 * 1024 * 1024
_SHA256 = re.compile(r"^[0-9a-f]{64}$")


def _token() -> str | None:
    from .. import settings_store

    return settings_store.get("hf_token") or None


def hf_cached(repo: str, filename: str) -> bool:
    try:
        from huggingface_hub import try_to_load_from_cache

        r = try_to_load_from_cache(repo, filename)
        return isinstance(r, str)
    except Exception:
        return False


def _storage_folder(repo: str) -> Path:
    from huggingface_hub.constants import HF_HUB_CACHE

    return Path(HF_HUB_CACHE) / ("models--" + repo.replace("/", "--"))


def resumable_download(repo: str, filename: str, attempts: int = 60, progress=None) -> str:  # noqa: ANN001
    """Fetch one (large) file into the HF cache blob slot, resuming after interruptions; verify SHA-256. Returns the ETag."""
    import httpx
    from huggingface_hub import get_hf_file_metadata, hf_hub_url
    from huggingface_hub.utils import build_hf_headers

    url = hf_hub_url(repo, filename)
    meta = get_hf_file_metadata(url, token=_token())
    etag, size = meta.etag, meta.size
    if not etag or not size:
        raise RuntimeError(f"no ETag/size for {repo}/{filename}; cannot resume safely")
    blobs = _storage_folder(repo) / "blobs"
    blobs.mkdir(parents=True, exist_ok=True)
    blob = blobs / etag
    if blob.exists():
        return etag
    part = blobs / f"{etag}.echomind-partial"
    headers = build_hf_headers(token=_token())
    last_log = 0.0
    for attempt in range(1, attempts + 1):
        have = part.stat().st_size if part.exists() else 0
        if have >= size:
            break
        if have:
            log.info("resuming %s/%s at %.0f MB of %.0f MB (attempt %d)", repo, filename, have / 2**20, size / 2**20, attempt)
        try:
            # Re-resolve each attempt: the CDN location is a signed URL that can expire.
            location = get_hf_file_metadata(url, token=_token()).location or url
            req_headers = {**headers, "Range": f"bytes={have}-"} if have else dict(headers)
            with httpx.stream("GET", location, headers=req_headers, follow_redirects=True,
                              timeout=httpx.Timeout(60.0, connect=30.0)) as r:
                if r.status_code == 200 and have:
                    log.warning("server ignored the Range request; restarting %s", filename)
                    have = 0
                elif r.status_code not in (200, 206):
                    raise RuntimeError(f"HTTP {r.status_code} downloading {filename}")
                with open(part, "ab" if have else "wb") as f:
                    for chunk in r.iter_bytes(4 * 1024 * 1024):
                        f.write(chunk)
                        have += len(chunk)
                        now = time.monotonic()
                        if now - last_log > 30:
                            last_log = now
                            log.info("downloading %s/%s: %.0f / %.0f MB", repo, filename, have / 2**20, size / 2**20)
                        if progress:
                            progress(min(0.99, have / size), f"Downloading {filename}: {have / 2**20:.0f}/{size / 2**20:.0f} MB")
        except Exception as e:  # noqa: BLE001 - network errors come in many types
            if attempt == attempts:
                raise RuntimeError(f"download of {repo}/{filename} kept failing ({type(e).__name__}: {e}); "
                                   f"{have / 2**20:.0f} MB are kept and the next attempt resumes from there") from e
            log.warning("download of %s/%s interrupted at %.0f MB (%s: %r) - resuming", repo, filename, have / 2**20, type(e).__name__, e)
            time.sleep(min(30, 2 * attempt))
    if part.stat().st_size != size:
        raise RuntimeError(f"{filename}: size {part.stat().st_size} != expected {size}")
    if _SHA256.match(etag):
        h = hashlib.sha256()
        with open(part, "rb") as f:
            for chunk in iter(lambda: f.read(8 * 1024 * 1024), b""):
                h.update(chunk)
        if h.hexdigest() != etag:
            part.unlink(missing_ok=True)
            raise RuntimeError(f"{filename}: SHA-256 mismatch (corrupt download discarded; retry the download)")
    os.replace(part, blob)
    log.info("downloaded and verified %s/%s (%.0f MB)", repo, filename, size / 2**20)
    return etag


def _place_and_compact(repo: str, filename: str, etag: str) -> str:
    """Let huggingface_hub create the snapshot pointer from our blob; drop the blob if it was copied."""
    from huggingface_hub import hf_hub_download

    pointer = Path(hf_hub_download(repo, filename, token=_token()))
    blob = _storage_folder(repo) / "blobs" / etag
    # Windows without symlink rights: the pointer is a full copy, so keep only one copy on disk.
    if pointer.exists() and not pointer.is_symlink() and blob.exists() and blob.stat().st_size == pointer.stat().st_size:
        blob.unlink()
    return str(pointer)


def _large_files(repo: str, files: list[str] | None, allow_patterns: list[str] | None) -> list[str]:
    from huggingface_hub import HfApi

    info = HfApi().model_info(repo, files_metadata=True, token=_token())
    out = []
    for s in info.siblings or []:
        name, sz = s.rfilename, s.size or 0
        wanted = (name in files) if files else (not allow_patterns or any(fnmatch.fnmatch(name, pat) for pat in allow_patterns))
        if wanted and sz >= LARGE_FILE_BYTES and not hf_cached(repo, name):
            out.append(name)
    return out


def hf_download(repo: str, files: list[str] | None = None, allow_patterns: list[str] | None = None, attempts: int = 5) -> str:
    """Download with retries. Large files are fetched resumably first (see module docstring)."""
    from huggingface_hub import hf_hub_download, snapshot_download

    try:
        for name in _large_files(repo, files, allow_patterns):
            etag = resumable_download(repo, name)
            _place_and_compact(repo, name, etag)
    except Exception as e:  # noqa: BLE001
        log.warning("resumable pre-download for %s did not complete (%r); falling back to huggingface_hub", repo, e)
    for attempt in range(1, attempts + 1):
        try:
            if files:
                path = ""
                for f in files:
                    path = hf_hub_download(repo, f, token=_token())
                return path
            return snapshot_download(repo, allow_patterns=allow_patterns, token=_token(), max_workers=2)
        except Exception as e:  # noqa: BLE001 - network errors come in many types
            if attempt == attempts or "401" in str(e) or "403" in str(e) or "404" in str(e):
                raise
            log.warning("download of %s failed (attempt %d/%d): %r – retrying", repo, attempt, attempts, e)
            time.sleep(min(30, 3 * attempt))
    return ""


def hf_delete(repo: str) -> None:
    try:
        from huggingface_hub import scan_cache_dir

        for r in scan_cache_dir().repos:
            if r.repo_id == repo:
                shutil.rmtree(r.repo_path, ignore_errors=True)
                log.info("deleted cached weights for %s", repo)
    except Exception as e:  # pragma: no cover
        log.warning("could not delete %s: %s", repo, e)
