"""Automatic word verdicts for the chunks the model-based review has not covered (pipeline v3 phase 1, no LLM needed).

Own reliable measurement (>= 20 takes) decides; otherwise the mean P of the 8 measured neighbours (same endings/beginnings):
>= 0.80 OK, 0.60-0.80 RISK, < 0.60 SWAP (blind calibration on 285 measured words: mean < 0.6 is 89 % precise, mean < 0.8 recalls 79 %).
Rows carry reason NEIGH / MEASURED and an empty swaps field; swaps for the high-impact words are added separately.

    python -m run.pron_v3_auto   ->  fills every missing state/review/pron_v3/out/chunk_NNN.tsv
"""
from __future__ import annotations

import csv
import os
import re
from pathlib import Path

from common import paths

IN = paths.STATE / "review" / "pron_v3" / "in"
OUT = paths.STATE / "review" / "pron_v3" / "out"
HEADER = ["id", "word", "predicted_sound", "verdict", "reason", "swaps", "note"]


def verdict(row: dict) -> tuple[str, str, str]:
    """(verdict, reason, note)."""
    if row["p_measured"] not in ("", "-"):
        p = float(row["p_measured"])
        return ("OK" if p >= 0.70 else "RISK" if p >= 0.45 else "SWAP"), "MEASURED", f"p={p:.2f}"
    ps = [float(x) for x in re.findall(r"P=([0-9.]+)", row["neighbours"])]
    if not ps:
        return "RISK", "NEIGH", "no neighbours"
    mean = sum(ps) / len(ps)
    return ("OK" if mean >= 0.80 else "RISK" if mean >= 0.60 else "SWAP"), "NEIGH", f"auto: neighbours mean P={mean:.2f}"


def run(inn: Path = IN, out: Path = OUT) -> list[str]:
    out.mkdir(parents=True, exist_ok=True)
    made = []
    for chunk in sorted(inn.glob("chunk_*.tsv")):
        target = out / chunk.name
        if target.exists():
            continue
        rows = list(csv.DictReader(chunk.open(encoding="utf-8"), delimiter="\t"))
        tmp = target.with_name(target.name + ".tmp")
        with tmp.open("w", encoding="utf-8", newline="") as fh:
            w = csv.writer(fh, delimiter="\t", lineterminator="\n")
            w.writerow(HEADER)
            for r in rows:
                v, reason, note = verdict(r)
                w.writerow([r["id"], r["word"], "", v, reason, "", note])
        os.replace(tmp, target)
        made.append(chunk.name)
    return made


if __name__ == "__main__":
    print(f"{len(run())} chunks written")
