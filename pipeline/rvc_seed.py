"""Seed numerical RNGs before forwarding execution to the external RVC CLI."""

from __future__ import annotations

import os
from pathlib import Path
import runpy
import sys


def main() -> None:
    if len(sys.argv) < 4 or sys.argv[2] != "--seed":
        raise SystemExit("usage: rvc_seed.py CLI_PATH --seed INTEGER [CLI_ARGS ...]")
    cli_path = Path(sys.argv[1]).resolve(strict=True)
    seed = int(sys.argv[3])
    if not 0 <= seed <= 2**32 - 1:
        raise ValueError("seed must be between 0 and 4294967295")
    os.environ["CUBLAS_WORKSPACE_CONFIG"] = ":4096:8"
    import random
    import numpy
    import torch

    random.seed(seed)
    numpy.random.seed(seed)
    torch.manual_seed(seed)
    if torch.cuda.is_available():
        torch.cuda.manual_seed_all(seed)
    torch.backends.cudnn.benchmark = False
    torch.backends.cudnn.deterministic = True
    torch.use_deterministic_algorithms(True)
    sys.argv = [str(cli_path), *sys.argv[4:]]
    runpy.run_path(str(cli_path), run_name="__main__")


if __name__ == "__main__":
    main()
