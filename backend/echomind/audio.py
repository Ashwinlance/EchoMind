"""Audio I/O and DSP helpers built on FFmpeg, NumPy and SoundFile."""
from __future__ import annotations

import logging
import os
import re
import shutil
import subprocess
from functools import lru_cache
from pathlib import Path

import numpy as np
import soundfile as sf

from .config import BIN_DIR

log = logging.getLogger(__name__)

_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


@lru_cache(maxsize=1)
def ffmpeg_exe() -> str | None:
    """Locate ffmpeg: system PATH first, then the imageio-ffmpeg bundled binary.

    The bundled binary has a versioned filename, so it is copied to data/bin/ffmpeg(.exe)
    and that directory is put on PATH for libraries that shell out to `ffmpeg`.
    """
    found = shutil.which("ffmpeg")
    if found:
        return found
    try:
        import imageio_ffmpeg

        src = Path(imageio_ffmpeg.get_ffmpeg_exe())
    except Exception:  # pragma: no cover - only when the package is missing
        return None
    dst = BIN_DIR / ("ffmpeg.exe" if os.name == "nt" else "ffmpeg")
    if not dst.exists() or dst.stat().st_size != src.stat().st_size:
        shutil.copy2(src, dst)
    os.environ["PATH"] = str(BIN_DIR) + os.pathsep + os.environ.get("PATH", "")
    return str(dst)


def has_ffmpeg() -> bool:
    return ffmpeg_exe() is not None


class FFmpegError(RuntimeError):
    pass


def run_ffmpeg(args: list[str], *, input_bytes: bytes | None = None, timeout: float | None = 3600) -> bytes:
    exe = ffmpeg_exe()
    if not exe:
        raise FFmpegError("FFmpeg is not available. Run the installer or `pip install imageio-ffmpeg`.")
    cmd = [exe, "-hide_banner", "-loglevel", "error", "-nostdin", *args]
    p = subprocess.run(cmd, input=input_bytes, capture_output=True, timeout=timeout, creationflags=_NO_WINDOW)
    if p.returncode != 0:
        err = p.stderr.decode("utf-8", "replace").strip()[-1500:]
        raise FFmpegError(f"FFmpeg failed: {err or 'unknown error'}")
    return p.stdout


@lru_cache(maxsize=1)
def ffmpeg_filters() -> str:
    try:
        exe = ffmpeg_exe()
        if not exe:
            return ""
        p = subprocess.run([exe, "-hide_banner", "-filters"], capture_output=True, timeout=30, creationflags=_NO_WINDOW)
        return p.stdout.decode("utf-8", "replace")
    except Exception:
        return ""


def supports_subtitle_burn() -> bool:
    return " subtitles " in ffmpeg_filters()


def load_audio(path: str | Path, sr: int | None = None, mono: bool = True) -> tuple[np.ndarray, int]:
    """Decode any audio/video file to float32. Returns (samples, sample_rate).

    Mono output has shape (n,); multichannel has shape (n, channels).
    """
    path = str(path)
    ext = Path(path).suffix.lower()
    if ext in {".wav", ".flac", ".ogg"} and sr is None:
        try:
            data, file_sr = sf.read(path, dtype="float32", always_2d=True)
            return (data.mean(axis=1) if mono else data), file_sr
        except Exception:
            pass  # fall back to ffmpeg (e.g. unusual codecs)
    target_sr = sr or probe(path).get("sample_rate") or 44100
    channels = 1 if mono else max(1, min(2, probe(path).get("channels") or 1))
    raw = run_ffmpeg(["-i", path, "-vn", "-f", "f32le", "-acodec", "pcm_f32le", "-ac", str(channels), "-ar", str(target_sr), "pipe:1"])
    data = np.frombuffer(raw, dtype=np.float32).copy()
    if channels > 1:
        data = data.reshape(-1, channels)
    return data, int(target_sr)


