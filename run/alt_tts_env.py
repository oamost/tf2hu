"""Explicit, pinned F5-TTS (Hungarian) environment bootstrap for the III.9 fallback.

Run ``python3 run/alt_tts_env.py`` to create ``thirdparty/alt_tts_env`` and
install ``requirements/alt-tts.txt``; ``--offline`` only uses the local uv cache,
and ``--verify`` checks an already-installed environment without uv.

The environment is separate from the project venv because F5-TTS pulls a second
torch stack (CUDA 12.8 wheels, the same ones the gate env uses) and a large
dependency tree (gradio, datasets, wandb) that nothing else needs.  The weights
themselves are declared in ``run/bootstrap.py`` (``f5_*`` artifacts) and are
verified by hash here; nothing is downloaded by this script.

Licences: the F5-TTS v1 Base model and the Hungarian fine-tune are CC-BY-NC-4.0,
so this fallback engine is for personal, non-commercial use only.
"""

import argparse
import os
from pathlib import Path
import shutil
import subprocess

from common import paths
from run import bootstrap

THIRD = paths.THIRDPARTY
ENV = THIRD / "alt_tts_env"
REQUIREMENTS = paths.ROOT / "requirements" / "alt-tts.txt"
UV = Path(shutil.which("uv") or "uv")
ARTIFACTS = ("f5_tts_hungarian_checkpoint", "f5_tts_hungarian_vocab",
             "f5_tts_hungarian_config", "f5_vocos_config", "f5_vocos_weights")

PROBE = """
import importlib.metadata as m, sys
import torch, torchaudio, soundfile, numpy
import f5_tts, vocos
from f5_tts.api import F5TTS
from f5_tts.infer.utils_infer import load_vocoder
assert sys.version_info[:2] == (3, 12), sys.version
assert torch.__version__ == "2.9.1+cu128", torch.__version__
assert torchaudio.__version__ == "2.9.1+cu128", torchaudio.__version__
assert m.version("f5-tts") == "1.1.22", m.version("f5-tts")
assert torch.cuda.is_available(), "CUDA not available"
assert "3090 Ti" in torch.cuda.get_device_name(0), torch.cuda.get_device_name(0)
print("python=" + sys.version.split()[0], "torch=" + torch.__version__,
      "torchaudio=" + torchaudio.__version__, "f5-tts=" + m.version("f5-tts"),
      "vocos=" + m.version("vocos"), "numpy=" + numpy.__version__,
      "soundfile=" + soundfile.__version__, "device=" + torch.cuda.get_device_name(0))
"""


def local_environment(offline: bool) -> dict:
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
    return env


def run(*args, env=None):
    subprocess.run(args, check=True, env=env)


def verify(env: dict) -> None:
    """Weights by hash (no download), then the interpreter itself on the GPU."""
    artifacts = tuple(item for item in bootstrap.DECLARED_ARTIFACTS if item.name in ARTIFACTS)
    result = bootstrap.verify_artifacts(artifacts, root=THIRD, check_large_hashes=True)
    if not result["ok"]:
        raise RuntimeError("; ".join(result["problems"]))
    if not (ENV / "bin" / "python").exists():
        raise RuntimeError("missing F5-TTS Python environment")
    run(str(ENV / "bin" / "python"), "-c", PROBE, env=env)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--offline", action="store_true")
    parser.add_argument("--verify", action="store_true", help="read-only check; do not bootstrap")
    args = parser.parse_args()
    env = local_environment(args.offline or args.verify)
    if not args.verify:
        for path in (THIRD / "tmp", THIRD / "uv-cache", THIRD / "uv-python"):
            path.mkdir(parents=True, exist_ok=True)
        if not (ENV / "bin" / "python").exists():
            run(str(UV), "venv", "--python", "3.12", str(ENV), env=env)
        run(str(UV), "pip", "sync", "--python", str(ENV / "bin" / "python"),
            "--index-url", "https://download.pytorch.org/whl/cu128",
            "--extra-index-url", "https://pypi.org/simple", "--index-strategy", "unsafe-best-match",
            str(REQUIREMENTS), env=env)
    verify(env)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
