"""Merge the per-chunk word verdicts (pipeline v3 phase 1) into state/review/pron_v3/words.tsv.

``merge`` refuses (``Incomplete``) when any chunk output is missing, any input word has no output row or any row has no verdict,
so the text phase can only be marked done when EVERY unique word of the translation has a verdict.
"""
from __future__ import annotations

import csv
import os
from pathlib import Path

from common import paths

IN = paths.STATE / "review" / "pron_v3" / "in"
OUT = paths.STATE / "review" / "pron_v3" / "out"
WORDS = paths.STATE / "review" / "pron_v3" / "words.tsv"
VERDICTS = ("OK", "RISK", "SWAP")
HEADER = ["id", "word", "predicted_sound", "verdict", "reason", "swaps", "note"]


class Incomplete(Exception):
    """The word review is not complete."""


def _rows(path: Path) -> list[dict]:
    return list(csv.DictReader(path.open(encoding="utf-8"), delimiter="\t"))


def progress(inn: Path = IN, out: Path = OUT) -> tuple[int, int]:
    chunks = sorted(inn.glob("chunk_*.tsv"))
    return sum(1 for c in chunks if (out / c.name).is_file()), len(chunks)


def merge(inn: Path = IN, out: Path = OUT, dest: Path = WORDS) -> int:
    merged = []
    for chunk in sorted(inn.glob("chunk_*.tsv")):
        target = out / chunk.name
        if not target.is_file():
            raise Incomplete(f"missing output {target.name}")
        got = {r["word"]: r for r in _rows(target)}
        for r in _rows(chunk):
            g = got.get(r["word"])
            if g is None:
                raise Incomplete(f"{chunk.name}: no row for word {r['word']!r}")
            if g["verdict"] not in VERDICTS:
                raise Incomplete(f"{chunk.name}: word {r['word']!r} has no valid verdict ({g['verdict']!r})")
            merged.append([g.get(h, "") for h in HEADER])
    tmp = dest.with_name(dest.name + ".tmp")
    dest.parent.mkdir(parents=True, exist_ok=True)
    with tmp.open("w", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh, delimiter="\t", lineterminator="\n")
        w.writerow(HEADER)
        w.writerows(merged)
    os.replace(tmp, dest)
    return len(merged)


def verdicts(path: Path = WORDS) -> dict[str, tuple[str, list[str]]]:
    """word -> (verdict, [swaps])."""
    return {r["word"]: (r["verdict"], [s for s in r["swaps"].split("||") if s.strip()]) for r in _rows(path)}
