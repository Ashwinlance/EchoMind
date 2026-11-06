"""WebSocket endpoints: streaming TTS, near-real-time voice conversion, conversational voice agents."""
from __future__ import annotations

import asyncio
import json
import logging
import re
import threading
import time
from typing import Any

import numpy as np
from fastapi import APIRouter, WebSocket, WebSocketDisconnect
from pydantic import ValidationError

from .. import audio as A
from .. import settings_store, storage
from ..db import Agent, Conversation, iso, now, session_scope
from ..engines import llm, resources
from ..engines.kokoro_engine import LANGUAGES as KOKORO_LANGS
from ..security import ws_authorized
from ..services import tts as tts_service
from ..services.voices import get_voice, reference_paths
from .generation import TtsBody

log = logging.getLogger(__name__)
router = APIRouter()


async def _accept(ws: WebSocket) -> bool:
    if not ws_authorized(ws):
        await ws.close(code=4401, reason="Unauthorized")
        return False
    await ws.accept()
    return True


async def _send(ws: WebSocket, msg: dict[str, Any]) -> None:
    await ws.send_text(json.dumps(msg, ensure_ascii=False))


# --- streaming TTS ----------------------------------------------------------------------------

@router.websocket("/ws/tts")
async def ws_tts(ws: WebSocket) -> None:
    if not await _accept(ws):
        return
    stop = threading.Event()
    try:
        init = json.loads(await ws.receive_text())
        body = TtsBody(**init)
        voice = get_voice(body.voice_id)
        tts_service.resolve_engine(voice, body.engine, body.language)
    except (ValidationError, ValueError) as e:
        await _send(ws, {"type": "error", "message": f"Invalid request: {e}"})
        await ws.close()
        return
    except Exception as e:  # noqa: BLE001
        await _send(ws, {"type": "error", "message": getattr(e, "detail", None) or str(e)})
        await ws.close()
        return

    loop = asyncio.get_running_loop()
    q: asyncio.Queue = asyncio.Queue()
    parts: list[np.ndarray] = []

    def produce() -> None:
        try:
            for audio, i, total, text in tts_service.synthesize_stream(body.params(), cancelled=stop.is_set):
                parts.append(audio)
                loop.call_soon_threadsafe(q.put_nowait, ("chunk", audio, i, total, text))
            loop.call_soon_threadsafe(q.put_nowait, ("end",))
        except Exception as e:  # noqa: BLE001
            log.exception("streaming tts failed")
            loop.call_soon_threadsafe(q.put_nowait, ("error", getattr(e, "detail", None) or str(e)))

    await _send(ws, {"type": "start", "sample_rate": tts_service.SR})
    threading.Thread(target=produce, daemon=True, name="em-ws-tts").start()
    try:
        while True:
            item = await q.get()
            if item[0] == "chunk":
                _, audio, i, total, text = item
                await _send(ws, {"type": "progress", "index": i, "total": total, "text": text})
                await ws.send_bytes(A.pcm16_bytes(audio))
            elif item[0] == "error":
                await _send(ws, {"type": "error", "message": item[1]})
                break
            else:
                full = np.concatenate(parts) if parts else np.zeros(0, dtype=np.float32)
                meta = {"voice_id": voice.id, "voice_name": voice.name, "engine": tts_service.resolve_engine(voice, body.engine, body.language),
                        "language": body.language, "text": body.text[:2000], "streamed": True}
                title = " ".join(body.text.split())[:70]
                asset = await asyncio.to_thread(storage.save_array, full, tts_service.SR, kind="tts", title=body.title or title, project_id=body.project_id, meta=meta)
                await _send(ws, {"type": "done", "asset": asset})
                break
    except WebSocketDisconnect:
        pass
    finally:
        stop.set()
        try:
            await ws.close()
        except Exception:
            pass


# --- near-real-time voice conversion ---------------------------------------------------------------

