"""Repair round R1: measured word reliability from ALL rendered takes (read-only, CPU).

For every take of ``state/review/candidates.json`` the words of the intended text are compared with the machine transcript;
the table ``state/repair/r1/word_stats.tsv`` (word, takes, heard, rate) tells the authors which Hungarian words Drama 3 says
reliably and which it does not - measured on our own takes, not guessed (the old pron_dictionary still marks 'nyomás' OK from a
model guess although it was missed in 417 takes).

    python -m run.repair_wordstats
"""

from __future__ import annotations

import csv
import json
from pathlib import Path

from run import repair_format as rf


def stats(cands: dict) -> dict[str, tuple[int, int]]:
    """{word: (takes that contain it, takes in which the transcript contains it)}."""
    out: dict[str, list[int]] = {}
    for ce in cands.values():
        for t in ce.get("takes", []):
            hyp = t.get("hyp")
            if hyp is None:
                continue
            heard = set(rf.norm(hyp).split())
            for w in dict.fromkeys(rf.norm(t.get("text", "")).split()):
                rec = out.setdefault(w, [0, 0])
                rec[0] += 1
                rec[1] += 1 if w in heard else 0
    return {w: (a, b) for w, (a, b) in out.items()}


def unreliable(st: dict[str, tuple[int, int]], min_takes: int = 20, max_rate: float = 0.35) -> list[str]:
    return sorted(w for w, (n, h) in st.items() if n >= min_takes and h / n <= max_rate)


def write(st: dict[str, tuple[int, int]], path: Path) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh, delimiter="\t")
        w.writerow(["word", "takes", "heard", "rate"])
        for word, (n, h) in sorted(st.items(), key=lambda kv: (-kv[1][0], kv[0])):
            w.writerow([word, n, h, f"{h / n:.2f}"])


def load(path: Path) -> dict[str, tuple[int, int]]:
    out = {}
    if Path(path).is_file():
        for r in csv.DictReader(Path(path).open(encoding="utf-8"), delimiter="\t"):
            out[r["word"]] = (int(r["takes"]), int(r["heard"]))
    return out


def main() -> int:
    from common import paths
    cands = json.loads((paths.STATE / "review" / "candidates.json").read_text(encoding="utf-8"))
    st = stats(cands)
    out = paths.STATE / "repair" / "r1" / "word_stats.tsv"
    write(st, out)
    bad = unreliable(st)
    print(f"{len(st)} words from {sum(n for n, _ in st.values())} word occurrences -> {out}; unreliable (>=20 takes, heard <=35%): {len(bad)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
