"""Real AI inference tests. Run with:  pytest -m models  (needs downloaded weights; uses the GPU if present).

Each test checks functional correctness, not just that something ran:
  * TTS output is transcribed back with Whisper and compared with the input text.
  * Consent verification must reject a consent recording spoken by a different voice.
  * Voice conversion output must be closer (speaker embedding) to the target than to the source.
  * Diarization must find two speakers in a two-voice conversation.
"""
from __future__ import annotations

import difflib
import io
import json
import re

import numpy as np
import pytest
import soundfile as sf

from .conftest import WEB, run_job, upload_array, wait_job

pytestmark = pytest.mark.models

SENTENCE = "The quick brown fox jumps over the lazy dog near the river bank."


def norm(t: str) -> str:
    return " ".join(re.findall(r"[a-z']+", t.lower()))


def similar(a: str, b: str) -> float:
    return difflib.SequenceMatcher(None, norm(a), norm(b)).ratio()


def fetch_audio(client, asset, sr=None):
    data, file_sr = sf.read(io.BytesIO(client.get(asset["url"]).content), dtype="float32")
    if data.ndim == 2:
        data = data.mean(axis=1)
    if sr and sr != file_sr:
        import librosa

        data = librosa.resample(data, orig_sr=file_sr, target_sr=sr)
    return data


def transcribe(client, asset, language=None):
    return run_job(client, "/api/stt", {"asset_id": asset["id"], "model_size": "small", "language": language, "word_timestamps": False})


def tts(client, text, voice, **kw):
    return run_job(client, "/api/tts", {"text": text, "voice_id": voice, **kw})["asset"]


def embed(audio16):
    from echomind.engines import resources

    with resources.use("ecapa") as e:
        return e.embed(audio16)[0]


# --- text to speech --------------------------------------------------------------------------

def test_kokoro_tts_roundtrip(client):
    a = tts(client, SENTENCE, "kokoro:am_michael")
    assert 2.0 < a["duration"] < 10
    tr = transcribe(client, a)
    assert tr["language"] == "en"
    assert similar(tr["text"], SENTENCE) > 0.85, tr["text"]


def test_kokoro_hindi(client):
    a = tts(client, "नमस्ते, आज मौसम बहुत अच्छा है।", "kokoro:hf_alpha", language="hi")
    tr = transcribe(client, a)
    assert tr["language"] == "hi", tr


def test_kokoro_speed_control_changes_duration(client):
    slow = tts(client, SENTENCE, "kokoro:af_heart", speed=0.8)
    fast = tts(client, SENTENCE, "kokoro:af_heart", speed=1.4)
    assert slow["duration"] > fast["duration"] * 1.4


def test_chatterbox_with_preset_reference_and_emotion(client):
    a = tts(client, SENTENCE, "kokoro:bf_emma", engine="chatterbox", exaggeration=0.9, cfg_weight=0.4, seed=7)
    assert a["meta"]["engine"] == "chatterbox"
    tr = transcribe(client, a)
    assert similar(tr["text"], SENTENCE) > 0.8, tr["text"]
    v = client.get("/api/voices/kokoro:bf_emma").json()
    assert v["preview_asset_id"], "a reference clip should have been generated for the preset"


def test_chatterbox_turbo_with_cloned_voice_and_tags(client):
    a = tts(client, "Well [laugh] that was unexpected. The quick brown fox jumps over the lazy dog.", "kokoro:am_puck", engine="chatterbox-turbo", seed=3)
    assert a["meta"]["engine"] == "chatterbox-turbo"
    tr = transcribe(client, a)
    assert similar(tr["text"], "Well that was unexpected. The quick brown fox jumps over the lazy dog.") > 0.75, tr["text"]
    assert "laugh" not in tr["text"].lower(), "the tag must be performed, not read aloud"


