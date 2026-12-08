"""Pipeline v3 live swap learning: the production run measures whether each word swap really helps on Drama 3.

Takes A-E carry the original word, takes F-J its swap.  After every finished batch, for every swapped word the hit rate of the original
word (A-E) and of the swap (F-J) is counted, where a take is "right" only when EVERY listener hears the word (Whisper ``hyp`` and the
language-model-free CTC listener ``lit``; Whisper repairs a mispronounced word from context, e.g. nier -> nyer, the CTC one does not).
A swap that is proven not better (or an original that is already fine) is dropped for the following batches; the next candidate of the
word is tried instead.  Dropped swaps leave the F-J takes with the original text (they then differ from A-E by seed only).
"""
from __future__ import annotations

import json
import os
import unicodedata
from pathlib import Path

MIN_TAKES = 12          # takes per side before a swap may be dropped
GAIN = 0.15             # a swap must beat the original by this much to be proven better (only "worse / no gain" are dropped)
ORIG_OK = 0.85          # the original word is already said right: swapping is pointless


def _fold(text: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", text.lower()) if unicodedata.category(c) != "Mn")


def _slip(n: int) -> int:
    """Allowed letter errors for a word of n letters: none up to 6 (one wrong letter IS the Drama 3 mistake: nyer -> nier), then 1, then 2."""
    return 0 if n <= 6 else 1 if n <= 9 else 2


def _edit(a: str, b: str) -> int:
    prev = list(range(len(b) + 1))
    for i, x in enumerate(a, 1):
        cur = [i]
        for j, y in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (x != y)))
        prev = cur
    return prev[-1]


def word_hit(hyp: str, target: str) -> bool:
    """The target word (or phrase) is in the transcript: accents folded, letter slips only for long words."""
    h, t = _fold(hyp).split(), _fold(target).split()
    if not t:
        return False
    return any(all(_edit(a, b) <= _slip(len(b)) for a, b in zip(h[i:i + len(t)], t)) for i in range(len(h) - len(t) + 1))


def take_hit(v: dict, target: str) -> bool:
    return word_hit(v.get("hyp", ""), target) and (word_hit(v["lit"], target) if "lit" in v else True)


def decide(p_orig: float, p_swap: float, n_orig: int, n_swap: int) -> str:
    if min(n_orig, n_swap) < MIN_TAKES:
        return "undecided"
    if p_orig >= ORIG_OK:
        return "drop_original_ok"
    if p_swap < p_orig:
        return "drop_worse"
    return "keep" if p_swap - p_orig >= GAIN else "drop_no_gain"


class SwapState:
    """Base candidates (word -> [swap, ...], first = default) plus the live statistics in ``stats_path``."""

    def __init__(self, candidates: dict[str, list[str]], stats_path: Path):
        self.candidates, self.path = candidates, Path(stats_path)
        self.stats: dict[str, dict] = json.loads(self.path.read_text(encoding="utf-8")) if self.path.is_file() else {}

    @staticmethod
    def key(word: str, swap: str) -> str:
        return f"{word.lower()}|{swap.lower()}"

    def verdict(self, word: str, swap: str) -> str:
        s = self.stats.get(self.key(word, swap))
        if not isinstance(s, dict):
            return "undecided"
        return decide(s["o"] / s["on"] if s["on"] else 0.0, s["s"] / s["sn"] if s["sn"] else 0.0, s["on"], s["sn"])

    def current(self) -> dict[str, str]:
        """word -> the first candidate that has not been dropped."""
        out = {}
        for word, cands in self.candidates.items():
            for swap in cands:
                if not self.verdict(word, swap).startswith("drop"):
                    out[word] = swap
                    break
        return out

    def record(self, applied: dict[str, list[tuple[str, str]]], scored: dict[str, dict], batch_id: str | None = None) -> None:
        """``applied`` = {line_id: [(old, new), ...]} the swaps used in the F-J text of the batch; ``scored`` = the gate results.
        A batch is counted once (a re-run after a crash must not double the numbers)."""
        done = self.stats.setdefault("_batches", [])
        if batch_id is not None:
            if batch_id in done:
                return
            done.append(batch_id)
        for lid, changes in applied.items():
            for old, new in changes:
                s = self.stats.setdefault(self.key(old, new), {"o": 0, "on": 0, "s": 0, "sn": 0})
                for lab in "ABCDE":
                    v = scored.get(f"{lid}~{lab}")
                    if v and v.get("verdict") in ("ok", "bad"):
                        s["on"] += 1
                        s["o"] += int(take_hit(v, old))
                for lab in "FGHIJ":
                    v = scored.get(f"{lid}~{lab}")
                    if v and v.get("verdict") in ("ok", "bad"):
                        s["sn"] += 1
                        s["s"] += int(take_hit(v, new))
        self.save()

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_name(self.path.name + ".tmp")
        tmp.write_text(json.dumps(self.stats, ensure_ascii=False, indent=1), encoding="utf-8")
        os.replace(tmp, self.path)

    def report(self) -> list[dict]:
        out = []
        for k, s in sorted(self.stats.items()):
            if k.startswith("_"):
                continue
            w, sw = k.split("|", 1)
            out.append({"word": w, "swap": sw, "p_orig": round(s["o"] / s["on"], 3) if s["on"] else None,
                        "p_swap": round(s["s"] / s["sn"], 3) if s["sn"] else None, "n": [s["on"], s["sn"]], "verdict": self.verdict(w, sw)})
        return out
