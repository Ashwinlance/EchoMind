"""Pure unit tests: text segmentation, DSP helpers, subtitle formatting, security helpers."""
from __future__ import annotations

import numpy as np
import pytest

from echomind import audio as A
from echomind import security
from echomind.services.processing import apply_ops, caption_cues, fmt_ts, to_srt, to_vtt


def test_split_sentences_handles_multiple_scripts():
    assert A.split_sentences("Hello there. How are you? Fine!") == ["Hello there.", "How are you?", "Fine!"]
    assert len(A.split_sentences("नमस्ते। आप कैसे हैं?")) == 2
    assert len(A.split_sentences("你好。今天天气很好！")) == 2


def test_chunk_text_marks_paragraph_ends_and_respects_limit():
    text = "First sentence here. Second one.\n\nNew paragraph. " + "word " * 200
    chunks = A.chunk_text(text, "sentence", max_chars=120)
    assert all(len(c) <= 121 for c, _ in chunks)
    ends = [c for c, end in chunks if end]
    assert ends[0].endswith("Second one.")


def test_chunk_text_merges_short_fragments():
    chunks = A.chunk_text("Hi. Okay. This is a longer sentence that stands alone.", "sentence")
    assert chunks[0][0].startswith("Hi. Okay.")


@pytest.mark.parametrize("factor,stages", [(1.0, 1), (3.0, 2), (0.3, 2), (2.0, 1)])
def test_atempo_chain_stays_in_range(factor, stages):
    chain = A.atempo_chain(factor)
    parts = chain.split(",")
    assert len(parts) == stages
    prod = 1.0
    for p in parts:
        v = float(p.split("=")[1])
        assert 0.5 <= v <= 2.0
        prod *= v
    assert prod == pytest.approx(factor, rel=1e-3)


def test_time_stretch_changes_duration_not_pitch():
    sr = 24000
    x = (0.3 * np.sin(2 * np.pi * 440 * np.arange(sr * 2) / sr)).astype(np.float32)
    y = A.time_stretch(x, sr, 2.0)
    assert len(y) == pytest.approx(sr, rel=0.05)
    spec = np.abs(np.fft.rfft(y[2000:12000]))
    peak = np.argmax(spec) * sr / 10000
    assert peak == pytest.approx(440, abs=15)


def test_pcm16_roundtrip():
    x = np.array([0.0, 0.5, -0.5, 1.0, -1.0], dtype=np.float32)
    b = A.pcm16_bytes(x)
    y = np.frombuffer(b, dtype="<i2") / 32767
    assert np.allclose(x, y, atol=1e-4)


def test_fade_edges_starts_and_ends_silent():
    x = np.ones(24000, dtype=np.float32)
    y = A.fade_edges(x, 24000, 10)
    assert y[0] == 0 and y[-1] == 0 and y[12000] == 1


def test_subtitle_formats():
    assert fmt_ts(3725.5) == "01:02:05,500"
    cues = [{"start": 0.0, "end": 1.5, "text": "Hello"}, {"start": 2.0, "end": 3.0, "text": "World", "speaker": "SPEAKER_1"}]
    srt = to_srt(cues)
    assert "1\n00:00:00,000 --> 00:00:01,500\nHello" in srt and "[SPEAKER_1] World" in srt
    vtt = to_vtt(cues)
    assert vtt.startswith("WEBVTT") and "00:00:02.000 --> 00:00:03.000" in vtt


def test_caption_cues_respect_line_length():
    words = [{"start": i * 0.3, "end": i * 0.3 + 0.25, "word": f" word{i}"} for i in range(40)]
    cues = caption_cues([{"start": 0, "end": 12, "text": "", "words": words}], max_chars=30)
    for c in cues:
        assert all(len(line) <= 40 for line in c["text"].split("\n"))
        assert c["end"] - c["start"] <= 6.5


def test_apply_ops_trim_cut_gain_reverse():
    sr = 1000
    x = np.linspace(-0.5, 0.5, 1000, dtype=np.float32)
    assert len(apply_ops(x, sr, [{"op": "trim", "start": 0.2, "end": 0.7}])) == 500
    assert len(apply_ops(x, sr, [{"op": "cut", "start": 0.0, "end": 0.25}])) == 750
    g = apply_ops(x, sr, [{"op": "gain", "db": 6}])
    assert g[-1] == pytest.approx(min(1.0, 0.5 * 10 ** (6 / 20)), rel=1e-3)
    r = apply_ops(x, sr, [{"op": "reverse"}])
    assert r[0] == pytest.approx(x[-1])
    s = apply_ops(x, sr, [{"op": "silence", "start": 0.1, "end": 0.2}])
    assert np.all(s[100:200] == 0)


def test_apply_ops_rejects_unknown_and_empty():
    from fastapi import HTTPException

    with pytest.raises(HTTPException):
        apply_ops(np.zeros(100, np.float32), 100, [{"op": "explode"}])
    with pytest.raises(HTTPException):
        apply_ops(np.zeros(100, np.float32), 100, [{"op": "trim", "start": 0.5, "end": 0.2}])


def test_security_helpers():
    assert security.host_allowed("127.0.0.1:8765")
    assert security.host_allowed("localhost")
    assert security.host_allowed("[::1]:8765")
    assert not security.host_allowed("evil.com")
    assert not security.host_allowed(None)
    assert security.origin_is_local("http://127.0.0.1:5173")
    assert security.origin_is_local(None)
    assert not security.origin_is_local("https://evil.com")
    assert not security.origin_is_local("null")
    secret, prefix, h = security.new_key()
    assert secret.startswith("em_") and secret.startswith(prefix) and security.hash_key(secret) == h