def test_tts_ws_streaming(client):
    with client.websocket_connect("/ws/tts", headers={"Origin": "http://127.0.0.1:5173"}) as ws:
        ws.send_text(json.dumps({"text": "First sentence streams early. Then a second one follows.", "voice_id": "kokoro:af_heart"}))
        start = json.loads(ws.receive_text())
        assert start["type"] == "start" and start["sample_rate"] == 24000
        audio_bytes, done = 0, None
        while done is None:
            m = ws.receive()
            if m.get("bytes"):
                audio_bytes += len(m["bytes"])
            elif m.get("text"):
                e = json.loads(m["text"])
                if e["type"] == "done":
                    done = e
                assert e["type"] != "error", e
        assert audio_bytes > 24000 * 2 and done["asset"]["duration"] > 2


def test_ws_rejects_foreign_origin(client):
    from starlette.websockets import WebSocketDisconnect

    with pytest.raises(WebSocketDisconnect):
        with client.websocket_connect("/ws/tts", headers={"Origin": "https://evil.example"}) as ws:
            ws.receive_text()


def test_http_streaming_wav(client):
    with client.stream("POST", "/api/tts/stream", json={"text": SENTENCE, "voice_id": "kokoro:af_heart"}, headers=WEB) as r:
        assert r.status_code == 200
        body = b"".join(r.iter_bytes())
    assert body[:4] == b"RIFF" and len(body) > 24000 * 2 * 2


def test_progress_and_cancellation(client):
    """A long generation reports increasing progress and stops when cancelled, without saving output."""
    import time

    before = {a["id"] for a in client.get("/api/assets?origin=generated&kind=tts&limit=1000").json()}
    text = " ".join(f"This is sentence number {i} of a long script that will be cancelled." for i in range(60))
    j = client.post("/api/tts", json={"text": text, "voice_id": "kokoro:af_heart", "split": "sentence"}, headers=WEB).json()
    seen = []
    for _ in range(600):
        s = client.get(f"/api/jobs/{j['id']}").json()
        if s["status"] == "running" and s["progress"] > 0:
            seen.append(s["progress"])
        if len(seen) >= 3 and seen[-1] > seen[0]:
            break
        time.sleep(0.2)
    assert len(seen) >= 3 and seen[-1] > seen[0], f"progress did not advance: {seen}"
    assert client.post(f"/api/jobs/{j['id']}/cancel", headers=WEB).status_code == 200
    final = wait_job(client, j, timeout=120)
    assert final["status"] == "cancelled", final
    after = {a["id"] for a in client.get("/api/assets?origin=generated&kind=tts&limit=1000").json()}
    assert after == before, "a cancelled job must not save an output file"


def test_validation_errors_are_clear(client):
    r = client.post("/api/tts", json={"text": "hi", "voice_id": "nope"}, headers=WEB)
    assert r.status_code == 404 and "not found" in r.json()["detail"]
    r = client.post("/api/tts", json={"text": "hi", "voice_id": "kokoro:af_heart", "engine": "kokoro", "language": "de"}, headers=WEB)
    assert r.status_code == 422 and "Kokoro does not support" in r.json()["detail"]
    r = client.post("/api/tts", json={"text": "hi", "voice_id": "kokoro:af_heart", "speed": 5}, headers=WEB)
    assert r.status_code == 422
    r = client.post("/api/dubbing/analyze", json={"asset_id": "x", "target_language": "xx"}, headers=WEB)
    assert r.status_code == 404


def test_batch_generation(client):
    res = run_job(client, "/api/tts/batch", {"voice_id": "kokoro:af_sky", "items": [{"text": "One."}, {"text": "Two."}, {"text": "Three."}]})
    assert len(res["assets"]) == 3


# --- cloning & consent ----------------------------------------------------------------------

def _clone_form(name, speaker, statement, mode="instant"):
    return {"name": name, "language": "en", "mode": mode, "speaker_name": speaker, "relationship": "self",
            "statement": statement, "attested": "true"}


def _wav_bytes(client, asset):
    return client.get(asset["url"]).content


