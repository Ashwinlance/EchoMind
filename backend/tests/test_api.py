"""API tests that need no AI models: auth, CRUD, uploads, conversion, editing, persistence."""
from __future__ import annotations

import io

import numpy as np
import soundfile as sf

from .conftest import WEB, run_job, tone, upload_array, wait_job


# --- security --------------------------------------------------------------------------

def test_health_is_public(client):
    assert client.get("/api/health").json()["status"] == "ok"


def test_writes_need_client_header_or_key(client):
    assert client.post("/api/projects", json={"name": "x"}).status_code == 403
    assert client.post("/api/projects", json={"name": "x"}, headers={**WEB, "Origin": "https://evil.example"}).status_code == 403
    assert client.post("/api/projects", json={"name": "x"}, headers={**WEB, "Origin": "http://127.0.0.1:5173"}).status_code == 201


def test_foreign_host_rejected(client):
    assert client.get("/api/voices", headers={"Host": "attacker.example"}).status_code == 421


def test_api_key_lifecycle(client):
    r = client.post("/api/keys", json={"name": "ci"}, headers=WEB)
    assert r.status_code == 201
    secret, key = r.json()["secret"], r.json()["key"]
    assert secret not in client.get("/api/keys").text  # the secret is only ever returned once
    auth = {"Authorization": f"Bearer {secret}"}
    assert client.post("/api/projects", json={"name": "via key"}, headers=auth).status_code == 201
    assert client.post("/api/projects", json={"name": "bad"}, headers={"Authorization": "Bearer em_wrong"}).status_code == 401
    assert client.delete(f"/api/keys/{key['id']}", headers=WEB).status_code == 204
    assert client.post("/api/projects", json={"name": "revoked"}, headers=auth).status_code == 401
    listed = [k for k in client.get("/api/keys").json() if k["id"] == key["id"]][0]
    assert listed["revoked"] and listed["last_used_at"]


def test_require_api_key_setting(client):
    try:
        assert client.patch("/api/settings", json={"require_api_key": True}, headers=WEB).status_code == 200
        assert client.get("/api/voices").status_code == 401
        secret = None
        # creating a key is itself protected now, so use the DB helper directly
        from echomind.db import ApiKey, session_scope
        from echomind.security import new_key

        secret, prefix, h = new_key()
        with session_scope() as s:
            s.add(ApiKey(name="t", prefix=prefix, hash=h))
        assert client.get("/api/voices", headers={"X-API-Key": secret}).status_code == 200
    finally:
        client.patch("/api/settings", json={"require_api_key": False}, headers={"X-API-Key": secret} if secret else WEB)
    assert client.get("/api/voices").status_code == 200


# --- metadata & settings -------------------------------------------------------------------

def test_system_stats_shape(client):
    s = client.get("/api/system/stats").json()
    for k in ("cpu_percent", "ram_total", "disk_total", "queue", "ollama", "ffmpeg", "version"):
        assert k in s
    assert s["ffmpeg"] is True


def test_presets_seeded(client):
    voices = client.get("/api/voices").json()
    ids = {v["id"] for v in voices}
    assert "kokoro:af_heart" in ids and len([v for v in voices if v["kind"] == "preset"]) >= 20


def test_preset_cannot_be_deleted_or_renamed(client):
    assert client.delete("/api/voices/kokoro:af_heart", headers=WEB).status_code == 400
    r = client.patch("/api/voices/kokoro:af_heart", json={"name": "Hacked", "favorite": True}, headers=WEB)
    assert r.json()["name"] == "Heart" and r.json()["favorite"] is True


def test_languages_and_engines(client):
    langs = client.get("/api/meta/languages?task=dub").json()
    assert {"code": "hi", "name": "Hindi"} in langs
    engines = {e["id"]: e for e in client.get("/api/tts/engines").json()}
    assert engines["kokoro"]["controls"]["emotion"] is False
    assert engines["chatterbox"]["controls"]["emotion"] is True


