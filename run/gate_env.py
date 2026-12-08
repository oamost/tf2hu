"""Explicit, pinned CPU/embedding environment bootstrap for the IV.3 gate.

Run ``python3 run/gate_env.py`` to create ``thirdparty/gate_env`` and download the
ECAPA-TDNN model; ``--offline`` uses only the local uv/HF caches, ``--verify``
checks an already-installed environment without installing anything.

The environment is separate from ``thirdparty/venv`` (project tooling) and
``thirdparty/rvc_env`` (RVC CUDA 11.8): the speaker-similarity gate needs
SpeechBrain, which needs a much newer torch than RVC's pinned 2.7.1.  The pinned
versions live in ``requirements/gate.txt``; the torch wheel is cu128, but the
gate runs on the CPU while the GPU is busy (``pipeline.speaker_sim`` caps
``torch.set_num_threads`` so the parallel TTS job keeps its cores).

The pretrained model is ``speechbrain/spkrec-ecapa-voxceleb`` (Apache-2.0,
16 kHz mono input, 192-dimensional embeddings), pinned to one Hugging Face
revision and downloaded into ``thirdparty/speechbrain/spkrec-ecapa-voxceleb``.
``embedding_model.ckpt`` is also declared in ``run/bootstrap.py``
(``DECLARED_ARTIFACTS``) so its size and SHA-256 are checked like every other
artifact.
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
ENV = THIRD / "gate_env"
UV = Path(shutil.which("uv") or "uv")
REQUIREMENTS = paths.ROOT / "requirements" / "gate.txt"

MODEL_ID = "speechbrain/spkrec-ecapa-voxceleb"
MODEL_REVISION = "0f99f2d0ebe89ac095bcc5903c4dd8f72b367286"
MODEL_DIR = THIRD / "speechbrain" / "spkrec-ecapa-voxceleb"
MODEL_FILES = ("config.json", "hyperparams.yaml", "embedding_model.ckpt",
               "classifier.ckpt", "mean_var_norm_emb.ckpt", "label_encoder.txt")
EMBEDDING_CKPT = "embedding_model.ckpt"
EMBEDDING_CKPT_SHA256 = "0575cb64845e6b9a10db9bcb74d5ac32b326b8dc90352671d345e2ee3d0126a2"
EMBEDDING_CKPT_BYTES = 83_316_686

# ReDimNet2+ (pipeline/speaker_embed_redimnet.py): only the weights come from Hugging
# Face (Apache-2.0); the pure-torch backbone is vendored under pipeline/redimnet2_vendor
# (lab260ru/redimnet2-plus @2a8d6dbd, MIT).
REDIMNET2_ID = "lab260/redimnet2-plus"
REDIMNET2_REVISION = "fd45d1968c0ea91b62ad0d2469eee4607756bb07"
REDIMNET2_DIR = THIRD / "redimnet2-plus"
REDIMNET2_WEIGHTS = "pytorch_model_fsdp.bin"
REDIMNET2_SHA256 = "57056ea3ff1afcf6d825f0f44abc0a4c68fcdd6738ec36e23017df060712f02b"
REDIMNET2_BYTES = 100_531_990
TORCH_INDEX = "https://download.pytorch.org/whl/cu128"


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def checked(path, expected):
    if not path.is_file() or digest(path) != expected:
        raise RuntimeError(f"missing or mismatched SHA-256: {path}; expected {expected}")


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
            if " @ " in line:
                # Direct reference (e.g. a pinned git checkout); uv resolves it and
                # the installed environment records the exact commit.
                continue
            raise RuntimeError(f"unpinned requirement: {line}")
        versions[name] = version
    return versions


DOWNLOAD = """from huggingface_hub import snapshot_download
snapshot_download(repo_id={repo!r}, revision={revision!r}, local_dir={target!r},
                  allow_patterns={files!r})
