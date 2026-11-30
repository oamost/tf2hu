"""Drama 3 Hungarian pronunciation dictionary: every word of the translations with P(Drama 3 says it right).

Owner 2026-11-30: one rich table (thousands of words) with the probability that Drama 3 pronounces the word correctly,
so the line review and every later rewrite can avoid risky words.

* measured: from every ASR transcript of every take (``run.emotion_tags.word_difficulty``: takes, takes heard right);
* prior: words with few or no takes get the mean of the measured words that share their TRAITS (final letter class,
  Hungarian digraphs s/sz/gy/ny/ty/cs/zs, length band); p = (right + K * prior) / (takes + K) (shrinkage, K = 4).

Caveat: "heard right" comes from ASR (generic + Hungarian Whisper), so names and rare words look worse than they sound;
``basis`` and ``takes`` show how much evidence a row has.

    python -m run.d3_lexicon   ->  state/review/d3_pronunciation.tsv
"""
from __future__ import annotations

import collections
import csv
import os
import re
import tempfile
from pathlib import Path

from common import paths
from run.emotion_tags import word_difficulty
from run.tts_batch import read_rows

K = 4.0
WORD = re.compile(r"[a-záéíóöőúüű]+")
DIGRAPHS = ("dzs", "cs", "dz", "gy", "ly", "ny", "sz", "ty", "zs")
HEADER = ("word", "lines", "takes", "heard_right", "p_correct", "basis", "mishearing", "traits")


def traits(word: str) -> tuple[str, ...]:
    """Spelling traits that predict Drama 3 trouble (the final letter class matters most: -c was right in 27 %)."""
    end = next((d for d in DIGRAPHS if word.endswith(d)), word[-1:])
    found = []
    rest = word
    for d in DIGRAPHS:
        if d in rest:
            found.append(d)
            rest = rest.replace(d, " ")
    if "s" in rest:
        found.append("s")          # a plain s (= sh): Drama 3 often says sz
    if "c" in rest:
        found.append("c")
    band = "short" if len(word) <= 3 else "mid" if len(word) <= 7 else "long" if len(word) <= 11 else "compound"
    return (f"end:{end}", band, *sorted(set(found)))


def build(state: Path, translation: Path) -> list[tuple]:
    diff = word_difficulty(state)
    lines = collections.Counter()
    for table in sorted(translation.glob("*.tsv")):
        for row in read_rows(table):
            lines.update(set(WORD.findall((row.get("hungarian") or "").lower())))
    words = set(lines) | {w for w, (n, _, _) in diff.items() if n >= 3}
    # trait priors from well-measured words
    sums: dict[str, list[float]] = collections.defaultdict(lambda: [0.0, 0.0])
    measured = {w: v for w, v in diff.items() if v[0] >= 5}
    for w, (n, ok, _) in measured.items():
        for t in traits(w):
            sums[t][0] += ok / n
            sums[t][1] += 1
    overall = sum(ok / n for n, ok, _ in measured.values()) / max(1, len(measured))

    def prior(w: str) -> float:
        vals = [sums[t][0] / sums[t][1] for t in traits(w) if sums[t][1] >= 20]
        if not vals:
            return overall
        return min(vals) * 0.6 + (sum(vals) / len(vals)) * 0.4      # the weakest trait dominates

    rows = []
    for w in sorted(words):
        n, ok, heard = diff.get(w, (0, 0, ""))
        pr = prior(w)
        p = (ok + K * pr) / (n + K)
        basis = "measured" if n >= 5 else "mixed" if n else "prior"
        rows.append((w, lines.get(w, 0), n, ok, f"{p:.3f}", basis, heard if n else "", " ".join(traits(w))))
    rows.sort(key=lambda r: (float(r[4]), -r[1]))
    return rows


def load(path: Path | None = None) -> dict[str, float]:
    """word -> p_correct (empty when the table was not built yet)."""
    path = Path(path) if path is not None else paths.STATE / "review" / "d3_pronunciation.tsv"
    return {r["word"]: float(r["p_correct"]) for r in read_rows(path)} if path.is_file() else {}


def main() -> int:
    rows = build(Path(paths.STATE), paths.ROOT / "translation")
    target = Path(paths.STATE) / "review" / "d3_pronunciation.tsv"
    handle, name = tempfile.mkstemp(dir=target.parent, suffix=".tmp")
    with os.fdopen(handle, "w", encoding="utf-8", newline="") as stream:
        w = csv.writer(stream, delimiter="\t", lineterminator="\n")
        w.writerow(HEADER)
        w.writerows(rows)
    os.replace(name, target)
    risky = [r for r in rows if float(r[4]) < 0.6 and r[1] > 0]
    print(f"words {len(rows)} (measured {sum(r[5] == 'measured' for r in rows)}, prior only {sum(r[5] == 'prior' for r in rows)}); "
          f"risky (p < 0.6) used in lines: {len(risky)} -> {target}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
