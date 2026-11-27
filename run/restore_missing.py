"""Put a take back for every clip whose final WAV is missing (read: a retake died after the old take was set aside).

    python -m run.restore_missing [--speaker S | --all] [--dry-run]

``run/tts_batch.py`` moves the current take to ``<wav dir>/_takes/<stem>.attempt<N>[-k].wav`` before it synthesises a
retake; when the engine then cannot render the line the clip has NO final file.  This restores the best archived
take: the one whose attempt has the lowest error in ``state/tts_verify/<speaker>.tsv`` (unverified takes rank by the
highest attempt number).  Nothing is deleted; only run it while no retake is running.
"""

from __future__ import annotations

import argparse
import csv
import os
import re
from pathlib import Path

from common import paths
from run import tts_batch as batch

ARCHIVE = re.compile(r"\.attempt(\d+)(?:-\d+)?$")


def verify_errors(speaker: str) -> dict[tuple[str, int], float]:
    table = paths.STATE / "tts_verify" / f"{speaker}.tsv"
    errors: dict[tuple[str, int], float] = {}
    if table.is_file():
        with table.open(encoding="utf-8", newline="") as fh:
            for row in csv.DictReader(fh, delimiter="\t"):
                try:
                    errors[(row["id"], int(row["attempt"]))] = float(row["wer"])
                except (KeyError, ValueError):
                    pass
    return errors


def candidates(target: Path) -> list[tuple[int, Path]]:
    folder = target.parent / batch.TAKES_DIR
    found = []
    if folder.is_dir():
        for path in folder.iterdir():
            match = ARCHIVE.search(path.stem)
            if match and path.stem[:match.start()] == target.stem and path.suffix == target.suffix:
                found.append((int(match.group(1)), path))
    return found


def restore_speaker(speaker: str, *, dry_run: bool = False, tts_root: Path | None = None) -> tuple[int, list[str]]:
    errors = verify_errors(speaker)
    restored, unresolved = 0, []
    for row in batch.read_rows(paths.STATE / "lines.tsv"):
        if row["speaker"] != speaker or not batch.is_speech_tts(row):
            continue
        target = batch.output_path(speaker, row["path"], tts_root)
        if target.is_file():
            continue
        options = candidates(target)
        if not options:
            unresolved.append(row["id"])
            continue
        # best verified error first, then the highest attempt number
        options.sort(key=lambda item: (errors.get((row["id"], item[0]), 99.0), -item[0]))
        if not dry_run:
            os.replace(options[0][1], target)
        restored += 1
    return restored, unresolved


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--speaker")
    group.add_argument("--all", action="store_true")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)
    speakers = (sorted({r["speaker"] for r in batch.read_rows(paths.STATE / "lines.tsv") if batch.is_speech_tts(r)})
                if args.all else [args.speaker])
    total = 0
    for speaker in speakers:
        restored, unresolved = restore_speaker(speaker, dry_run=args.dry_run)
        total += restored
        if restored or unresolved:
            print(f"{speaker:<14} restored={restored} no_archive={len(unresolved)} {unresolved[:5]}")
    print(f"total restored: {total}{' (dry run)' if args.dry_run else ''}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