@router.websocket("/ws/vc")
async def ws_vc(ws: WebSocket) -> None:
    if not await _accept(ws):
        return
    try:
        init = json.loads(await ws.receive_text())
        voice = get_voice(str(init["voice_id"]))
        in_sr = int(init.get("sample_rate", 16000))
        chunk_s = float(min(4.0, max(0.5, init.get("chunk_seconds", 2.0))))
    except Exception as e:  # noqa: BLE001
        await _send(ws, {"type": "error", "message": f"Invalid request: {getattr(e, 'detail', e)}"})
        await ws.close()
        return

    await _send(ws, {"type": "status", "message": "Loading voice conversion model…"})
    try:
        ref, _ = await asyncio.to_thread(reference_paths, voice)

        def warm() -> None:
            with resources.use("chatterbox-vc") as e:
                e.set_target(ref)
        await asyncio.to_thread(warm)
    except Exception as e:  # noqa: BLE001
        await _send(ws, {"type": "error", "message": getattr(e, "detail", None) or str(e)})
        await ws.close()
        return

    await _send(ws, {"type": "start", "sample_rate": 24000})
    pending: asyncio.Queue = asyncio.Queue()
    stats = {"chunks": 0, "latency": 0.0, "rtf": 0.0, "dropped": 0}
    buf = np.zeros(0, dtype=np.float32)
    need = int(chunk_s * 16000)

    async def worker() -> None:
        while True:
            item = await pending.get()
            if item is None:
                return
            audio16, t_ready = item
            if pending.qsize() > 2:  # falling behind: skip stale audio to keep latency bounded
                stats["dropped"] += 1
                continue
            t0 = time.perf_counter()

            def convert(a=audio16) -> np.ndarray:  # noqa: ANN001
                with resources.use("chatterbox-vc") as e:
                    e.set_target(ref)
                    return e.convert_array(a)
            out = await asyncio.to_thread(convert)
            took = time.perf_counter() - t0
            stats["chunks"] += 1
            stats["rtf"] = took / (len(audio16) / 16000)
            stats["latency"] = chunk_s + (time.perf_counter() - t_ready)
            await ws.send_bytes(A.pcm16_bytes(A.fade_edges(out, 24000, 10)))
            await _send(ws, {"type": "stats", **stats})

    task = asyncio.create_task(worker())
    try:
        while True:
            msg = await ws.receive()
            if msg["type"] == "websocket.disconnect":
                break
            if msg.get("bytes"):
                pcm = np.frombuffer(msg["bytes"], dtype="<i2").astype(np.float32) / 32768.0
                if in_sr != 16000:
                    pcm = A.resample(pcm, in_sr, 16000)
                buf = np.concatenate([buf, pcm])
                while len(buf) >= need:
                    chunk, buf = buf[:need], buf[need:]
                    if np.sqrt(np.mean(chunk ** 2)) < 0.004:  # silence: pass through as silence, skip the model
                        await ws.send_bytes(A.pcm16_bytes(np.zeros(int(len(chunk) * 1.5), dtype=np.float32)))
                        continue
                    await pending.put((chunk, time.perf_counter()))
            elif msg.get("text") and json.loads(msg["text"]).get("type") == "stop":
                break
    except WebSocketDisconnect:
        pass
    finally:
        await pending.put(None)
        task.cancel()
        try:
            await ws.close()
        except Exception:
            pass


# --- conversational agents --------------------------------------------------------------------

_SENTENCE_END = re.compile(r"([.!?…।。！？])(\s+|$)")


