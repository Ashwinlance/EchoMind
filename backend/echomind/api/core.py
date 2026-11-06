"""System, settings, API keys, jobs, assets, projects and model management."""
from __future__ import annotations

import logging
import shutil
from pathlib import Path
from typing import Any, Literal

import psutil
from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from sqlalchemy import func, or_
from sqlalchemy.orm import Session

from .. import __version__, settings_store, storage
from .. import audio as A
from ..config import DATA_DIR
from ..db import ApiKey, Asset, Job, Project, get_session, iso, now
from ..engines import cuda_available, gpu_memory, llm, resources
from ..jobs import job_dict, manager
from ..security import new_key
from ..services import tts as tts_service

log = logging.getLogger(__name__)
router = APIRouter(prefix="/api")


# --- system --------------------------------------------------------------------------

@router.get("/health", tags=["system"])
def health() -> dict[str, Any]:
    return {"status": "ok", "version": __version__}


_dir_size_cache: dict[str, Any] = {"t": 0.0, "v": 0}


def _data_size() -> int:
    import time

    if time.monotonic() - _dir_size_cache["t"] < 30:
        return _dir_size_cache["v"]
    total = 0
    for p in DATA_DIR.rglob("*"):
        try:
            if p.is_file():
                total += p.stat().st_size
        except OSError:
            pass
    _dir_size_cache.update(t=time.monotonic(), v=total)
    return total


@router.get("/system/stats", tags=["system"])
def system_stats() -> dict[str, Any]:
    vm = psutil.virtual_memory()
    du = shutil.disk_usage(DATA_DIR)
    gpu = None
    mem = gpu_memory()
    if mem:
        name, util, temp, torch_alloc = "GPU", None, None, 0
        try:
            import pynvml

            pynvml.nvmlInit()
            h = pynvml.nvmlDeviceGetHandleByIndex(0)
            name = pynvml.nvmlDeviceGetName(h)
            name = name.decode() if isinstance(name, bytes) else name
            util = pynvml.nvmlDeviceGetUtilizationRates(h).gpu
            temp = pynvml.nvmlDeviceGetTemperature(h, pynvml.NVML_TEMPERATURE_GPU)
        except Exception:
            pass
        try:
            import torch

            torch_alloc = int(torch.cuda.memory_reserved()) if torch.cuda.is_available() else 0
        except Exception:
            pass
        gpu = {"name": name, "vram_total": mem[1], "vram_used": mem[1] - mem[0], "utilization": util, "temperature": temp, "torch_allocated": torch_alloc}
    ok, models = llm.list_models()
    return {
        "cpu_percent": psutil.cpu_percent(interval=None), "cpu_count": psutil.cpu_count(), "ram_total": vm.total, "ram_used": vm.total - vm.available,
        "disk_total": du.total, "disk_used": du.used, "data_bytes": _data_size(), "gpu": gpu, "cuda_available": cuda_available(),
        "loaded_models": resources.loaded_ids(), "queue": manager.counts(), "ollama": {"available": ok, "models": models},
        "ffmpeg": A.has_ffmpeg(), "version": __version__,
    }


LANGS = {
    "en": "English", "hi": "Hindi", "es": "Spanish", "fr": "French", "de": "German", "it": "Italian", "pt": "Portuguese", "ru": "Russian",
    "ja": "Japanese", "ko": "Korean", "zh": "Chinese", "ar": "Arabic", "tr": "Turkish", "nl": "Dutch", "pl": "Polish", "sv": "Swedish",
    "da": "Danish", "no": "Norwegian", "fi": "Finnish", "el": "Greek", "he": "Hebrew", "ms": "Malay", "sw": "Swahili", "ta": "Tamil",
    "te": "Telugu", "bn": "Bengali", "mr": "Marathi", "gu": "Gujarati", "kn": "Kannada", "ml": "Malayalam", "pa": "Punjabi", "ur": "Urdu",
    "id": "Indonesian", "vi": "Vietnamese", "th": "Thai", "uk": "Ukrainian", "cs": "Czech", "ro": "Romanian", "hu": "Hungarian", "fa": "Persian",
}


