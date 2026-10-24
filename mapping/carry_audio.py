"""Emit only wordless carry-over audio, unchanged and in the original layout.

Run ``python -m mapping.carry_audio`` to copy selected clips, or add ``--verify``
to check existing outputs without repairing them. Translation packages are never
read or regenerated. The extraction manifest authenticates every source clip.
"""

from __future__ import annotations

import argparse
import collections
import csv
from datetime import datetime, timezone
import os
from pathlib import Path, PurePosixPath
import sys
import zlib


def _under(root: Path, relative: str) -> Path:
    parts = PurePosixPath(relative)
    if (not relative or parts.is_absolute() or ".." in parts.parts
            or "\\" in relative or not parts.parts):
        raise ValueError(f"invalid carry-over path: {relative!r}")
    path = root / relative
    if not path.resolve().is_relative_to(root.resolve()):
        raise ValueError(f"carry-over path escapes its root: {relative!r}")
    return path


def carry_one(relative: str, size: int, crc: int, *,
              input_root: Path = Path("input"),
              output_root: Path = Path("output"),
              staging_root: Path = Path("bin/staging/carry_audio"),
              verify: bool = False) -> str:
    """Copy one manifest-verified original, or verify without writing audio."""
    source = _under(input_root, relative)
    target = _under(output_root, relative)
    staged = _under(staging_root, relative)
    original = source.read_bytes()
    if (len(original), zlib.crc32(original)) != (size, crc):
        raise ValueError(f"source differs from extraction manifest: {relative}")
    if target.exists() and target.read_bytes() == original:
        return "kept"
    if verify:
        if not target.exists():
            raise FileNotFoundError(f"missing carry-over output: {relative}")
        raise ValueError(f"carry-over output differs from original: {relative}")
    staged.parent.mkdir(parents=True, exist_ok=True)
    target.parent.mkdir(parents=True, exist_ok=True)
    try:
        staged.write_bytes(original)
        if staged.read_bytes() != original:
            raise ValueError(f"staged carry-over differs from original: {relative}")
        os.replace(staged, target)
    finally:
        staged.unlink(missing_ok=True)
    if target.read_bytes() != original:
        raise ValueError(f"written carry-over differs from original: {relative}")
    return "copied"


def selected() -> list[tuple[str, int, int]]:
    """Bind canonical carry decisions to the game's extracted audio manifest."""
    from mapping import context, roster, text_sources
    from mapping.build_lines import classify_verdict

    with open("mapping/manifest_audio.tsv", encoding="utf-8", newline="") as handle:
        manifest = {row["path"]: (int(row["bytes"]), int(row["crc32"], 16))
                    for row in csv.DictReader(handle, delimiter="\t")}
    result = []
    for relative, record in sorted(text_sources.load().items()):
        spoken, _ = context.split_annotation(record.text)
        if classify_verdict(roster.classify(relative), record, spoken) != "carry":
            continue
        path = f"sound/vo/{relative}"
        if path not in manifest:
            raise ValueError(f"carry decision is absent from extraction manifest: {path}")
        size, crc = manifest[path]
        result.append((path, size, crc))
    return result


def _record(level: str, message: str) -> None:
    print(message)
    with open("log.txt", "a", encoding="utf-8") as handle:
        handle.write(f"[{datetime.now(timezone.utc).isoformat()}] "
                     f"[carry-audio] [T6.8] [{level}] {message}\n")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--verify", action="store_true")
    options = parser.parse_args(argv)
    try:
        items = selected()
        counts: collections.Counter[str] = collections.Counter()
        for relative, size, crc in items:
            counts[carry_one(relative, size, crc, verify=options.verify)] += 1
    except (OSError, ValueError) as error:
        _record("FAIL", str(error))
        return 1
    _record("PASS", f"carry_clips={len(items)} copied={counts['copied']} "
            f"kept={counts['kept']} verify_only={options.verify}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
