# Release Checklist — EchoMind 0.1.0

Each item below was checked on the target machine (Windows 11, i7-11800H, 16 GB RAM, RTX 3050 Ti 4 GB) between 2026-11-06 and 2026-11-07, unless marked otherwise.

## Installation

- [x] `scripts\install.ps1` on a **clean source-only copy**: exit 0, both environments verified (torch 2.6.0+cu124, CUDA available).
- [x] **Repair mode** on the real project, while security software blocked `python.exe` in both venvs:
  - the installer tried to restore the launcher, then fell back to the base interpreter with a clear warning;
  - `sys.prefix` was verified;
  - the right packages went into `.venv-aux`;
  - a second run changed nothing (exit 0, 57 s).
- [x] Selective components (`-Only aux,verify`, `-Only voice-design,verify`, spaces or commas); unknown names are rejected (exit 2).
- [x] Every run writes a log (`data\logs\install-*.log`); failures name the step and the log.
- [x] `npm ci` is skipped when `package-lock.json` is unchanged, so re-runs no longer wipe `node_modules`.
- [x] Refuses an over-long install path while Windows long paths are disabled (otherwise package files go missing silently).
- [x] Reproducible auxiliary environment: `requirements-aux.txt` (exact pins) + `requirements-aux.lock.txt` (pip freeze of the tested environment).
- [x] Voice Design packages: pinned PyPI releases (`parler-tts==0.2.3` and two codec packages), with SHA-256 checked against PyPI and the setup scripts reviewed before installing.
- [x] **Resumable model downloads**: killing the download at 272 MB and restarting resumed at 272 MB; the SHA-256 is verified before use.
- [ ] Not verified: a cold install on a machine with empty uv/npm caches (~10 GB of packages plus models). The commands are the same, only slower.

## Startup & data

- [x] `scripts\start.ps1` (used by `start.bat`) on the real project with `python.exe` blocked: warning shown, healthy in 1 s, UI served, real TTS.
- [x] Database initialised automatically on first start; 26 preset voices seeded.
- [x] **Restart persistence**: projects, voices (including cloned), agents, conversations, API keys and files were identical after a restart, and a cloned voice still generated speech.
- [x] Jobs interrupted by a restart are marked failed with an explanation.

## Security & consent

- [x] API keys: create, use, revoke; stored hashed; secret shown once.
- [x] Cross-site writes blocked (403); foreign `Host` blocked (421); foreign-origin WebSocket rejected.
- [x] Consent verification thresholds unchanged (statement ≥ 0.55, name ≥ 0.60, same speaker ≥ 0.35). A blank transcript never passes; silent and too-short recordings fail with explanations. See [CONSENT.md](CONSENT.md).
- [x] Cloning is blocked in the UI until the consent check passes, and the server re-verifies independently.

## Quality gates

See [FEATURES.md](FEATURES.md) for per-feature evidence and the latest test totals.

## Known limitations shipped in 0.1.0

- On the development machine, security software removed `python.exe` from both venvs and blocks re-creating it. EchoMind runs through the base-interpreter fallback; restoring the launcher from quarantine is recommended.
- Chatterbox needs about 3.4–3.6 GB VRAM. With other GPU users active it runs on the CPU (about 5× slower).
- The live voice changer is near-real-time (≈ chunk length + 0.3–0.5 s), not studio-monitor latency.
- Professional cloning doesn't fine-tune model weights.
- PostgreSQL support exists but hasn't been tested against a server; there are no automated migrations.
- AudioLDM 2 output is **non-commercial** (CC-BY-NC-SA-4.0). Gemma 3 is subject to the Gemma Terms of Use.