"""


def model(env=None):
    """Download (unless cached) and check the pinned pretrained model files.

    The download runs in the gate environment (this script itself runs on the
    project venv, which has no huggingface_hub).
    """
    missing = [name for name in MODEL_FILES if not (MODEL_DIR / name).is_file()]
    if missing:
        MODEL_DIR.mkdir(parents=True, exist_ok=True)
        code = DOWNLOAD.format(repo=MODEL_ID, revision=MODEL_REVISION,
                               target=str(MODEL_DIR), files=list(MODEL_FILES))
        run(str(ENV / "bin" / "python"), "-c", code, env=env)
    for name in MODEL_FILES:
        if not (MODEL_DIR / name).is_file():
            raise RuntimeError(f"missing model file: {MODEL_DIR / name}")
    checked(MODEL_DIR / EMBEDDING_CKPT, EMBEDDING_CKPT_SHA256)
    if (MODEL_DIR / EMBEDDING_CKPT).stat().st_size != EMBEDDING_CKPT_BYTES:
        raise RuntimeError(f"unexpected size: {MODEL_DIR / EMBEDDING_CKPT}")
    return MODEL_DIR


def redimnet2_model(env=None):
    """Download (unless cached) and check the pinned ReDimNet2+ checkpoint.

    The checkpoint is a plain FSDP ``state_dict`` (100_531_990 bytes) that
    ``pipeline.speaker_embed_redimnet`` loads into the vendored ``ReDimNet2Wrap``
    (``model_name="b6"``).  The download runs in the gate environment, like
    :func:`model`.
    """
    weight = REDIMNET2_DIR / REDIMNET2_WEIGHTS
    if not weight.is_file():
        REDIMNET2_DIR.mkdir(parents=True, exist_ok=True)
        code = DOWNLOAD.format(repo=REDIMNET2_ID, revision=REDIMNET2_REVISION,
                               target=str(REDIMNET2_DIR), files=[REDIMNET2_WEIGHTS])
        run(str(ENV / "bin" / "python"), "-c", code, env=env)
    if not weight.is_file():
        raise RuntimeError(f"missing model file: {weight}")
    checked(weight, REDIMNET2_SHA256)
    if weight.stat().st_size != REDIMNET2_BYTES:
        raise RuntimeError(f"unexpected size: {weight}")
    return weight


def verify(env):
    expected = pinned_versions()
    probe = """import importlib.metadata as m, sys
expected = EXPECTED_VERSIONS_PLACEHOLDER
assert sys.version_info[:2] == (3, 12), sys.version
for name, version in expected.items():
    assert m.version(name) == version, (name, m.version(name), version)
import numpy, scipy, soundfile, speechbrain, torch, torchaudio, utmosv2
from speechbrain.inference.classifiers import EncoderClassifier
print('python=' + sys.version.split()[0], 'torch=' + torch.__version__,
      'torchaudio=' + torchaudio.__version__, 'numpy=' + numpy.__version__,
      'scipy=' + scipy.__version__, 'soundfile=' + soundfile.__version__,
      'speechbrain=' + speechbrain.__version__, 'utmosv2=' + utmosv2.__version__,
      'cuda_build=' + str(torch.version.cuda))
"""
    probe = probe.replace("EXPECTED_VERSIONS_PLACEHOLDER", repr(expected))
    run(str(ENV / "bin" / "python"), "-c", probe, env=env)
    model(env)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--offline", action="store_true")
    parser.add_argument("--verify", action="store_true", help="read-only check; do not bootstrap")
    args = parser.parse_args()
    env = local_environment(args.offline or args.verify)
    if not args.verify:
        for path in (THIRD / "tmp", THIRD / "uv-cache", THIRD / "uv-python"):
            path.mkdir(parents=True, exist_ok=True)
    if args.verify:
        if not (ENV / "bin" / "python").exists():
            raise RuntimeError("missing gate Python environment")
        verify(env)
        return
    if not (ENV / "bin" / "python").exists():
        run(str(UV), "venv", "--python", "3.12", str(ENV), env=env)
    run(str(UV), "pip", "sync", "--python", str(ENV / "bin" / "python"),
        "--index-url", TORCH_INDEX, "--extra-index-url", "https://pypi.org/simple",
        "--index-strategy", "unsafe-best-match", str(REQUIREMENTS), env=env)
    verify(env)


if __name__ == "__main__":
    sys.exit(main())
