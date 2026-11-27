"""Explicit, pinned CPU environment for the Piper Hungarian voices (never on import).

Run ``python -m run.piper_env`` to create ``thirdparty/piper_env`` (Python 3.12, ``piper-tts``) from
``requirements/piper.txt``; ``--verify`` checks an installed environment without installing anything.
Piper only produces the two short NATIVE-Hungarian reference readings that F5 clones the pronunciation from
(``run/make_native_refs.py``); the voice weights are declared in ``run/bootstrap.py`` (``piper_hu_hu_*``).
Licence note: the Piper Hungarian voices inherit a non-commercial dataset licence; personal use only.
"""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
from pathlib import Path

from common import paths

ENV = paths.THIRDPARTY / "piper_env"
UV = Path(shutil.which("uv") or "uv")
REQUIREMENTS = paths.ROOT / "requirements" / "piper.txt"


def environment() -> dict[str, str]:
    env = dict(os.environ)
    env["UV_CACHE_DIR"] = str(paths.THIRDPARTY / "uv-cache")
    env["UV_PYTHON_INSTALL_DIR"] = str(paths.THIRDPARTY / "uv-python")
    env["TMPDIR"] = str(paths.TMP)
    return env


def verify() -> None:
    python = ENV / "bin" / "python"
    if not python.exists():
        raise RuntimeError(f"missing {python}; run python -m run.piper_env")
    result = subprocess.run([str(python), "-c", "import piper, onnxruntime; print('piper ok')"],
                            capture_output=True, text=True)
    if result.returncode != 0 or "piper ok" not in result.stdout:
        raise RuntimeError(f"piper_env probe failed: {result.stderr[-300:]}")
    if not (ENV / "bin" / "piper").exists():
        raise RuntimeError("piper CLI is missing from the environment")
    print("piper_env verified")


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--verify", action="store_true", help="read-only check")
    args = parser.parse_args(argv)
    if args.verify:
        verify()
        return 0
    for path in (paths.TMP, paths.THIRDPARTY / "uv-cache", paths.THIRDPARTY / "uv-python"):
        path.mkdir(parents=True, exist_ok=True)
    env = environment()
    if not (ENV / "bin" / "python").exists():
        subprocess.run([str(UV), "venv", "--python", "3.12", str(ENV)], check=True, env=env)
    subprocess.run([str(UV), "pip", "sync", "--python", str(ENV / "bin" / "python"), str(REQUIREMENTS)],
                   check=True, env=env)
    verify()
    return 0


if __name__ == "__main__":
    sys.exit(main())