@router.get("/meta/languages", tags=["system"])
def languages(task: str = "tts", engine: str | None = None) -> list[dict[str, str]]:
    if task == "tts":
        codes = resources.get(engine).info.languages if engine in resources.engines else sorted(set(resources.get("chatterbox-multilingual").info.languages) | {"en"})
    elif task == "dub":
        codes = resources.get("chatterbox-multilingual").info.languages
    else:  # stt / translate
        codes = list(LANGS)
    out = [{"code": c, "name": LANGS.get(c, c)} for c in codes if len(c) <= 3]
    return sorted(out, key=lambda x: (x["code"] != "en", x["name"]))


# --- settings ------------------------------------------------------------------------

class SettingsPatch(BaseModel):
    device_preference: Literal["auto", "cuda", "cpu"] | None = None
    whisper_default_model: Literal["tiny", "base", "small", "medium", "large-v3-turbo"] | None = None
    llm_default_model: str | None = None
    ollama_url: str | None = None
    require_api_key: bool | None = None
    keep_models_loaded: bool | None = None
    hf_token: str | None = None
    max_upload_mb: int | None = Field(None, ge=10, le=8192)
    default_output_format: Literal["wav", "mp3"] | None = None


def _public_settings() -> dict[str, Any]:
    s = settings_store.get_all()
    token = s.pop("hf_token", "")
    if not s["llm_default_model"]:
        s["llm_default_model"] = llm.default_model()
    return {**s, "hf_token_set": bool(token), "data_dir": str(DATA_DIR)}


@router.get("/settings", tags=["settings"])
def get_settings() -> dict[str, Any]:
    return _public_settings()


@router.patch("/settings", tags=["settings"])
def patch_settings(body: SettingsPatch) -> dict[str, Any]:
    patch = body.model_dump(exclude_none=True)
    if "ollama_url" in patch and not patch["ollama_url"].startswith(("http://", "https://")):
        raise HTTPException(422, "Ollama URL must start with http:// or https://")
    if patch.get("device_preference"):
        resources.unload_all()  # next use reloads on the new device
    settings_store.update(patch)
    return _public_settings()


# --- API keys --------------------------------------------------------------------------

class KeyCreate(BaseModel):
    name: str = Field("Personal key", max_length=200)


def _key_dict(k: ApiKey) -> dict[str, Any]:
    return {"id": k.id, "name": k.name, "prefix": k.prefix, "created_at": iso(k.created_at), "last_used_at": iso(k.last_used_at), "revoked": k.revoked}


@router.get("/keys", tags=["auth"])
def list_keys(s: Session = Depends(get_session)) -> list[dict[str, Any]]:
    return [_key_dict(k) for k in s.query(ApiKey).order_by(ApiKey.created_at.desc())]


@router.post("/keys", tags=["auth"], status_code=201)
def create_key(body: KeyCreate, s: Session = Depends(get_session)) -> dict[str, Any]:
    secret, prefix, h = new_key()
    k = ApiKey(name=body.name.strip() or "Personal key", prefix=prefix, hash=h)
    s.add(k)
    s.flush()
    return {"key": _key_dict(k), "secret": secret}


@router.delete("/keys/{key_id}", tags=["auth"], status_code=204)
def revoke_key(key_id: str, s: Session = Depends(get_session)) -> None:
    k = s.get(ApiKey, key_id)
    if not k:
        raise HTTPException(404, "Key not found")
    k.revoked = True


# --- jobs ----------------------------------------------------------------------------

@router.get("/jobs", tags=["jobs"])
def list_jobs(limit: int = Query(50, le=500), status: str | None = None, type: str | None = None, s: Session = Depends(get_session)) -> list[dict[str, Any]]:  # noqa: A002
    q = s.query(Job)
    if status:
        q = q.filter(Job.status == status)
    if type:
        q = q.filter(Job.type == type)
    return [job_dict(j) for j in q.order_by(Job.created_at.desc()).limit(limit)]


@router.get("/jobs/{job_id}", tags=["jobs"])
def get_job(job_id: str, s: Session = Depends(get_session)) -> dict[str, Any]:
    j = s.get(Job, job_id)
    if not j:
        raise HTTPException(404, "Job not found")
    return job_dict(j)