class AgentSession:
    def __init__(self, ws: WebSocket, agent: Agent) -> None:
        self.ws = ws
        self.agent = agent
        self.voice = get_voice(agent.voice_id) if agent.voice_id else get_voice("kokoro:af_heart")
        lang = agent.language or "en"
        if self.voice.kind == "preset" and lang in KOKORO_LANGS:
            self.tts_engine = "kokoro"
        else:
            self.tts_engine = "chatterbox-turbo" if lang == "en" else "chatterbox-multilingual"
        size = settings_store.get("whisper_default_model")
        self.stt_engine = f"whisper-{size if size in ('tiny', 'base', 'small') else 'small'}"
        self.model = agent.llm_model or llm.default_model()
        self.history: list[dict[str, str]] = [{"role": "system", "content": agent.system_prompt or "You are a helpful voice assistant. Keep replies short."}]
        self.audio = bytearray()
        self.turn: asyncio.Task | None = None
        self.stop_tts = threading.Event()
        self.partial = ""
        self.conversation_id: str | None = None
        self.ref = None

    # persistence
    def save(self, role: str, content: str) -> None:
        with session_scope() as s:
            if not self.conversation_id:
                c = Conversation(agent_id=self.agent.id, title=content[:80] if role == "user" else f"Conversation with {self.agent.name}", messages=[])
                s.add(c)
                s.flush()
                self.conversation_id = c.id
            c = s.get(Conversation, self.conversation_id)
            msgs = list(c.messages or [])
            msgs.append({"role": role, "content": content, "at": iso(now())})
            if role == "user" and len([m for m in msgs if m["role"] == "user"]) == 1:
                c.title = content[:80]
            c.messages = msgs

    # speech — every turn owns its stop event, so audio from an interrupted turn is never sent later
    def speak_blocking(self, text: str, stop: threading.Event) -> np.ndarray:
        if stop.is_set():
            return np.zeros(0, dtype=np.float32)
        lang = self.agent.language or "en"
        with resources.use(self.tts_engine) as e:
            if self.tts_engine == "kokoro":
                return e.synthesize(text, self.voice.settings["kokoro_voice"], lang, 1.0)
            if self.ref is None:
                self.ref = reference_paths(self.voice)
            e.prepare(self.ref[0], self.ref[1], voice_id=self.voice.id)
            return e.generate(text, language=lang, exaggeration=0.5, cfg_weight=0.5, temperature=0.8)

    async def speak(self, text: str, stop: threading.Event) -> None:
        text = text.strip()
        if not text or stop.is_set():
            return
        audio = await asyncio.to_thread(self.speak_blocking, text, stop)
        if len(audio) and not stop.is_set():
            await self.ws.send_bytes(A.pcm16_bytes(np.concatenate([audio, A.silence(0.12, 24000)])))

    async def transcribe(self, pcm: bytes, sr: int) -> str:
        audio = np.frombuffer(pcm, dtype="<i2").astype(np.float32) / 32768.0
        if sr != 16000:
            audio = A.resample(audio, sr, 16000)

        def run() -> str:
            with resources.use(self.stt_engine) as w:
                lang = self.agent.language if self.agent.language else None
                return w.transcribe(audio, language=lang, word_timestamps=False, vad=True)["text"]
        return (await asyncio.to_thread(run)).strip()

    async def respond(self, user_text: str) -> None:
        stop = self.stop_tts  # this turn's event (created in run_turn)
        self.partial = ""
        await _send(self.ws, {"type": "user_transcript", "text": user_text})
        self.history.append({"role": "user", "content": user_text})
        await asyncio.to_thread(self.save, "user", user_text)
        pending = ""
        speak_q: asyncio.Queue = asyncio.Queue()

        async def speaker() -> None:
            while (s := await speak_q.get()) is not None:
                await self.speak(s, stop)

        sp = asyncio.create_task(speaker())
        try:
            async for piece in llm.chat_stream(self.history[-20:], self.model, self.agent.temperature):
                self.partial += piece
                pending += piece
                await _send(self.ws, {"type": "assistant_delta", "text": piece})
                # emit complete sentences to TTS as soon as they appear
                while (m := _SENTENCE_END.search(pending)) and m.end() >= 12:
                    sentence, pending = pending[: m.end()], pending[m.end():]
                    await speak_q.put(_clean_for_speech(sentence))
            if pending.strip():
                await speak_q.put(_clean_for_speech(pending))
            await speak_q.put(None)
            await sp
        except asyncio.CancelledError:
            stop.set()
            sp.cancel()
            raise
        finally:
            text = self.partial.strip()
            if text:
                self.history.append({"role": "assistant", "content": text})
                await asyncio.to_thread(self.save, "assistant", text)
            try:
                await _send(self.ws, {"type": "assistant_done", "text": text, "interrupted": stop.is_set()})
            except Exception:
                pass

    async def greet(self) -> None:
        msg = (self.agent.first_message or "").strip()
        if not msg:
            return
        stop = self.stop_tts
        self.partial = msg
        await _send(self.ws, {"type": "assistant_delta", "text": msg})
        self.history.append({"role": "assistant", "content": msg})
        await asyncio.to_thread(self.save, "assistant", msg)
        try:
            await self.speak(msg, stop)
        except asyncio.CancelledError:
            stop.set()
            raise
        finally:
            # always finalize, even when the user barges in, so the client keeps the greeting
            try:
                await _send(self.ws, {"type": "assistant_done", "text": msg, "interrupted": stop.is_set()})
            except Exception:
                pass

    def interrupt(self) -> None:
        self.stop_tts.set()
        if self.turn and not self.turn.done():
            self.turn.cancel()

    async def run_turn(self, coro) -> None:  # noqa: ANN001
        self.interrupt()
        self.stop_tts = threading.Event()  # fresh event for the new turn; the old one stays set

        async def wrapped() -> None:
            try:
                await coro
            except asyncio.CancelledError:
                pass
            except Exception as e:  # noqa: BLE001
                log.exception("agent turn failed")
                await _send(self.ws, {"type": "error", "message": getattr(e, "detail", None) or str(e)})
        self.turn = asyncio.create_task(wrapped())


