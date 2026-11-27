"""Explicit, pinned environment bootstrap for the V.1 voice isolator (never on import).

Run ``python -m run.isolator_env`` from the repo root to create ``thirdparty/isolator_env`` (Python
3.12, torch cu128, ``inworld-voice-isolation``); ``--offline`` uses only the local
uv cache and ``--verify`` checks an installed environment without installing.

The model weights are NOT downloaded by the package: ``thirdparty/voice-isolator/
denoiser.safetensors`` is declared in ``run/bootstrap.py`` (size + SHA-256, pinned
Hugging Face revision) and ``pipeline.voice_isolator`` hands that local path to
``VoiceIsolator(...)``.  Pinned versions live in ``requirements/isolator.txt``.
"""

from __future__ import annotations

import argparse
import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import sys

from common import paths

THIRD = paths.THIRDPARTY
ENV = THIRD / "isolator_env"
UV = Path(shutil.which("uv") or "uv")
REQUIREMENTS = paths.ROOT / "requirements" / "isolator.txt"
TORCH_INDEX = "https://download.pytorch.org/whl/cu128"
WEIGHTS = THIRD / "voice-isolator" / "denoiser.safetensors"
WEIGHTS_BYTES = 256_260_128
WEIGHTS_SHA256 = "647335a6aeb4dc706b895532c209d51e0e84a4849d17b339f00d4392a050ae53"


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def run(*args, env=None):
    subprocess.run(args, check=True, env=env)


def local_environment(offline):
    env = os.environ.copy()
    env.update(
        TMPDIR=str(THIRD / "tmp"),
        UV_CACHE_DIR=str(THIRD / "uv-cache"),
        UV_PYTHON_INSTALL_DIR=str(THIRD / "uv-python"),
        XDG_CACHE_HOME=str(THIRD / "cache"),
        HF_HOME=str(THIRD / "hf-cache"),
        PYTHONDONTWRITEBYTECODE="1",
    )
    if offline:
        env["UV_OFFLINE"] = "1"
        env["HF_HUB_OFFLINE"] = "1"
    return env


def pinned_versions():
    versions = {}
    for line in REQUIREMENTS.read_text(encoding="utf-8").splitlines():
        line = line.split("#", 1)[0].strip()
        if not line:
            continue
        name, _, version = line.partition("==")
        if not version:
            raise RuntimeError(f"unpinned requirement: {line}")
        versions[name] = version
    return versions


def check_weights():
    if not WEIGHTS.is_file() or WEIGHTS.stat().st_size != WEIGHTS_BYTES:
        raise RuntimeError(f"missing or wrong-sized weights: {WEIGHTS} (run run/bootstrap.py)")
    if digest(WEIGHTS) != WEIGHTS_SHA256:
        raise RuntimeError(f"SHA-256 mismatch: {WEIGHTS}")


PROBE = """import importlib.metadata as m, sys
expected = EXPECTED_VERSIONS_PLACEHOLDER
assert sys.version_info[:2] == (3, 12), sys.version
for name, version in expected.items():
    assert m.version(name) == version, (name, m.version(name), version)
import numpy, soundfile, torch
from inworld import voice_isolation
print('python=' + sys.version.split()[0], 'torch=' + torch.__version__,
      'cuda_build=' + str(torch.version.cuda), 'numpy=' + numpy.__version__,
      'inworld-voice-isolation=' + m.version('inworld-voice-isolation'))
"""


def verify(env):
    run(str(ENV / "bin" / "python"), "-I", "-c",
        PROBE.replace("EXPECTED_VERSIONS_PLACEHOLDER", repr(pinned_versions())), env=env)
    check_weights()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--offline", action="store_true")
    parser.add_argument("--verify", action="store_true", help="read-only check; do not install")
    args = parser.parse_args()
    env = local_environment(args.offline or args.verify)
    if args.verify:
        if not (ENV / "bin" / "python").exists():
            raise RuntimeError("missing isolator Python environment")
        verify(env)
        return 0
    for path in (THIRD / "tmp", THIRD / "uv-cache", THIRD / "uv-python"):
        path.mkdir(parents=True, exist_ok=True)
    if not (ENV / "bin" / "python").exists():
        run(str(UV), "venv", "--python", "3.12", str(ENV), env=env)
    run(str(UV), "pip", "sync", "--python", str(ENV / "bin" / "python"),
        "--index-url", TORCH_INDEX, "--extra-index-url", "https://pypi.org/simple",
        "--index-strategy", "unsafe-best-match", str(REQUIREMENTS), env=env)
    verify(env)
    return 0


if __name__ == "__main__":
    sys.exit(main())
