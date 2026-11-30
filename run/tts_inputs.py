"""The exact text Drama 3 receives for every tts row (``state/review/tts_input.tsv``), for the review dashboard.

Same code path as ``run.tts_batch`` (``line_text``: tts_text + approved lexicon respellings; two-voice rows:
``two_voice.rewrite_markers`` with the row's own slot).  Rewritten after every translation change
(``run.emotion_tags apply`` calls it).

    python -m run.tts_inputs
"""
from __future__ import annotations

import csv
import os
import tempfile
from pathlib import Path

from common import paths
from pipeline import two_voice
from run.tts_batch import line_text, read_rows, row_key


def tts_input(row: dict) -> str:
    text = line_text(row)
    if two_voice.has_markers(text):
        own = two_voice.primary_name(text)
        text = two_voice.rewrite_markers(text, two_voice.slot_for(own) if own else None)
    return text


def main() -> int:
    rows = [(row_key(r), tts_input(r)) for r in read_rows(paths.STATE / "lines.tsv") if r.get("rule") == "tts"]
    target = Path(paths.STATE) / "review" / "tts_input.tsv"
    handle, name = tempfile.mkstemp(dir=target.parent, suffix=".tmp")
    with os.fdopen(handle, "w", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh, delimiter="\t", lineterminator="\n", quoting=csv.QUOTE_MINIMAL)
        w.writerow(("id", "tts_input"))
        w.writerows(rows)
    os.replace(name, target)
    print(f"tts inputs: {len(rows)} -> {target}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
