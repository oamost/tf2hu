"""Hash pins of the LOCALLY BUILT audio.cpp binaries and runtime libs (they have no download URL).

``run/bootstrap.py`` and ``pipeline/drama3_adapter.py`` carry the pins of the build the project was developed
with (audio.cpp v0.9.7 @ b913f2e, gcc 16.2.1, CUDA 13.5).  A build on another machine is not bit-identical, so
``run/build_audiocpp.sh`` calls ``python -m run.audiocpp_pins --write`` after the build: it records the new
size/SHA-256 in ``thirdparty/audio.cpp-drama3/pins.json``, and both consumers prefer that file over the built-in
constants.  Without the file nothing changes.

    python -m run.audiocpp_pins --write     # after a build: pin what is on disk now
    python -m run.audiocpp_pins --show
"""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

from common import paths

PINS_FILE = paths.THIRDPARTY / "audio.cpp-drama3" / "pins.json"
# pin name -> path relative to paths.THIRDPARTY
FILES = {
    "audiocpp_cli": "audio.cpp-drama3/app/audiocpp_cli",
    "audiocpp_server": "audio.cpp-drama3/app/audiocpp_server",
    "fish_drama3_spec": "audio.cpp-drama3/model_specs/fish_drama3.json",
    "libcudart": "audio.cpp-bin/runtime/libcudart.so.13",
    "libcublas": "audio.cpp-bin/runtime/libcublas.so.13",
    "libcublasLt": "audio.cpp-bin/runtime/libcublasLt.so.13",
    "libcufft": "audio.cpp-bin/runtime/libcufft.so.12",
}


def load(path: Path | None = None) -> dict[str, dict]:
    target = Path(path) if path is not None else PINS_FILE
    if not target.is_file():
        return {}
    try:
        return json.loads(target.read_text(encoding="utf-8"))
    except ValueError:
        return {}


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def write(root: Path | None = None, path: Path | None = None) -> dict[str, dict]:
    base = Path(root) if root is not None else paths.THIRDPARTY
    pins = {}
    for name, rel in FILES.items():
        file = base / rel
        if not file.is_file():
            raise FileNotFoundError(f"cannot pin {name}: {file} does not exist (build first)")
        pins[name] = {"bytes": file.stat().st_size, "sha256": sha256(file)}
    target = Path(path) if path is not None else PINS_FILE
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(pins, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return pins


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--write", action="store_true")
    group.add_argument("--show", action="store_true")
    args = parser.parse_args(argv)
    pins = write() if args.write else load()
    for name, entry in sorted(pins.items()):
        print(f"{name:<18}{entry['bytes']:>12}  {entry['sha256']}")
    if not pins:
        print("no pins.json: the built-in constants are used")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
