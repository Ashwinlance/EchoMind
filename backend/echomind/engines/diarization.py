"""Speaker diarization and speaker verification.

Default method (no token, Apache-2.0): SpeechBrain ECAPA-TDNN speaker embeddings over
sliding windows inside voice-activity regions, clustered with agglomerative clustering
(cosine). The number of speakers is either given or estimated with a distance threshold.
"""
from __future__ import annotations

import importlib.util
import logging
from typing import Any

import numpy as np

from .base import Engine, EngineInfo
from .hf import hf_cached, hf_delete, hf_download

log = logging.getLogger(__name__)

REPO = "speechbrain/spkrec-ecapa-voxceleb"
SR = 16000


class SpeakerEngine(Engine):
    info = EngineInfo(
        id="ecapa", name="ECAPA speaker embeddings", task="Speaker diarization",
        description="SpeechBrain ECAPA-TDNN (VoxCeleb). Powers speaker detection, diarization and consent voice matching.",
        license="Apache-2.0", commercial_use=True, languages=["language independent"],
        capabilities={"diarization": True, "verification": True}, vram_mb=120, size_mb=85, heavy=False, cpu_ok=True,
        requires=["speechbrain", "scikit-learn"],
    )

    def available(self):
        for m in ("speechbrain", "sklearn"):
            if importlib.util.find_spec(m) is None:
                return False, f"Python package '{m}' is not installed"
        return True, None

    def installed(self) -> bool:
        return hf_cached(REPO, "embedding_model.ckpt")

    def download(self, progress=None) -> None:
        hf_download(REPO)

    def uninstall(self) -> None:
        self.unload()
        hf_delete(REPO)

    def load(self, device: str) -> None:
        from huggingface_hub import snapshot_download
        from speechbrain.inference.speaker import EncoderClassifier
        from speechbrain.utils.fetching import LocalStrategy

        local = snapshot_download(REPO)
        self.model = EncoderClassifier.from_hparams(
            source=local, savedir=local, run_opts={"device": device}, local_strategy=LocalStrategy.NO_LINK,
        )

    def embed(self, audio_16k: np.ndarray) -> np.ndarray:
        """L2-normalized embedding(s). Accepts (n,) or (batch, n)."""
        import torch

        x = torch.from_numpy(np.atleast_2d(audio_16k).astype(np.float32)).to(self.device)
        with torch.inference_mode():
            e = self.model.encode_batch(x).squeeze(1).cpu().numpy()
        return e / (np.linalg.norm(e, axis=1, keepdims=True) + 1e-9)

    def similarity(self, a: np.ndarray, b: np.ndarray) -> float:
        ea, eb = self.embed(a[: SR * 30]), self.embed(b[: SR * 30])
        return float((ea @ eb.T).squeeze())

    def diarize(self, audio_16k: np.ndarray, speech: list[tuple[float, float]], num_speakers: int | None = None,
                win: float = 1.5, hop: float = 0.75, threshold: float = 0.7, progress=None) -> list[dict[str, Any]]:  # noqa: ANN001
        from sklearn.cluster import AgglomerativeClustering

        windows: list[tuple[float, float]] = []
        for s, e in speech:
            if e - s < 0.5:
                continue
            t = s
            while t + win <= e + 1e-6:
                windows.append((t, t + win))
                t += hop
            if not windows or windows[-1][1] < e - 0.3:
                windows.append((max(s, e - win), e))
        if not windows:
            return []
        embs = []
        batch = 32
        for i in range(0, len(windows), batch):
            chunk = windows[i:i + batch]
            n = int(win * SR)
            arr = np.zeros((len(chunk), n), dtype=np.float32)
            for j, (a, b) in enumerate(chunk):
                seg = audio_16k[int(a * SR):int(b * SR)]
                arr[j, :len(seg)] = seg[:n]
            embs.append(self.embed(arr))
            if progress:
                progress(min(1.0, (i + batch) / len(windows)), "Analyzing voices…")
        X = np.concatenate(embs)
        if len(X) == 1 or num_speakers == 1:
            labels = np.zeros(len(X), dtype=int)
        elif num_speakers:
            labels = AgglomerativeClustering(n_clusters=min(num_speakers, len(X)), metric="cosine", linkage="average").fit_predict(X)
        else:
            labels = AgglomerativeClustering(n_clusters=None, distance_threshold=threshold, metric="cosine", linkage="average").fit_predict(X)
        # median-filter labels to remove single-window flicker
        if len(labels) >= 3:
            sm = labels.copy()
            for i in range(1, len(labels) - 1):
                if labels[i - 1] == labels[i + 1] != labels[i]:
                    sm[i] = labels[i - 1]
            labels = sm
        # order speakers by first appearance → SPEAKER_1, SPEAKER_2…
        order: dict[int, int] = {}
        for l in labels:
            order.setdefault(int(l), len(order) + 1)
        # each window votes for its centre region; build contiguous segments
        segs: list[dict[str, Any]] = []
        for (a, b), l in zip(windows, labels):
            spk = f"SPEAKER_{order[int(l)]}"
            mid_a, mid_b = a + (win - hop) / 2 if a > 0 else a, b - (win - hop) / 2
            if segs and segs[-1]["speaker"] == spk and mid_a - segs[-1]["end"] < 0.6:
                segs[-1]["end"] = max(segs[-1]["end"], mid_b)
            else:
                if segs and mid_a < segs[-1]["end"]:
                    segs[-1]["end"] = mid_a
                segs.append({"start": round(mid_a, 3), "end": round(mid_b, 3), "speaker": spk})
        # clip to speech regions
        out = []
        for g in segs:
            for s, e in speech:
                a, b = max(g["start"], s), min(g["end"], e)
                if b - a > 0.2:
                    out.append({"start": round(a, 3), "end": round(b, 3), "speaker": g["speaker"]})
        return out


def speech_regions(audio_16k: np.ndarray) -> list[tuple[float, float]]:
    """Voice activity detection using faster-whisper's bundled Silero VAD (ONNX, CPU)."""
    from faster_whisper.vad import VadOptions, get_speech_timestamps

    ts = get_speech_timestamps(audio_16k, VadOptions(min_silence_duration_ms=300, speech_pad_ms=100))
    return [(t["start"] / SR, t["end"] / SR) for t in ts]


def assign_speakers(segments: list[dict[str, Any]], turns: list[dict[str, Any]]) -> None:
    """Label transcript segments with the speaker that overlaps them most (in place)."""
    for seg in segments:
        best, best_ov = None, 0.0
        for t in turns:
            ov = min(seg["end"], t["end"]) - max(seg["start"], t["start"])
            if ov > best_ov:
                best, best_ov = t["speaker"], ov
        if best is None and turns:
            mid = (seg["start"] + seg["end"]) / 2
            best = min(turns, key=lambda t: min(abs(t["start"] - mid), abs(t["end"] - mid)))["speaker"]
        seg["speaker"] = best
