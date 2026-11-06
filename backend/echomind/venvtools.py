"""Locate a working Python interpreter for a virtual environment.

A Windows venv's `Scripts\\python.exe` is a tiny launcher: it starts the base interpreter named
in `pyvenv.cfg` with the environment variable `__PYVENV_LAUNCHER__` pointing back at itself, which
makes CPython use the venv's `sys.prefix` and site-packages.

Some security products quarantine that launcher (observed on the development machine: it was
removed from both EchoMind venvs at the same instant and Windows then denied re-creating the file).
The environment itself is intact, so EchoMind starts the base interpreter the same way the
launcher would. The result is verified (`sys.prefix` must be the venv) before it is used.
"""
from __future__ import annotations

import os
import subprocess
from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class VenvPython:
    venv: Path
    executable: Path
    env: dict[str, str] = field(default_factory=dict)
    via_launcher: bool = True

    def command(self, *args: str) -> list[str]:
        return [str(self.executable), *args]

    def environ(self, base: dict[str, str] | None = None) -> dict[str, str]:
        e = dict(os.environ if base is None else base)
        e.update(self.env)
        return e


def launcher_path(venv: Path) -> Path:
    return venv / ("Scripts/python.exe" if os.name == "nt" else "bin/python")


def read_pyvenv_cfg(venv: Path) -> dict[str, str]:
    cfg = venv / "pyvenv.cfg"
    out: dict[str, str] = {}
    if cfg.exists():
        for line in cfg.read_text(encoding="utf-8", errors="replace").splitlines():
            if "=" in line:
                k, v = line.split("=", 1)
                out[k.strip().lower()] = v.strip()
    return out


def find_venv_python(venv: Path) -> VenvPython | None:
    """Return how to run the venv's interpreter, or None if the environment does not exist."""
    venv = Path(venv)
    launcher = launcher_path(venv)
    if launcher.exists():
        return VenvPython(venv, launcher)
    if os.name != "nt":
        return None
    home = read_pyvenv_cfg(venv).get("home")
    if not home:
        return None
    base = Path(home) / "python.exe"
    if not base.exists():
        return None
    return VenvPython(venv, base, {"__PYVENV_LAUNCHER__": str(launcher)}, via_launcher=False)


def verify(vp: VenvPython, timeout: float = 60) -> tuple[bool, str]:
    """Run the interpreter and confirm it really uses the venv (sys.prefix)."""
    try:
        p = subprocess.run(vp.command("-c", "import sys; print(sys.prefix)"), capture_output=True, text=True, env=vp.environ(),
                           timeout=timeout, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except Exception as e:  # noqa: BLE001
        return False, f"could not start {vp.executable}: {e}"
    prefix = p.stdout.strip()
    if p.returncode != 0:
        return False, (p.stderr or p.stdout).strip()[-500:]
    if os.path.normcase(os.path.abspath(prefix)) != os.path.normcase(os.path.abspath(vp.venv)):
        return False, f"interpreter used prefix {prefix!r}, expected {vp.venv}"
    return True, prefix


def site_packages(venv: Path) -> list[Path]:
    if os.name == "nt":
        return [venv / "Lib" / "site-packages"]
    return list((venv / "lib").glob("python3*/site-packages"))


def has_package(venv: Path, import_name: str) -> bool:
    return any((s / import_name / "__init__.py").exists() for s in site_packages(venv))