def save_wav(path: str | Path, audio: np.ndarray, sr: int, subtype: str = "PCM_16") -> None:
    audio = np.asarray(audio, dtype=np.float32)
    audio = np.clip(np.nan_to_num(audio), -1.0, 1.0)
    sf.write(str(path), audio, sr, subtype=subtype)


def _is_attached_pic(stream) -> bool:  # noqa: ANN001
    """True for embedded cover art. PyAV's `disposition` is an IntFlag, so test the bit explicitly."""
    try:
        from av.stream import Disposition

        return bool(int(stream.disposition) & int(Disposition.attached_pic))
    except Exception:
        return False


def probe(path: str | Path) -> dict:
    """Return duration, sample_rate, channels and has_video using PyAV (bundled with faster-whisper)."""
    info: dict = {"duration": None, "sample_rate": None, "channels": None, "has_video": False, "has_audio": False}
    try:
        import av

        with av.open(str(path)) as c:
            if c.duration:
                info["duration"] = float(c.duration) / 1_000_000
            for s in c.streams:
                if s.type == "audio" and not info["has_audio"]:
                    info["has_audio"] = True
                    info["sample_rate"] = s.rate or s.codec_context.sample_rate
                    info["channels"] = s.channels if hasattr(s, "channels") else s.codec_context.channels
                    if info["duration"] is None and s.duration and s.time_base:
                        info["duration"] = float(s.duration * s.time_base)
                elif s.type == "video":
                    # Cover art in audio files is an "attached picture" video stream; ignore it.
                    if not _is_attached_pic(s):
                        info["has_video"] = True
    except Exception as e:  # pragma: no cover - depends on file
        log.debug("probe failed for %s: %s", path, e)
        try:
            i = sf.info(str(path))
            info.update(duration=i.duration, sample_rate=i.samplerate, channels=i.channels, has_audio=True)
        except Exception:
            pass
    return info


def to_mono(audio: np.ndarray) -> np.ndarray:
    return audio.mean(axis=1) if audio.ndim == 2 else audio


def resample(audio: np.ndarray, sr: int, target: int) -> np.ndarray:
    if sr == target:
        return audio
    import librosa

    if audio.ndim == 2:
        return np.stack([librosa.resample(audio[:, c], orig_sr=sr, target_sr=target) for c in range(audio.shape[1])], axis=1)
    return librosa.resample(audio, orig_sr=sr, target_sr=target)


def pcm16_bytes(audio: np.ndarray) -> bytes:
    a = np.clip(np.nan_to_num(to_mono(np.asarray(audio, dtype=np.float32))), -1.0, 1.0)
    return (a * 32767.0).astype("<i2").tobytes()


def silence(seconds: float, sr: int) -> np.ndarray:
    return np.zeros(int(max(0.0, seconds) * sr), dtype=np.float32)


