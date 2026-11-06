__version__ = "0.1.0"


def _repair_venv_launcher_fallback() -> None:
    """When started through the base interpreter (venv launcher missing, see venvtools), CPython sets
    sys.executable to the *missing* launcher and removes __PYVENV_LAUNCHER__ from the environment.
    Anything that spawns `sys.executable` would then fail or leave the venv. Restore launcher semantics:
    run children with the real interpreter and point them back at this venv.
    """
    import os
    import sys

    if os.name != "nt" or sys.prefix == sys.base_prefix or os.path.exists(sys.executable):
        return
    base = getattr(sys, "_base_executable", "")
    if base and os.path.exists(base):
        os.environ["__PYVENV_LAUNCHER__"] = sys.executable  # the venv's launcher path → child uses this venv
        sys.executable = base


_repair_venv_launcher_fallback()
