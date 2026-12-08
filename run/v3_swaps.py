"""Pipeline v3 live swap learning: the production run measures whether each word swap really helps on Drama 3.

Every take carries its own variant of the line (original word or one of its swap candidates; run.v3_plan.take_variants).  After every finished batch, for every swapped word the hit rate of the original
word (A-E) and of the swap (F-J) is counted, where a take is "right" only when EVERY listener hears the word (Whisper ``hyp`` and the
language-model-free CTC listener ``lit``; Whisper repairs a mispronounced word from context, e.g. nier -> nyer, the CTC one does not).
A swap that is proven not better (or an original that is already fine) is dropped for the following batches; the next candidate of the
word is tried instead.  Dropped swaps leave the F-J takes with the original text (they then differ from A-E by seed only).
"""
from __future__ import annotations

import json
import os
from pathlib import Path

from common.hu_phon import phon_words

MIN_TAKES = 12          # takes per side before a swap may be dropped
GAIN = 0.15             # a swap must beat the original by this much to be proven better (only "worse / no gain" are dropped)
ORIG_OK = 0.85          # the original word is already said right: swapping is pointless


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


def _close(heard: str, target: str) -> bool:
    """Same word: the first sound must match (Drama 3's typical slip: gép -> kép, nyer -> nier), long words may differ elsewhere."""
    return bool(heard) and heard[0] == target[0] and _edit(heard, target) <= _slip(len(target))


def word_hit(hyp: str, target: str) -> bool:
    """The target word (or phrase) is in the transcript, compared by SOUND (common.hu_phon: tolja = tojja, but kém != kem),
    letter slips allowed only for long words."""
    h, t = phon_words(hyp), phon_words(target)
    if not t:
        return False
    if any(all(_close(a, b) for a, b in zip(h[i:i + len(t)], t)) for i in range(len(h) - len(t) + 1)):
        return True
    # word boundaries are the listener's choice: "nehéz fiú" is the compound "nehézfiú" said right
    whole = "".join(t)
    for i in range(len(h)):
        for j in range(i + 1, min(len(h), i + len(t) + 2) + 1):
            if _close("".join(h[i:j]), whole):
                return True
    return False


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

    def __init__(self, candidates: dict[str, list], stats_path: Path):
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

    def current(self) -> dict[str, tuple[str, str]]:
        """word -> (swap, unless) of the first candidate that has not been dropped (candidates may be plain strings)."""
        out = {}
        for word, cands in self.candidates.items():
            for cand in cands:
                swap, unless = (cand, "") if isinstance(cand, str) else cand
                if not self.verdict(word, swap).startswith("drop"):
                    out[word] = (swap, unless)
                    break
        return out

    def options(self) -> dict[str, list[tuple[str, str]]]:
        """word -> [(swap, unless), ...]: every candidate that has not been dropped (ten takes spread over them)."""
        out = {}
        for word, cands in self.candidates.items():
            keep = []
            for cand in cands:
                swap, unless = (cand, "") if isinstance(cand, str) else cand
                if not self.verdict(word, swap).startswith("drop"):
                    keep.append((swap, unless))
            if keep:
                out[word] = keep
        return out

    @staticmethod
    def _normalise(applied: dict) -> dict[str, dict]:
        """The batch record per line: {"words": {old: [candidates]}, "takes": {label: [[old, new], ...]}}.  The legacy form
        {line: [(old, new), ...]} means A-E original, F-J swapped."""
        out = {}
        for lid, info in applied.items():
            if isinstance(info, dict):
                out[lid] = info
                continue
            words: dict[str, list] = {}
            for old, new in info:
                words.setdefault(old.lower(), [])
                if new not in words[old.lower()]:
                    words[old.lower()].append(new)
            out[lid] = {"words": words, "takes": {**{lab: [] for lab in "ABCDE"}, **{lab: [list(c) for c in info] for lab in "FGHIJ"}}}
        return out

    def record(self, applied: dict, scored: dict[str, dict], batch_id: str | None = None) -> None:
        """``applied`` = {line_id: {"words": {old: [candidates]}, "takes": {label: [[old, new], ...]}}} (legacy: {line_id: [(old, new)]});
        ``scored`` = the gate results.  For every candidate of every swappable word the takes that kept the original word are the
        original side and the takes that used that candidate the swap side.  A batch is counted once (a re-run after a crash must
        not double the numbers)."""
        done = self.stats.setdefault("_batches", [])
        if batch_id is not None:
            if batch_id in done:
                return
            done.append(batch_id)
        for lid, info in self._normalise(applied).items():
            takes = info["takes"]
            for old, cands in info["words"].items():
                original = [lab for lab, ch in takes.items() if not any(o.lower() == old.lower() for o, _ in ch)]
                for new in cands:
                    s = self.stats.setdefault(self.key(old, new), {"o": 0, "on": 0, "s": 0, "sn": 0})
                    for lab in original:
                        v = scored.get(f"{lid}~{lab}")
                        if v and v.get("verdict") in ("ok", "bad"):
                            s["on"] += 1
                            s["o"] += int(take_hit(v, old))
                    for lab, ch in takes.items():
                        if any(o.lower() == old.lower() and n.lower() == new.lower() for o, n in ch):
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


def rebuild(stats_path: Path, batches_root: Path) -> SwapState:
    """Recount the statistics from every finished batch (after a change of the matching rule)."""
    st = SwapState({}, stats_path)
    st.stats = {}
    for ready in sorted(Path(batches_root).glob("*/ready.done")):
        wd = ready.parent
        sw, gate = wd / "variants.json", wd / "gate.json"
        if not sw.is_file():
            sw = wd / "swapped.json"                                    # legacy batches: F-J swapped only
        if sw.is_file() and gate.is_file():
            applied = json.loads(sw.read_text(encoding="utf-8"))
            st.record(applied, json.loads(gate.read_text(encoding="utf-8")), wd.name)
    st.save()
    return st


if __name__ == "__main__":
    import sys
    from common import paths
    if sys.argv[1:] == ["rebuild"]:
        s = rebuild(paths.STATE / "v3" / "swap_stats.json", paths.DATA / "v3" / "batches")
        for r in s.report():
            print(r)