@router.post("/jobs/{job_id}/cancel", tags=["jobs"])
def cancel_job(job_id: str, s: Session = Depends(get_session)) -> dict[str, Any]:
    j = s.get(Job, job_id)
    if not j:
        raise HTTPException(404, "Job not found")
    if j.status in ("queued", "running"):
        manager.cancel(job_id)
    return job_dict(j)


# --- assets --------------------------------------------------------------------------

@router.get("/assets", tags=["files"])
def list_assets(limit: int = Query(100, le=1000), origin: str | None = None, kind: str | None = None, project_id: str | None = None,
                q: str | None = None, s: Session = Depends(get_session)) -> list[dict[str, Any]]:
    query = s.query(Asset)
    if origin:
        query = query.filter(Asset.origin == origin)
    else:
        query = query.filter(Asset.kind.notin_(["reference"]))
    if kind:
        query = query.filter(Asset.kind == kind)
    if project_id:
        query = query.filter(Asset.project_id == project_id)
    if q:
        like = f"%{q}%"
        query = query.filter(or_(Asset.title.ilike(like), Asset.filename.ilike(like)))
    return [storage.asset_dict(a) for a in query.order_by(Asset.created_at.desc()).limit(limit)]


@router.post("/assets", tags=["files"], status_code=201)
async def upload_asset(file: UploadFile = File(...), project_id: str | None = Form(None)) -> dict[str, Any]:
    return await storage.save_upload(file, project_id=project_id, max_mb=int(settings_store.get("max_upload_mb")))


@router.get("/assets/{asset_id}", tags=["files"])
def get_asset(asset_id: str, s: Session = Depends(get_session)) -> dict[str, Any]:
    return storage.asset_dict(storage.get_asset(s, asset_id))


class AssetPatch(BaseModel):
    title: str | None = Field(None, max_length=300)
    project_id: str | None = None


@router.patch("/assets/{asset_id}", tags=["files"])
def patch_asset(asset_id: str, body: AssetPatch, s: Session = Depends(get_session)) -> dict[str, Any]:
    a = storage.get_asset(s, asset_id)
    data = body.model_dump(exclude_unset=True)
    if "title" in data and data["title"]:
        a.title = data["title"].strip()
    if "project_id" in data:
        if data["project_id"] and not s.get(Project, data["project_id"]):
            raise HTTPException(404, "Project not found")
        a.project_id = data["project_id"] or None
    return storage.asset_dict(a)


@router.delete("/assets/{asset_id}", tags=["files"], status_code=204)
def delete_asset(asset_id: str, s: Session = Depends(get_session)) -> None:
    a = storage.get_asset(s, asset_id)
    storage.delete_asset_files(a)
    s.delete(a)


@router.get("/assets/{asset_id}/content", tags=["files"])
def asset_content(asset_id: str, format: Literal["wav", "mp3", "flac", "ogg"] | None = None, download: bool = False,  # noqa: A002
                  s: Session = Depends(get_session)) -> FileResponse:
    a = storage.get_asset(s, asset_id)
    path = storage.abs_path(a)
    if not path.exists():
        raise HTTPException(410, "File is missing from disk")
    if format and a.mime.startswith(("audio/", "video/")):
        path = storage.converted_path(a, format)
    name = f"{Path(a.filename).stem}{path.suffix}"
    return FileResponse(path, media_type=storage.guess_mime(path), filename=name if download else None,
                        content_disposition_type="attachment" if download else "inline")


# --- projects ------------------------------------------------------------------------

class ProjectBody(BaseModel):
    name: str = Field(..., min_length=1, max_length=200)
    description: str = ""


class ProjectPatch(BaseModel):
    name: str | None = Field(None, min_length=1, max_length=200)
    description: str | None = None


def _project_dict(p: Project, count: int) -> dict[str, Any]:
    return {"id": p.id, "name": p.name, "description": p.description, "created_at": iso(p.created_at), "updated_at": iso(p.updated_at), "asset_count": count}


@router.get("/projects", tags=["projects"])
def list_projects(limit: int = 200, s: Session = Depends(get_session)) -> list[dict[str, Any]]:
    counts = dict(s.query(Asset.project_id, func.count(Asset.id)).group_by(Asset.project_id).all())
    return [_project_dict(p, counts.get(p.id, 0)) for p in s.query(Project).order_by(Project.updated_at.desc()).limit(limit)]