def test_clone_requires_matching_consent_speaker(client):
    speaker = "Michael Stone"
    statement = f"I, {speaker}, confirm that this is my voice and I consent to EchoMind creating a synthetic copy of it for my personal use."
    sample = tts(client, "I enjoy long walks in the countryside, reading history books, and cooking dinner for my friends on weekends. "
                         "Every morning I make a strong cup of coffee and plan the day ahead.", "kokoro:am_michael")
    good_consent = tts(client, statement, "kokoro:am_michael")
    wrong_consent = tts(client, statement, "kokoro:af_bella")

    files = [("samples", ("s.wav", _wav_bytes(client, sample), "audio/wav")), ("consent_recording", ("c.wav", _wav_bytes(client, wrong_consent), "audio/wav"))]
    r = client.post("/api/voices/clone", data=_clone_form("Impostor", speaker, statement), files=files, headers=WEB)
    j = wait_job(client, r.json())
    assert j["status"] == "failed" and "does not match the voice samples" in j["error"], j

    files = [("samples", ("s.wav", _wav_bytes(client, sample), "audio/wav")), ("consent_recording", ("c.wav", _wav_bytes(client, good_consent), "audio/wav"))]
    r = client.post("/api/voices/clone", data=_clone_form("My Clone", speaker, statement), files=files, headers=WEB)
    j = wait_job(client, r.json())
    assert j["status"] == "succeeded", j["error"]
    voice = j["result"]["voice"]
    assert voice["consent"]["verification"]["speaker_similarity"] > 0.35

    out = tts(client, SENTENCE, voice["id"])
    tr = transcribe(client, out)
    assert similar(tr["text"], SENTENCE) > 0.8
    # cloned output should sound like the sample speaker
    e_out, e_ref = embed(fetch_audio(client, out, 16000)), embed(fetch_audio(client, sample, 16000))
    e_other = embed(fetch_audio(client, wrong_consent, 16000))
    assert float(e_out @ e_ref) > float(e_out @ e_other)
    test_clone_requires_matching_consent_speaker.voice_id = voice["id"]


def test_professional_clone_multi_sample(client):
    speaker = "George Wright"
    statement = f"I, {speaker}, confirm that this is my voice and I consent to EchoMind creating a synthetic copy of it for my personal use."
    texts = ["Yesterday I walked through the old market and bought fresh bread, cheese and a bag of ripe apples.",
             "The train to the coast was late again, so I read a few chapters of my book on the platform.",
             "In the evening we cooked a big pot of soup and talked about our plans for the summer holidays."]
    samples = [tts(client, t, "kokoro:bm_george") for t in texts]
    consent = tts(client, statement, "kokoro:bm_george")
    files = [("samples", (f"s{i}.wav", _wav_bytes(client, s), "audio/wav")) for i, s in enumerate(samples)]
    files.append(("consent_recording", ("c.wav", _wav_bytes(client, consent), "audio/wav")))
    j = wait_job(client, client.post("/api/voices/clone", data=_clone_form("George Pro", speaker, statement, "professional"), files=files, headers=WEB).json())
    assert j["status"] == "succeeded", j["error"]
    v = j["result"]["voice"]
    assert v["kind"] == "professional" and len(v["sample_asset_ids"]) == 3
    assert len(j["result"]["preparation"]["samples"]) == 3
    out = tts(client, SENTENCE, v["id"])
    e_out = embed(fetch_audio(client, out, 16000))
    e_ref = embed(fetch_audio(client, samples[0], 16000))
    e_other = embed(fetch_audio(client, tts(client, SENTENCE, "kokoro:af_bella"), 16000))
    assert float(e_out @ e_ref) > float(e_out @ e_other)
    # professional mode needs at least 3 samples
    files = [("samples", ("s.wav", _wav_bytes(client, samples[0]), "audio/wav")), ("consent_recording", ("c.wav", _wav_bytes(client, consent), "audio/wav"))]
    j = wait_job(client, client.post("/api/voices/clone", data=_clone_form("Too few", speaker, statement, "professional"), files=files, headers=WEB).json())
    assert j["status"] == "failed" and "at least 3 samples" in j["error"]


def test_consent_statement_must_match(client):
    speaker = "Ana Gomez"
    statement = f"I, {speaker}, confirm that this is my voice and I consent to EchoMind creating a synthetic copy of it for my personal use."
    sample = tts(client, "This is a sample of my natural speaking voice, recorded in a quiet room for testing.", "kokoro:af_sarah")
    unrelated = tts(client, "Bananas are yellow and the sky is blue on a sunny afternoon.", "kokoro:af_sarah")
    files = [("samples", ("s.wav", _wav_bytes(client, sample), "audio/wav")), ("consent_recording", ("c.wav", _wav_bytes(client, unrelated), "audio/wav"))]
    j = wait_job(client, client.post("/api/voices/clone", data=_clone_form("X", speaker, statement), files=files, headers=WEB).json())
    assert j["status"] == "failed" and "consent statement" in j["error"]