def test_settings_validation(client):
    assert client.patch("/api/settings", json={"device_preference": "quantum"}, headers=WEB).status_code == 422
    assert client.patch("/api/settings", json={"ollama_url": "ftp://x"}, headers=WEB).status_code == 422
    r = client.patch("/api/settings", json={"whisper_default_model": "base"}, headers=WEB)
    assert r.json()["whisper_default_model"] == "base" and "hf_token" not in r.json()
    client.patch("/api/settings", json={"whisper_default_model": "small"}, headers=WEB)


def test_models_listing(client):
    models = {m["id"]: m for m in client.get("/api/models").json()}
    for mid in ("kokoro", "chatterbox", "whisper-small", "demucs-htdemucs", "audioldm2", "ecapa"):
        assert mid in models
    assert models["audioldm2"]["commercial_use"] is False
    assert client.post("/api/models/nope/load", headers=WEB).status_code == 404


# --- assets ----------------------------------------------------------------------------------

def test_upload_probe_download_and_convert(client):
    a = upload_array(client, tone(1.5, 24000), 24000, "tone.wav")
    assert a["duration"] and abs(a["duration"] - 1.5) < 0.05 and a["sample_rate"] == 24000
    wav = client.get(f"/api/assets/{a['id']}/content")
    assert wav.status_code == 200 and wav.content[:4] == b"RIFF"
    mp3 = client.get(f"/api/assets/{a['id']}/content?format=mp3&download=1")
    assert mp3.status_code == 200 and "attachment" in mp3.headers["content-disposition"]
    assert mp3.content[:3] == b"ID3" or mp3.content[0] == 0xFF


def test_video_detection_vs_cover_art(client, tmp_path):
    """Regression: MP4 video must be detected as video; an MP3 with embedded cover art stays audio."""
    from echomind import audio as A

    A.run_ffmpeg(["-y", "-f", "lavfi", "-i", "testsrc=size=160x120:rate=10:duration=1", "-f", "lavfi", "-i", "sine=frequency=440:duration=1",
                  "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", str(tmp_path / "v.mp4")])
    A.run_ffmpeg(["-y", "-f", "lavfi", "-i", "sine=frequency=440:duration=1", "-f", "lavfi", "-i", "color=c=red:size=64x64:d=1",
                  "-map", "0:a", "-map", "1:v", "-frames:v", "1", "-c:a", "libmp3lame", "-c:v", "mjpeg", "-disposition:v", "attached_pic",
                  "-id3v2_version", "3", str(tmp_path / "cover.mp3")])
    v = client.post("/api/assets", files={"file": ("v.mp4", (tmp_path / "v.mp4").read_bytes(), "video/mp4")}, headers=WEB).json()
    assert v["mime"] == "video/mp4" and v["meta"]["has_video"] is True
    a = client.post("/api/assets", files={"file": ("cover.mp3", (tmp_path / "cover.mp3").read_bytes(), "audio/mpeg")}, headers=WEB).json()
    assert a["mime"] == "audio/mpeg" and a["meta"]["has_video"] is False


def test_upload_rejects_bad_types(client):
    r = client.post("/api/assets", files={"file": ("evil.exe", b"MZ....", "application/octet-stream")}, headers=WEB)
    assert r.status_code == 415
    r = client.post("/api/assets", files={"file": ("fake.wav", b"not audio at all", "audio/wav")}, headers=WEB)
    assert r.status_code == 422


def test_upload_filename_is_sanitized(client):
    a = upload_array(client, tone(0.5), 24000, "../../secret name.wav")
    assert "/" not in a["filename"] and ".." not in a["filename"].replace(".wav", "")


