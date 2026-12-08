"""Split the whole Hungarian word list into review chunks with measured neighbours (pipeline v3, phase 1).

    python -m run.pron_v3_chunks   ->  state/review/pron_v3/in/chunk_NNN.tsv   (id, word, lines, takes, p_measured, neighbours)

Every unique word of the translation gets a verdict; each chunk is small enough for one worker pass.
Neighbours = measured words (>= 10 takes) sharing the longest ending/beginning, never the word itself.
"""
from __future__ import annotations

import csv
import os
from pathlib import Path

from common import paths

CHUNK = 100
LEX = paths.STATE / "review" / "d3_pronunciation.tsv"
OUT = paths.STATE / "review" / "pron_v3" / "in"


def load() -> tuple[list[dict], list[tuple]]:
    rows = list(csv.DictReader(LEX.open(encoding="utf-8"), delimiter="\t"))
    meas = []
    for r in rows:
        if r["basis"] == "measured":
            try:
                if int(r["takes"]) >= 10:
                    meas.append((r["word"], float(r["p_correct"]), r["mishearing"][:20], int(r["takes"])))
            except ValueError:
                pass
    return rows, meas


def neighbours(word: str, meas: list[tuple], k: int = 8) -> str:
    sc = []
    for m, p, h, t in meas:
        if m == word:
            continue
        n = min(len(word), len(m))
        s = 0
        while s < n and word[-1 - s] == m[-1 - s]:
            s += 1
        pre = 0
        while pre < n and word[pre] == m[pre]:
            pre += 1
        sc.append((s * 2 + pre + min(t, 200) / 400, m, p, h))
    sc.sort(reverse=True)
    return " ; ".join(f"{m} P={p:.2f}" + (f" heard '{h}'" if p < 0.6 and h else "") for _, m, p, h in sc[:k])


def main() -> None:
    rows, meas = load()
    rows = [r for r in rows if r["word"] and int(r["lines"] or 0) > 0]
    rows.sort(key=lambda r: -int(r["lines"]))        # frequent words first: the most lines profit earliest
    OUT.mkdir(parents=True, exist_ok=True)
    for f in OUT.glob("chunk_*.tsv"):
        f.unlink()
    n = 0
    for c in range(0, len(rows), CHUNK):
        part = rows[c:c + CHUNK]
        tmp = OUT / f"chunk_{c // CHUNK:03d}.tsv.tmp"
        with tmp.open("w", encoding="utf-8", newline="") as fh:
            w = csv.writer(fh, delimiter="\t", lineterminator="\n")
            w.writerow(["id", "word", "lines", "takes", "p_measured", "neighbours"])
            for i, r in enumerate(part):
                pm = r["p_correct"] if r["basis"] == "measured" and int(r["takes"] or 0) >= 20 else "-"
                w.writerow([f"{c + i:05d}", r["word"], r["lines"], r["takes"], pm, neighbours(r["word"], meas)])
        os.replace(tmp, OUT / f"chunk_{c // CHUNK:03d}.tsv")
        n += 1
    print(f"{len(rows)} words in {n} chunks -> {OUT}")


if __name__ == "__main__":
    main()