# --- speech to text / diarization ----------------------------------------------------------------

def test_stt_exports_and_word_timestamps(client):
    a = tts(client, "Hello world. This transcript should have timestamps.", "kokoro:af_heart")
    res = run_job(client, "/api/stt", {"asset_id": a["id"], "model_size": "small", "word_timestamps": True})
    assert res["segments"] and res["segments"][0]["words"]
    srt = client.get(res["exports"]["srt"]["url"]).text
    assert "-->" in srt
    assert client.get(res["exports"]["vtt"]["url"]).text.startswith("WEBVTT")


def test_diarization_finds_two_speakers(client):
    lines = [("kokoro:am_michael", "Good morning. Did you finish the quarterly report yesterday afternoon?"),
             ("kokoro:af_bella", "Yes, I sent it to the whole team last night, along with the charts."),
             ("kokoro:am_michael", "Great work. Let's review the numbers together after lunch today."),
             ("kokoro:af_bella", "Sounds perfect. I will book the small meeting room for two o'clock.")]
    parts = []
    for voice, text in lines:
        parts += [fetch_audio(client, tts(client, text, voice), 16000), np.zeros(8000, np.float32)]
    conv = upload_array(client, np.concatenate(parts), 16000, "conversation.wav")
    d = run_job(client, "/api/diarize", {"asset_id": conv["id"]})
    assert len(d["speakers"]) == 2, d["speakers"]
    labels = [s["speaker"] for s in d["segments"]]
    assert labels[0] != labels[-1] or len(set(labels)) == 2
    tr = run_job(client, "/api/stt", {"asset_id": conv["id"], "model_size": "small", "diarize": True})
    assert len(set(s["speaker"] for s in tr["segments"])) == 2


# --- voice conversion ------------------------------------------------------------------------------

def test_voice_conversion_moves_toward_target(client):
    src = tts(client, "I am reading this sentence so that my voice can be converted into another person's voice.", "kokoro:am_adam")
    res = run_job(client, "/api/vc", {"source_asset_id": src["id"], "voice_id": "kokoro:af_nicole"})
    out = res["asset"]
    assert abs(out["duration"] - src["duration"]) < 1.0
    target_ref = client.get("/api/voices/kokoro:af_nicole").json()["preview_asset_id"]
    e_out = embed(fetch_audio(client, out, 16000))
    e_src = embed(fetch_audio(client, src, 16000))
    e_tgt = embed(fetch_audio(client, client.get(f"/api/assets/{target_ref}").json(), 16000))
    assert float(e_out @ e_tgt) > float(e_out @ e_src)
    tr = transcribe(client, out)
    assert similar(tr["text"], "I am reading this sentence so that my voice can be converted into another person's voice.") > 0.7


def test_realtime_vc_websocket(client):
    speech = fetch_audio(client, tts(client, "Testing the live voice changer with a few seconds of speech.", "kokoro:am_puck"), 16000)
    pcm = (np.clip(speech, -1, 1) * 32767).astype("<i2").tobytes()
    with client.websocket_connect("/ws/vc", headers={"Origin": "http://127.0.0.1:5173"}) as ws:
        ws.send_text(json.dumps({"voice_id": "kokoro:af_heart", "sample_rate": 16000, "chunk_seconds": 1.5}))
        got, stats = 0, None
        sent = False
        while stats is None or got < 24000:
            m = ws.receive()
            if m.get("text"):
                e = json.loads(m["text"])
                assert e["type"] != "error", e
                if e["type"] == "start" and not sent:
                    for i in range(0, len(pcm), 3200):
                        ws.send_bytes(pcm[i:i + 3200])
                    sent = True
                if e["type"] == "stats":
                    stats = e
            elif m.get("bytes"):
                got += len(m["bytes"]) // 2
        ws.send_text(json.dumps({"type": "stop"}))
    assert stats["chunks"] >= 1