def test_asset_patch_and_delete(client):
    p = client.post("/api/projects", json={"name": "Audiobook"}, headers=WEB).json()
    a = upload_array(client, tone(0.5), 24000)
    r = client.patch(f"/api/assets/{a['id']}", json={"title": "Chapter 1", "project_id": p["id"]}, headers=WEB)
    assert r.json()["title"] == "Chapter 1" and r.json()["project_id"] == p["id"]
    assert client.get(f"/api/projects/{p['id']}").json()["asset_count"] == 1
    assert client.delete(f"/api/projects/{p['id']}", headers=WEB).status_code == 204
    assert client.get(f"/api/assets/{a['id']}").json()["project_id"] is None
    assert client.delete(f"/api/assets/{a['id']}", headers=WEB).status_code == 204
    assert client.get(f"/api/assets/{a['id']}").status_code == 404


# --- editing jobs (FFmpeg / NumPy) ---------------------------------------------------------

def test_edit_job_chain(client):
    a = upload_array(client, tone(3.0, 24000), 24000)
    res = run_job(client, "/api/audio/edit", {"asset_id": a["id"], "ops": [
        {"op": "trim", "start": 0.5, "end": 2.5}, {"op": "fade", "fade_in": 0.2, "fade_out": 0.2}, {"op": "speed", "factor": 2.0}]})
    out = res["asset"]
    assert abs(out["duration"] - 1.0) < 0.06
    data, sr = sf.read(io.BytesIO(client.get(out["url"]).content))
    assert abs(data[0]) < 0.01


def test_merge_with_crossfade_and_gap(client):
    a = upload_array(client, tone(1.0, 24000, 220), 24000)
    b = upload_array(client, tone(1.0, 48000, 440), 48000)
    r1 = run_job(client, "/api/audio/merge", {"asset_ids": [a["id"], b["id"]], "gap": 0.5})["asset"]
    assert r1["sample_rate"] == 48000 and abs(r1["duration"] - 2.5) < 0.02
    r2 = run_job(client, "/api/audio/merge", {"asset_ids": [a["id"], b["id"]], "crossfade": 0.5})["asset"]
    assert abs(r2["duration"] - 1.5) < 0.02


def test_convert_formats(client):
    a = upload_array(client, tone(1.0), 24000)
    for fmt in ("mp3", "flac", "ogg", "m4a"):
        out = run_job(client, "/api/audio/convert", {"asset_id": a["id"], "format": fmt, "sample_rate": 44100, "channels": 2})["asset"]
        assert out["filename"].endswith(f".{fmt}") and out["sample_rate"] == 44100


def test_job_failure_is_reported(client):
    a = upload_array(client, tone(1.0), 24000)
    r = client.post("/api/audio/edit", json={"asset_id": a["id"], "ops": [{"op": "nope"}]}, headers=WEB)
    j = wait_job(client, r.json())
    assert j["status"] == "failed" and "Unknown edit operation" in j["error"]


def test_missing_asset_returns_404(client):
    assert client.post("/api/stt", json={"asset_id": "doesnotexist"}, headers=WEB).status_code == 404


# --- agents & conversations ------------------------------------------------------------------

def test_agent_crud(client):
    a = client.post("/api/agents", json={"name": "Helper", "system_prompt": "Be brief.", "voice_id": "kokoro:af_heart"}, headers=WEB).json()
    assert a["name"] == "Helper"
    a2 = client.patch(f"/api/agents/{a['id']}", json={**a, "name": "Helper 2"}, headers=WEB).json()
    assert a2["name"] == "Helper 2"
    assert client.post("/api/agents", json={"name": "Bad", "voice_id": "nope"}, headers=WEB).status_code == 404
    assert client.delete(f"/api/agents/{a['id']}", headers=WEB).status_code == 204


def test_spa_fallback_serves_index_when_built(client):
    from echomind import config

    r = client.get("/voices")
    if (config.FRONTEND_DIST / "index.html").exists():
        assert r.status_code == 200 and "<div id=\"root\">" in r.text
    assert client.get("/api/does-not-exist").status_code == 404


def test_numpy_is_v1():
    assert np.__version__.startswith("1.")
