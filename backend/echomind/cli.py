"""Command line: `python -m echomind.cli serve | models | download <ids…> | download --essential | download --all`."""
from __future__ import annotations

import argparse
import sys
import time

ESSENTIAL = ["kokoro", "whisper-small", "ecapa", "chatterbox", "chatterbox-vc", "demucs-htdemucs"]


def _engines():
    from .db import init_db
    from .engines import register_all, resources

    init_db()
    register_all()
    return resources


def cmd_models(_: argparse.Namespace) -> int:
    res = _engines()
    print(f"{'id':28} {'status':14} {'size':>8}  license")
    for e in res.engines.values():
        print(f"{e.info.id:28} {e.status():14} {e.info.size_mb:>6} MB  {e.info.license}")
    return 0


def cmd_download(a: argparse.Namespace) -> int:
    res = _engines()
    ids = list(res.engines) if a.all else (ESSENTIAL if a.essential or not a.ids else a.ids)
    failed = []
    for mid in ids:
        if mid not in res.engines:
            print(f"! unknown model '{mid}'")
            failed.append(mid)
            continue
        e = res.engines[mid]
        ok, why = e.available()
        if not ok:
            print(f"- skip {mid}: {why}")
            continue
        if e.installed():
            print(f"✓ {mid} already downloaded")
            continue
        print(f"↓ {mid} (~{e.info.size_mb} MB)…", flush=True)
        t0 = time.time()
        try:
            e.download()
            print(f"✓ {mid} in {time.time() - t0:.0f}s")
        except Exception as ex:  # noqa: BLE001
            print(f"✗ {mid}: {ex}")
            failed.append(mid)
    return 1 if failed else 0


def cmd_serve(_: argparse.Namespace) -> int:
    from .main import run

    run()
    return 0


def main(argv: list[str] | None = None) -> int:
    # Redirected output on Windows defaults to cp1252, which cannot encode the status symbols below.
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass
    p = argparse.ArgumentParser(prog="echomind")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("serve", help="start the server").set_defaults(fn=cmd_serve)
    sub.add_parser("models", help="list models and their status").set_defaults(fn=cmd_models)
    d = sub.add_parser("download", help="download model weights")
    d.add_argument("ids", nargs="*")
    d.add_argument("--essential", action="store_true", help=f"download {', '.join(ESSENTIAL)}")
    d.add_argument("--all", action="store_true", help="download every available model")
    d.set_defaults(fn=cmd_download)
    a = p.parse_args(argv)
    if a.cmd != "serve":  # the server configures its own logging
        import logging

        h = logging.StreamHandler(sys.stdout)
        h.setFormatter(logging.Formatter("  %(message)s"))
        lg = logging.getLogger("echomind")
        lg.addHandler(h)
        lg.setLevel(logging.INFO)  # show download progress / resume messages
    return a.fn(a)


if __name__ == "__main__":
    sys.exit(main())