# --- isolation / enhancement ----------------------------------------------------------------------

def _snr(clean, test):
    n = min(len(clean), len(test))
    clean, test = clean[:n], test[:n]
    a = np.dot(test, clean) / (np.dot(clean, clean) + 1e-9)
    noise = test - a * clean
    return 10 * np.log10(np.sum((a * clean) ** 2) / (np.sum(noise ** 2) + 1e-9))


def test_isolation_separates_voice_from_music(client):
    speech = fetch_audio(client, tts(client, SENTENCE + " " + SENTENCE, "kokoro:am_michael"), 44100)
    t = np.arange(len(speech)) / 44100
    music = 0.15 * (np.sin(2 * np.pi * 110 * t) + np.sin(2 * np.pi * 164.8 * t) + np.sin(2 * np.pi * 220 * t)) * (1 + np.sign(np.sin(2 * np.pi * 2 * t))) / 2
    mix = (speech + music).astype(np.float32)
    a = upload_array(client, mix, 44100, "mix.wav")
    res = run_job(client, "/api/audio/isolate", {"asset_id": a["id"]})
    vocals = fetch_audio(client, res["assets"][0], 44100)
    assert _snr(speech, vocals) > _snr(speech, mix) + 6


def test_enhancement_removes_noise(client):
    speech = fetch_audio(client, tts(client, SENTENCE, "kokoro:af_sarah"), 24000)
    rng = np.random.default_rng(0)
    noisy = (speech + 0.05 * rng.standard_normal(len(speech))).astype(np.float32)
    a = upload_array(client, noisy, 24000, "noisy.wav")
    res = run_job(client, "/api/audio/enhance", {"asset_id": a["id"], "normalize": False, "highpass": False, "denoise_strength": 0.9})
    out = fetch_audio(client, res["asset"], 24000)
    assert _snr(speech, out) > _snr(speech, noisy) + 3


# --- multilingual / sfx / llm-powered features ----------------------------------------------------------

def test_chatterbox_multilingual_hindi(client):
    a = tts(client, "नमस्ते, यह एक बहुभाषी आवाज़ का परीक्षण है।", "kokoro:am_michael", language="hi", engine="chatterbox-multilingual")
    assert a["meta"]["engine"] == "chatterbox-multilingual"
    tr = transcribe(client, a)
    assert tr["language"] == "hi", tr["language"]


def test_sound_effects_generation(client):
    res = run_job(client, "/api/sfx", {"prompt": "Heavy rain falling on a tin roof", "duration": 3, "steps": 25, "variants": 1, "seed": 1})
    a = res["assets"][0]
    audio = fetch_audio(client, a)
    assert 2.5 < a["duration"] < 3.5 and np.sqrt(np.mean(audio ** 2)) > 0.01
    # semantic check: CLAP must rate the clip closer to its prompt than to unrelated sounds
    from echomind import storage
    from echomind.engines import resources

    with resources.use("audioldm2") as e:
        scores = e.clap_scores(storage.asset_path(a["id"]), ["heavy rain falling on a tin roof", "a man giving a speech", "a piano melody"])
    assert scores[0] == max(scores), scores


def _ollama_ready(client):
    s = client.get("/api/llm/models").json()
    return s["available"] and s["default"]


def test_dubbing_end_to_end(client):
    if not _ollama_ready(client):
        pytest.skip("Ollama with a chat model is required")
    speech = fetch_audio(client, tts(client, "Good morning everyone. Welcome to the weekly meeting.", "kokoro:am_michael"), 24000)
    a = upload_array(client, np.concatenate([np.zeros(12000, np.float32), speech, np.zeros(12000, np.float32)]), 24000, "meeting.wav")
    an = run_job(client, "/api/dubbing/analyze", {"asset_id": a["id"], "target_language": "es", "diarize": False})
    assert an["source_language"] == "en" and an["segments"][0]["translation"]
    out = run_job(client, "/api/dubbing/render", {"asset_id": a["id"], "target_language": "es", "segments": an["segments"],
                                                  "voice_assignments": {"SPEAKER_1": "kokoro:af_heart"}, "keep_background": False})
    tr = transcribe(client, out["audio_asset"])
    assert tr["language"] == "es", tr
    assert "-->" in client.get(out["srt_asset"]["url"]).text