def _clean_for_speech(text: str) -> str:
    text = re.sub(r"[*_`#>]+", "", text)
    text = re.sub(r"\[(.*?)\]\(.*?\)", r"\1", text)
    return text.strip()


@router.websocket("/ws/agents/{agent_id}")
async def ws_agent(ws: WebSocket, agent_id: str) -> None:
    if not await _accept(ws):
        return
    with session_scope() as s:
        agent = s.get(Agent, agent_id)
        if agent:
            s.expunge(agent)
    if not agent:
        await _send(ws, {"type": "error", "message": "Agent not found"})
        await ws.close()
        return
    try:
        sess = AgentSession(ws, agent)
    except Exception as e:  # noqa: BLE001
        await _send(ws, {"type": "error", "message": getattr(e, "detail", None) or str(e)})
        await ws.close()
        return
    ok, models = llm.list_models()
    if not ok or not sess.model:
        await _send(ws, {"type": "error", "message": "No local LLM available. Start Ollama and pull a model (e.g. `ollama pull gemma3:4b`)."})
        await ws.close()
        return
    llm.active_agent_sessions += 1
    try:
        await ws.receive_text()  # {"type":"start"}
        await _send(ws, {"type": "start", "sample_rate": 24000})
        await _send(ws, {"type": "status", "message": "Loading speech models…"})
        await asyncio.to_thread(lambda: resources.acquire(sess.stt_engine))
        await _send(ws, {"type": "ready"})
        await sess.run_turn(sess.greet())
        while True:
            msg = await ws.receive()
            if msg["type"] == "websocket.disconnect":
                break
            if msg.get("bytes"):
                sess.audio.extend(msg["bytes"])
                continue
            data = json.loads(msg.get("text") or "{}")
            kind = data.get("type")
            if kind == "interrupt":
                sess.interrupt()
            elif kind == "end_of_utterance":
                pcm, sess.audio = bytes(sess.audio), bytearray()
                sr = int(data.get("sample_rate", 16000))

                async def handle(pcm=pcm, sr=sr) -> None:  # noqa: ANN001
                    text = await sess.transcribe(pcm, sr)
                    if not text or len(text) < 2:
                        await _send(ws, {"type": "ready"})
                        return
                    await sess.respond(text)
                await sess.run_turn(handle())
            elif kind == "text" and str(data.get("text", "")).strip():
                await sess.run_turn(sess.respond(str(data["text"]).strip()))
    except WebSocketDisconnect:
        pass
    finally:
        llm.active_agent_sessions -= 1
        sess.interrupt()
        try:
            await ws.close()
        except Exception:
            pass
