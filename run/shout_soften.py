"""Per-line, per-sentence review of [shouting]/[screaming] for the lines that are not generated yet (owner 2026-12-10: "shouts too often,
rejected for it; keep it only where really needed, in a longer line maybe only on one sentence").

    python -m run.shout_soften prep     # state/review/shout/in/chunk_NNN.tsv (n, score, english, text) of the not-yet-started shouting lines
    python -m run.shout_soften apply    # reads state/review/shout/out/chunk_NNN.txt, rewrites translation/*.tsv + mapping/emotion_alts.tsv

A decision file lists only the lines that keep a shout: ``n`` (every loud segment stays) or ``n:2,3`` (only those segments, 1-based).
Every other line of the chunk loses its shouting: the tag becomes [emphasis] and the "!" of that sentence becomes ".".
Lines of batches that already started (variants.json) are never touched.
"""
from __future__ import annotations

import argparse
import csv
import os
import re
import statistics
from pathlib import Path

from common import paths

LOUD = ("shouting", "screaming")
GROUP = re.compile(r"(?:\[[^\]]+\]\s*)+")
TAG = re.compile(r"\[([^\]]+)\]")
ROOT = paths.STATE / "review" / "shout"


def soften(text: str, keep: set[int] | None) -> str:
    """``keep`` = 1-based tag groups that stay loud (None = all of them); the other loud groups get [emphasis] and "." for "!"."""
    if keep is None:
        return text
    groups = list(GROUP.finditer(text))
    out, last = [], 0
    for k, m in enumerate(groups, start=1):
        tags = TAG.findall(m.group(0))
        end = groups[k].start() if k < len(groups) else len(text)
        words = text[m.end():end]
        head = m.group(0)
        if k not in keep and any(t in LOUD for t in tags):
            new = [t for t in tags if t not in LOUD]
            if "emphasis" not in new:
                new.append("emphasis")
            head = "".join(f"[{t}]" for t in new) + m.group(0)[len(m.group(0).rstrip()):]
            words = re.sub(r"\?!+|!+\?", "?", words)
            words = re.sub(r"!+", ".", words)
        out.append(text[last:m.start()] + head + words)
        last = end
    return "".join(out) + text[last:]


def parse_keep(body: str) -> dict[int, set[int] | None]:
    out: dict[int, set[int] | None] = {}
    for token in re.split(r"\s+", re.sub(r"#.*", "", body).strip()):
        if token:
            n, _, segs = token.partition(":")
            out[int(n)] = {int(s) for s in segs.split(",")} if segs else None
    return out


def _is_loud(text: str) -> bool:
    return any(f"[{t}]" in text for t in LOUD)


def todo_texts() -> list[tuple[str, list[str]]]:
    """[(text_a, [ids])] of the loud lines in batches that have not started yet, in run order, one entry per distinct text."""
    from run import v3_main, v3_plan
    rows = v3_main._load_rows()
    done = paths.DATA / "v3" / "batches"
    out: dict[str, list[str]] = {}
    for b in v3_plan.batches(list(rows.values())):
        if (done / b.id / "variants.json").is_file():
            continue
        for i in b.ids:
            if _is_loud(rows[i]["text_a"]):
                out.setdefault(rows[i]["text_a"], []).append(i)
    return list(out.items())


def prep(chunk: int = 200) -> int:
    from run import tag_intensity as ti
    feats = ti.load_features()
    stats = {k: (statistics.mean(f[k] for f in feats.values()), statistics.pstdev([f[k] for f in feats.values()])) for k in ti.WEIGHTS}
    src = ti.load_sources()
    items = todo_texts()
    out = ROOT / "in"
    out.mkdir(parents=True, exist_ok=True)
    for old in out.glob("chunk_*.tsv"):
        old.unlink()
    for c in range(0, len(items), chunk):
        with (out / f"chunk_{c // chunk:03d}.tsv").open("w", encoding="utf-8", newline="") as fh:
            w = csv.writer(fh, delimiter="\t", lineterminator="\n")
            w.writerow(["n", "ids", "score", "english", "text"])
            for n, (text, ids) in enumerate(items[c:c + chunk], start=1):
                sc = ti.score(feats[ids[0]], stats) if ids[0] in feats else None
                w.writerow([n, " ".join(ids), "" if sc is None else f"{sc:.1f}", src.get(ids[0], ""), text])
    return len(items)


def apply() -> dict[str, int]:
    """Only chunks that have a decision file are applied."""
    new_by_id: dict[str, tuple[str, set[int] | None]] = {}
    counts = {"texts": 0, "kept_all": 0, "kept_some": 0, "softened": 0, "ids": 0}
    for f in sorted((ROOT / "in").glob("chunk_*.tsv")):
        dec = ROOT / "out" / (f.stem + ".txt")
        if not dec.is_file():
            continue
        keep = parse_keep(dec.read_text(encoding="utf-8"))
        with f.open(encoding="utf-8", newline="") as fh:
            for r in csv.DictReader(fh, delimiter="\t"):
                n = int(r["n"])
                segs = keep[n] if n in keep else set()
                counts["texts"] += 1
                counts["kept_all" if segs is None else "kept_some" if segs else "softened"] += 1
                for i in r["ids"].split():
                    new_by_id[i] = (r["text"], segs)
    # translation files (source of truth of tts_text)
    changed: dict[str, tuple[str, str, set[int] | None]] = {}
    for f in sorted((paths.ROOT / "translation").glob("*.tsv")):
        data = [ln.split("\t") for ln in f.read_text(encoding="utf-8").split("\n")]
        head = data[0]
        if "tts_text" not in head:
            continue
        ti_, ii = head.index("tts_text"), head.index("id")
        dirty = False
        for p in data[1:]:
            if len(p) > max(ti_, ii) and p[ii] in new_by_id:
                old_text, segs = new_by_id[p[ii]]
                new = soften(p[ti_], segs)
                if new != p[ti_]:
                    p[ti_], dirty = new, True
                    counts["ids"] += 1
                changed[p[ii]] = (old_text, soften(old_text, segs), segs)
        if dirty:
            tmp = f.with_name(f.name + ".tmp")
            tmp.write_text("\n".join("\t".join(p) for p in data), encoding="utf-8")
            os.replace(tmp, f)
    # emotion alternatives are keyed by the exact text: add the rows of the new texts, with the same segments softened
    table = paths.ROOT / "mapping" / "emotion_alts.tsv"
    from run import emotion_alts
    alts = emotion_alts.load_alts(table)
    for old, new, segs in changed.values():
        if new != old and old in alts:
            alts[new] = tuple(soften(a, segs) if a else "" for a in alts[old])
    lines = ["text_a\talt1\talt2"] + [f"{t}\t{a}\t{b}" for t, (a, b) in sorted(alts.items())]
    tmp = table.with_name(table.name + ".tmp")
    tmp.write_text("\n".join(lines) + "\n", encoding="utf-8")
    os.replace(tmp, table)
    return counts


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("step", choices=("prep", "apply"))
    a = ap.parse_args()
    print(prep() if a.step == "prep" else apply())