def fade_edges(audio: np.ndarray, sr: int, ms: float = 8.0) -> np.ndarray:
    n = min(len(audio) // 2, int(sr * ms / 1000))
    if n <= 1:
        return audio
    out = audio.copy()
    ramp = np.linspace(0.0, 1.0, n, dtype=np.float32)
    if out.ndim == 2:
        ramp = ramp[:, None]
    out[:n] *= ramp
    out[-n:] *= ramp[::-1]
    return out


def peak_normalize(audio: np.ndarray, peak: float = 0.95) -> np.ndarray:
    m = float(np.max(np.abs(audio))) if audio.size else 0.0
    return audio if m < 1e-6 else (audio / m * peak).astype(np.float32)


def atempo_chain(factor: float) -> str:
    """FFmpeg's atempo accepts 0.5–2.0 per stage; chain stages for larger factors."""
    factor = float(max(0.25, min(4.0, factor)))
    parts: list[str] = []
    while factor > 2.0:
        parts.append("atempo=2.0")
        factor /= 2.0
    while factor < 0.5:
        parts.append("atempo=0.5")
        factor /= 0.5
    parts.append(f"atempo={factor:.5f}")
    return ",".join(parts)


def filter_array(audio: np.ndarray, sr: int, af: str) -> np.ndarray:
    """Run a mono/stereo float array through an FFmpeg audio filter graph."""
    ch = 1 if audio.ndim == 1 else audio.shape[1]
    raw = np.ascontiguousarray(audio, dtype=np.float32).tobytes()
    out = run_ffmpeg(
        ["-f", "f32le", "-ar", str(sr), "-ac", str(ch), "-i", "pipe:0", "-af", af, "-f", "f32le", "-ar", str(sr), "-ac", str(ch), "pipe:1"],
        input_bytes=raw,
    )
    data = np.frombuffer(out, dtype=np.float32).copy()
    return data.reshape(-1, ch) if ch > 1 else data


def time_stretch(audio: np.ndarray, sr: int, factor: float) -> np.ndarray:
    """Change speed by `factor` (>1 = faster) while preserving pitch."""
    if abs(factor - 1.0) < 0.01 or audio.size == 0:
        return audio
    return filter_array(audio, sr, atempo_chain(factor))


def loudness_normalize(audio: np.ndarray, sr: int, target_lufs: float = -16.0) -> np.ndarray:
    return filter_array(audio, sr, f"loudnorm=I={target_lufs}:TP=-1.5:LRA=11")


def encode(src: str | Path, dst: str | Path, fmt: str, *, sample_rate: int | None = None, channels: int | None = None, bitrate: str | None = None) -> None:
    args = ["-y", "-i", str(src), "-vn"]
    if sample_rate:
        args += ["-ar", str(sample_rate)]
    if channels:
        args += ["-ac", str(channels)]
    codec = {"mp3": ["-c:a", "libmp3lame"], "ogg": ["-c:a", "libvorbis"], "flac": ["-c:a", "flac"], "wav": ["-c:a", "pcm_s16le"], "m4a": ["-c:a", "aac"]}[fmt]
    args += codec
    if fmt in {"mp3", "ogg", "m4a"}:
        args += ["-b:a", bitrate or "192k"]
    args.append(str(dst))
    run_ffmpeg(args)


# --- text segmentation ---------------------------------------------------------

_SENT_RE = re.compile(r"(?<=[.!?…।。！？])[\"'”’)\]]*\s+|(?<=[。！？])")


def split_sentences(text: str) -> list[str]:
    text = re.sub(r"[ \t]+", " ", text.strip())
    if not text:
        return []
    parts = [p.strip() for p in _SENT_RE.split(text) if p and p.strip()]
    return parts or [text]


def chunk_text(text: str, mode: str = "sentence", max_chars: int = 280) -> list[tuple[str, bool]]:
    """Split text into synthesis chunks. Returns (chunk, ends_paragraph) pairs.

    sentence mode: one sentence per chunk, very short sentences merged with the next.
    paragraph mode: one paragraph per chunk unless it exceeds max_chars, then sentence-packed.
    """
    out: list[tuple[str, bool]] = []
    paragraphs = [p.strip() for p in re.split(r"\n\s*\n|\r\n\s*\r\n", text) if p.strip()]
    for p in paragraphs:
        p = " ".join(line.strip() for line in p.splitlines() if line.strip())
        sentences = split_sentences(p)
        # split any over-long sentence on commas / spaces
        pieces: list[str] = []
        for s in sentences:
            while len(s) > max_chars:
                cut = max(s.rfind(", ", 0, max_chars), s.rfind("; ", 0, max_chars), s.rfind(" ", 0, max_chars))
                cut = cut if cut > max_chars // 3 else max_chars
                pieces.append(s[: cut + 1].strip())
                s = s[cut + 1 :].strip()
            if s:
                pieces.append(s)
        chunks: list[str] = []
        limit = max_chars if mode == "paragraph" else 60  # sentence mode only merges fragments < 60 chars
        for s in pieces:
            if chunks and (len(chunks[-1]) < limit) and len(chunks[-1]) + len(s) + 1 <= max_chars:
                chunks[-1] = f"{chunks[-1]} {s}"
            else:
                chunks.append(s)
        for i, c in enumerate(chunks):
            out.append((c, i == len(chunks) - 1))
    return out
