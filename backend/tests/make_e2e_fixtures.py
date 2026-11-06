"""Generate the synthetic audio fixtures used by frontend/e2e/consent.spec.ts.

The "consenting speaker" is EchoMind's own Kokoro preset voice am_michael (no real person's voice).
Chromium plays these WAV files as a fake microphone (--use-file-for-fake-audio-capture); it loops
the file, so each consent clip is padded with trailing silence.

Usage:  python tests/make_e2e_fixtures.py
"""
from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))  # make `echomind` importable when run as a script
os.environ.setdefault("ECHOMIND_DATA_DIR", tempfile.mkdtemp(prefix="echomind-fixtures-"))
_real = Path(__file__).resolve().parents[2] / "data" / "models"
os.environ.setdefault("HF_HOME", str(_real / "huggingface"))
os.environ.setdefault("TORCH_HOME", str(_real / "torch"))

import numpy as np  # noqa: E402
import soundfile as sf  # noqa: E402

from echomind import audio as A  # noqa: E402
from echomind import db  # noqa: E402
from echomind.engines import register_all, resources  # noqa: E402

OUT = Path(__file__).resolve().parents[2] / "frontend" / "e2e" / "fixtures"
NAME = "Lance Morgan"
STATEMENT = f"I, {NAME}, confirm that this is my voice and I consent to EchoMind creating a synthetic copy of it for my personal use."
SR = 48000


def main() -> int:
    db.init_db()
    register_all()
    OUT.mkdir(parents=True, exist_ok=True)

    def say(text: str) -> np.ndarray:
        with resources.use("kokoro") as k:
            return A.resample(k.synthesize(text, "am_michael", "en", 1.0), 24000, SR)

    pad = np.zeros(int(SR * 6), dtype=np.float32)
    sf.write(OUT / "consent-statement.wav", np.concatenate([np.zeros(SR // 2, np.float32), say(STATEMENT), pad]), SR, subtype="PCM_16")
    sf.write(OUT / "consent-no-name.wav", np.concatenate([say(STATEMENT.replace(f"I, {NAME}, confirm", "I confirm")), pad]), SR, subtype="PCM_16")
    sf.write(OUT / "voice-sample.wav", say("I like walking by the river in the morning and reading the newspaper with a cup of tea before work."), SR, subtype="PCM_16")
    sf.write(OUT / "silence.wav", np.zeros(SR * 10, dtype=np.float32), SR, subtype="PCM_16")
    for f in sorted(OUT.glob("*.wav")):
        print(f"{f.name:24} {sf.info(f).duration:5.1f} s")
    return 0


if __name__ == "__main__":
    sys.exit(main())