def _make_video(client, text: str) -> dict:
    """Build a real MP4 (test pattern + speech + quiet music bed) with FFmpeg and upload it."""
    import tempfile
    from pathlib import Path

    from echomind import audio as A

    speech = fetch_audio(client, tts(client, text, "kokoro:am_michael"), 24000)
    t = np.arange(len(speech) + 24000) / 24000
    music = (0.04 * np.sin(2 * np.pi * 196 * t)).astype(np.float32)
    mix = music.copy()
    mix[12000:12000 + len(speech)] += speech
    d = Path(tempfile.mkdtemp())
    A.save_wav(d / "a.wav", mix, 24000)
    dur = len(mix) / 24000
    A.run_ffmpeg(["-y", "-f", "lavfi", "-i", f"testsrc=size=320x240:rate=15:duration={dur:.2f}", "-i", str(d / "a.wav"),
                  "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", str(d / "v.mp4")])
    r = client.post("/api/assets", files={"file": ("clip.mp4", (d / "v.mp4").read_bytes(), "video/mp4")}, headers=WEB)
    assert r.status_code == 201, r.text
    v = r.json()
    assert v["mime"] == "video/mp4" and v["meta"]["has_video"]
    return v


def test_video_translation_one_click(client):
    if not _ollama_ready(client):
        pytest.skip("Ollama with a chat model is required")
    from echomind import audio as A

    v = _make_video(client, "Hello and welcome to our cooking show. Today we are making fresh pasta.")
    burn = A.supports_subtitle_burn()
    res = run_job(client, "/api/dubbing/auto", {"asset_id": v["id"], "target_language": "fr", "voice_id": None,
                                                "keep_background": True, "burn_subtitles": burn})
    out = res["video_asset"]
    assert out and out["mime"] == "video/mp4"
    info = A.probe(client.app and __import__("echomind.storage", fromlist=["asset_path"]).asset_path(out["id"]))
    assert info["has_video"] and info["has_audio"] and abs(info["duration"] - v["duration"]) < 1.0
    tr = transcribe(client, res["audio_asset"])
    assert tr["language"] == "fr", tr
    assert res["segments"][0]["speaker"] == "SPEAKER_1"


def test_subtitles_translated_and_burned(client):
    if not _ollama_ready(client):
        pytest.skip("Ollama with a chat model is required")
    from echomind import audio as A

    v = _make_video(client, "The museum opens at nine in the morning and closes at six in the evening.")
    burn = A.supports_subtitle_burn()
    res = run_job(client, "/api/subtitles", {"asset_id": v["id"], "translate_to": "es", "burn_in": burn, "max_chars": 42})
    srt = client.get(res["exports"]["srt"]["url"]).text
    assert "-->" in srt and res["language"] == "es"
    assert any(w in srt.lower() for w in ("museo", "mañana", "nueve", "seis")), srt
    if burn:
        assert res["video_asset"]["mime"] == "video/mp4"


def test_agent_websocket_text_turn(client):
    if not _ollama_ready(client):
        pytest.skip("Ollama with a chat model is required")
    agent = client.post("/api/agents", json={"name": "Tester", "system_prompt": "Reply in one short sentence.", "first_message": "",
                                             "voice_id": "kokoro:af_heart"}, headers=WEB).json()
    with client.websocket_connect(f"/ws/agents/{agent['id']}", headers={"Origin": "http://127.0.0.1:5173"}) as ws:
        ws.send_text(json.dumps({"type": "start"}))
        audio, done = 0, None
        while True:
            m = ws.receive()
            if m.get("text"):
                e = json.loads(m["text"])
                assert e["type"] != "error", e
                if e["type"] == "ready" and audio == 0 and done is None:
                    ws.send_text(json.dumps({"type": "text", "text": "What is two plus two?"}))
                if e["type"] == "assistant_done":
                    done = e
                    break
            elif m.get("bytes"):
                audio += len(m["bytes"])
    assert done["text"] and audio > 24000
    convs = client.get(f"/api/conversations?agent_id={agent['id']}").json()
    assert convs and len(convs[0]["messages"]) >= 2