@router.post("/projects", tags=["projects"], status_code=201)
def create_project(body: ProjectBody, s: Session = Depends(get_session)) -> dict[str, Any]:
    p = Project(name=body.name.strip(), description=body.description)
    s.add(p)
    s.flush()
    return _project_dict(p, 0)


@router.get("/projects/{pid}", tags=["projects"])
def get_project(pid: str, s: Session = Depends(get_session)) -> dict[str, Any]:
    p = s.get(Project, pid)
    if not p:
        raise HTTPException(404, "Project not found")
    return _project_dict(p, s.query(Asset).filter(Asset.project_id == pid).count())


@router.patch("/projects/{pid}", tags=["projects"])
def patch_project(pid: str, body: ProjectPatch, s: Session = Depends(get_session)) -> dict[str, Any]:
    p = s.get(Project, pid)
    if not p:
        raise HTTPException(404, "Project not found")
    for k, v in body.model_dump(exclude_none=True).items():
        setattr(p, k, v)
    p.updated_at = now()
    return _project_dict(p, s.query(Asset).filter(Asset.project_id == pid).count())


@router.delete("/projects/{pid}", tags=["projects"], status_code=204)
def delete_project(pid: str, s: Session = Depends(get_session)) -> None:
    p = s.get(Project, pid)
    if not p:
        raise HTTPException(404, "Project not found")
    s.query(Asset).filter(Asset.project_id == pid).update({Asset.project_id: None})
    s.delete(p)


# --- models ----------------------------------------------------------------------------

@router.get("/models", tags=["models"])
def list_models() -> list[dict[str, Any]]:
    out = [e.to_dict() for e in resources.engines.values()]
    ok, names = llm.list_models()
    out.append({
        "id": "ollama", "name": f"Local LLM via Ollama ({llm.default_model(names) or 'no model'})", "task": "Language model",
        "description": "Used for dubbing translation and voice agents. Manage models with `ollama pull <name>`.",
        "license": "depends on model", "commercial_use": True, "languages": [], "capabilities": {"models": names},
        "status": ("loaded" if names else "not_installed") if ok else "unavailable", "device": None, "vram_mb": 0, "size_mb": 0,
        "heavy": False, "error": None if ok else "Ollama is not running", "requires": ["Ollama"],
    })
    return out


def _engine_or_404(model_id: str):  # noqa: ANN202
    try:
        return resources.get(model_id)
    except KeyError:
        raise HTTPException(404, f"Unknown model '{model_id}'") from None


@router.post("/models/{model_id}/install", tags=["models"], status_code=202)
def install_model(model_id: str) -> dict[str, Any]:
    e = _engine_or_404(model_id)
    ok, why = e.available()
    if not ok:
        raise HTTPException(422, why)

    def run(ctx):  # noqa: ANN001, ANN202
        ctx.progress(0.05, f"Downloading {e.info.name}…")
        e.downloading = True
        try:
            e.download()
        finally:
            e.downloading = False
        return {"model": e.to_dict()}

    return manager.submit("model-install", {"model": model_id}, run, pool="cpu")


@router.post("/models/{model_id}/load", tags=["models"], status_code=202)
def load_model(model_id: str) -> dict[str, Any]:
    _engine_or_404(model_id)

    def run(ctx):  # noqa: ANN001, ANN202
        resources.acquire(model_id, ctx.progress)
        return {"model": resources.get(model_id).to_dict()}

    return manager.submit("model-load", {"model": model_id}, run)


@router.post("/models/{model_id}/unload", tags=["models"])
def unload_model(model_id: str) -> dict[str, Any]:
    e = _engine_or_404(model_id)
    resources.unload(model_id)
    return e.to_dict()


@router.post("/models/{model_id}/uninstall", tags=["models"])
def uninstall_model(model_id: str) -> dict[str, Any]:
    e = _engine_or_404(model_id)
    with resources.lock:
        e.uninstall()
    return e.to_dict()


@router.get("/llm/models", tags=["models"])
def llm_models() -> dict[str, Any]:
    ok, names = llm.list_models()
    return {"available": ok, "models": names, "default": llm.default_model(names)}


@router.get("/tts/engines", tags=["text-to-speech"])
def tts_engines() -> list[dict[str, Any]]:
    return tts_service.engine_catalog()
