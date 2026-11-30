"""Carry hand-reviewed tags to identical lines (same speaker, same Hungarian text): MvM / alternate recordings repeat
the stock lines word for word.  Writes ``state/review/emotion/proposals/manual_prop.tsv``.

    python -m run.propagate_manual
"""
from __future__ import annotations

import csv

from run.emotion_tags import ROOT, plain
from run.tts_batch import read_rows


def main() -> int:
    manual = {}
    for f in sorted((ROOT / "proposals").glob("manual_full_*.tsv")):
        for r in read_rows(f):
            manual[r["id"]] = r["new_tts_text"]
    rows = [r for f in sorted((ROOT / "chunks").glob("*.tsv")) for r in read_rows(f)]
    by_text = {}
    for r in rows:
        if r["id"] in manual:
            by_text[(r["id"].split("-")[0], plain(r["hungarian"]).lower())] = manual[r["id"]]
    out = []
    for r in rows:
        if r["id"] in manual:
            continue
        hit = by_text.get((r["id"].split("-")[0], plain(r["hungarian"]).lower()))
        if hit and hit != r["tts_text"]:
            out.append((r["id"], hit, "", "same line as a hand-reviewed one"))
    with (ROOT / "proposals" / "manual_prop.tsv").open("w", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh, delimiter="\t", lineterminator="\n")
        w.writerow(("id", "new_tts_text", "new_hungarian", "reason"))
        w.writerows(out)
    print(f"propagated: {len(out)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
