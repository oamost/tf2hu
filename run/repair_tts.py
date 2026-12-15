"""Repair round TTS: like run.v3_tts, but every take (A-T) is a DIFFERENT text, so all takes share the baseline sampling profile.

run.v3_tts widens the sampling (and drops the English reference clip) on later labels to make takes of the SAME text differ.  In a repair
round the variants already differ in words and tags, so the safe baseline (temperature 1.0, with the English reference) is used for all 20
labels; the seed still differs per take (``<id>~<label>``).  ``synthesize`` is the v3 one (bisects dead engine calls).
"""

from __future__ import annotations

from pathlib import Path

from run import v3_tts
from run.tts_batch import _plan_rows

synthesize = v3_tts.synthesize


def plan_takes(batch_rows: list[dict], speaker: str, takes: list[tuple[str, str]],
               raw_root: Path, english: dict, input_root: Path | None = None, table=()) -> list[dict]:
    plans = []
    for label, field in takes:
        for row in batch_rows:
            copy = {**row, "id": f"{row['id']}~{label}", "tts_text": row.get(field) or row.get("tts_text") or ""}
            for plan in _plan_rows([copy], speaker, 0, Path(raw_root) / label, input_root, english, table):
                plan["line_id"] = row["id"]
                plan["label"] = label
                v3_tts._apply_profile(plan, "A")            # baseline profile for every label
                plans.append(plan)
    return plans
