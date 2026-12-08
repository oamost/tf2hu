"""Pipeline v3 swap clinic: measure every approved word swap on Drama 3 V2 before it is used for the F-J takes.

For each swap (word -> replacement) pick up to ``per_swap`` real lines (short, different speakers) that contain the word, render each line
``seeds`` times with the ORIGINAL text and ``seeds`` times with ONLY that word swapped, run the Whisper gate, and count how often the target
word (or its replacement) is heard correctly.  A swap is kept only when it is proven better; the rest falls back to the original word
(the F-J takes then differ from A-E by seed only).  Result: state/v3/clinic.tsv and state/v3/swaps_final.tsv (read by run.v3_main).
"""
from __future__ import annotations

import csv
import json
import os
import re
import unicodedata
from pathlib import Path

from run.v3_plan import TAG_OR_WORD, apply_swaps

SEEDS = 4
PER_SWAP = 2
MIN_TAKES = 12          # below this the measurement is too noisy to keep or drop a swap
GAIN = 0.15
ORIG_OK = 0.85


def _fold(text: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", text.lower()) if unicodedata.category(c) != "Mn")


def pick_lines(rows: list[dict], swaps: dict[str, str | list[str]], per_swap: int = PER_SWAP) -> list[dict]:
    """One test per (word, candidate, line): shortest lines first, at most one line per speaker, ``per_swap`` lines per candidate."""
    out = []
    pairs = [(w, s) for w, v in sorted(swaps.items()) for s in ([v] if isinstance(v, str) else v)]
    for word, swap in pairs:
        cands = []
        for r in rows:
            text = r.get("tts_text") or ""
            toks = [t for t in TAG_OR_WORD.split(text) if t and not t.startswith(("[", "<"))]
            if any(t.lower() == word for t in toks):
                cands.append((len(text), r["id"], r, text))
        cands.sort(key=lambda c: (c[0], c[1]))
        used = set()
        for _, lid, r, text in cands:
            if r["speaker"] in used:
                continue
            used.add(r["speaker"])
            text_s, _ = apply_swaps(text, {word: swap})
            out.append({"word": word, "swap": swap, "line_id": lid, "speaker": r["speaker"], "text_o": text, "text_s": text_s,
                        "target_o": word, "target_s": swap})
            if len(used) >= per_swap:
                break
    return out


def word_hit(hyp: str, target: str) -> bool:
    """The target word (or phrase) is in the transcript: accents folded, at most one letter of slip for words of 5+ letters."""
    h, t = _fold(hyp).split(), _fold(target).split()
    if not t:
        return False
    for i in range(len(h) - len(t) + 1):
        ok = True
        for a, b in zip(h[i:i + len(t)], t):
            if a == b:
                continue
            ok = len(b) >= 4 and (a.startswith(b) or b.startswith(a)) and abs(len(a) - len(b)) <= 1
            if not ok:
                break
        if ok:
            return True
    return False


def decide(p_orig: float, p_swap: float, n: int) -> str:
    if n < MIN_TAKES:
        return "drop_too_few_takes"
    if p_orig >= ORIG_OK:
        return "drop_original_ok"
    if p_swap < p_orig:
        return "drop_worse"
    if p_swap - p_orig >= GAIN:
        return "keep"
    return "drop_no_gain"


def test_id(n: int) -> str:
    return f"CL-{n:04d}"


def summarize(tests: list[dict], scored: dict[str, dict], seeds: int = SEEDS) -> list[dict]:
    """Per swap: p_orig / p_swap over all its lines and seeds, and the decision."""
    agg: dict[tuple, dict] = {}
    for n, t in enumerate(tests):
        a = agg.setdefault((t["word"], t["swap"]), {"o": 0, "s": 0, "n_o": 0, "n_s": 0})
        for k in range(seeds):
            for side, target in (("o", t["target_o"]), ("s", t["target_s"])):
                v = scored.get(f"{test_id(n)}~{side}{k}")
                if v is None:
                    continue
                a[f"n_{side}"] += 1
                a[side] += int(word_hit(v.get("hyp", ""), target))
    res = []
    for (word, swap), a in sorted(agg.items()):
        n = min(a["n_o"], a["n_s"])
        p_o = a["o"] / a["n_o"] if a["n_o"] else 0.0
        p_s = a["s"] / a["n_s"] if a["n_s"] else 0.0
        res.append({"word": word, "swap": swap, "p_orig": round(p_o, 3), "p_swap": round(p_s, 3), "n": n, "decision": decide(p_o, p_s, n)})
    return res


def write_final_swaps(results: list[dict], dest: Path) -> int:
    best: dict[str, dict] = {}
    for r in results:                                  # per word the kept candidate with the highest measured p_swap
        if r["decision"] == "keep" and (r["word"] not in best or r["p_swap"] > best[r["word"]]["p_swap"]):
            best[r["word"]] = r
    kept = sorted(best.values(), key=lambda r: r["word"])
    tmp = Path(dest).with_name(Path(dest).name + ".tmp")
    Path(dest).parent.mkdir(parents=True, exist_ok=True)
    tmp.write_text("word\tswap\tnote\n" + "".join(f"{r['word']}\t{r['swap']}\tclinic: {r['p_orig']:.2f} -> {r['p_swap']:.2f} (n={r['n']})\n" for r in kept), encoding="utf-8")
    os.replace(tmp, dest)
    return len(kept)


def write_report(results: list[dict], dest: Path) -> None:
    tmp = Path(dest).with_name(Path(dest).name + ".tmp")
    with tmp.open("w", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh, delimiter="\t", lineterminator="\n")
        w.writerow(["word", "swap", "p_orig", "p_swap", "n", "decision"])
        w.writerows([[r["word"], r["swap"], r["p_orig"], r["p_swap"], r["n"], r["decision"]] for r in results])
    os.replace(tmp, dest)


# ---------------------------------------------------------------- engine part (injected tts module and subprocess runner)
def run_clinic(ctx, tests: list[dict], wd: Path, seeds: int = SEEDS) -> dict[str, dict]:
    """Render and gate every test (per speaker, resumable: <speaker>.json in ``wd`` holds the finished group)."""
    wd = Path(wd)
    wd.mkdir(parents=True, exist_ok=True)
    scored: dict[str, dict] = {}
    by_speaker: dict[str, list[tuple[int, dict]]] = {}
    for n, t in enumerate(tests):
        by_speaker.setdefault(t["speaker"], []).append((n, t))
    for speaker, group in sorted(by_speaker.items()):
        done = wd / f"{speaker}.json"
        if done.is_file():
            scored.update(json.loads(done.read_text(encoding="utf-8")))
            continue
        takes = [(f"o{k}", "clinic_o") for k in range(seeds)] + [(f"s{k}", "clinic_s") for k in range(seeds)]
        rows = [{**ctx.rows[t["line_id"]], "id": test_id(n), "clinic_o": t["text_o"], "clinic_s": t["text_s"]} for n, t in group]
        plans = ctx.tts_mod.plan_takes(rows, speaker, takes, ctx.root / "clinic_raw", ctx.english)
        res = ctx.tts_mod.synthesize(plans, staging_dir=ctx.root / "staging" / f"clinic-{speaker}")
        text_of = {f"{test_id(n)}~{side}{k}": (t["text_o"] if side == "o" else t["text_s"]) for n, t in group for k in range(seeds) for side in "os"}
        items = [{"take_id": k, "path": v["path"], "text": text_of[k]} for k, v in res.items() if v.get("ok")]
        part = {k: {"hyp": "", "verdict": "missing"} for k, v in res.items() if not v.get("ok")}
        if items:
            src, dst = wd / f"{speaker}.takes.json", wd / f"{speaker}.gate.json"
            src.write_text(json.dumps(items, ensure_ascii=False), encoding="utf-8")
            if ctx.run_cmd([str(ctx.py["rvc"]), "-m", "run.v3_gate", "--takes", str(src), "--out", str(dst)]) != 0:
                raise RuntimeError(f"v3_gate failed for clinic group {speaker}")
            part.update(json.loads(dst.read_text(encoding="utf-8")))
        tmp = done.with_name(done.name + ".tmp")
        tmp.write_text(json.dumps(part, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, done)
        scored.update(part)
    return scored
