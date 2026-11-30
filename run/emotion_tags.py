"""Emotion-tag review of the translations (owner 2026-11-30: the preview carries ~65 % of the original's emotion).

    python -m run.emotion_tags prep  [--chunk 250]   # state/review/emotion/chunks/<speaker>_NN.tsv (input for the reviewer)
    python -m run.emotion_tags apply [--dry-run]     # proposals -> translation/<speaker>.tsv + state/lines.tsv tts_text tags

A chunk row: id, english (the original line), hungarian, tags (current), cue (what the original sounds like vs the
Hungarian take, from ``state/review/emotion_cues.tsv``).  The reviewer (an LLM) writes
``state/review/emotion/proposals/<chunk name>.tsv`` with ``id, new_tags, reason`` ONLY for lines whose tags should change.
``apply`` validates every tag against ``ALLOWED`` (Drama 3 tags already used in the corpus), keeps the Hungarian text,
replaces the leading ``[...]`` tags of ``tts_text`` and lists the changed ids in ``state/review/emotion/changed_ids.txt``
(they need a new Drama 3 take: ``apply_review`` round with action drama3_tags).
"""
from __future__ import annotations

import argparse
import csv
import os
import re
from pathlib import Path

from common import paths
from run.tts_batch import read_rows, row_key

ALLOWED = {
    "shouting", "screaming", "whispering", "laughing", "chuckling", "groaning", "gasping", "sighing", "in a hurry tone",
    "determined", "confident", "excited", "sarcastic", "worried", "disdainful", "proud", "satisfied", "angry", "doubtful",
    "frustrated", "curious", "delighted", "happy", "grateful", "scared", "surprised", "confused", "uncertain", "calm",
    "upset", "disappointed", "contemptuous", "indifferent", "nervous", "embarrassed", "resigned", "disgusted", "relaxed",
    "anxious", "hysterical", "hopeful", "sad", "regretful", "optimistic", "sympathetic",
}
MAX_TAGS = 3
ROOT = paths.STATE / "review" / "emotion"
TAGS = re.compile(r"^\s*((?:\[[^\]]+\]\s*)*)")


def cue_text(c: dict | None) -> str:
    """Short Hungarian description of the original's intensity vs the Hungarian take."""
    if not c:
        return ""
    def f(k):
        try:
            return float(c[k])
        except (KeyError, TypeError, ValueError):
            return None
    parts = []
    pe, ph, re_, rh, gap = f("en_mmax"), f("hu_mmax"), f("en_range"), f("hu_range"), f("gap")
    if pe is not None:
        parts.append("EN kiabál/csúcsos" if pe >= 4 else "EN visszafogott" if pe < 2 else "EN közepes")
    if gap is not None:
        parts.append("HU laposabb" if gap > 3 else "HU hasonló" if gap > -3 else "HU élénkebb")
    if re_ is not None and rh is not None:
        parts.append(f"dallam EN {re_:.0f} / HU {rh:.0f}")
    return ", ".join(parts)


def split_tags(tts_text: str) -> tuple[list[str], str]:
    m = TAGS.match(tts_text or "")
    head = m.group(1) if m else ""
    return re.findall(r"\[([^\]]+)\]", head), (tts_text or "")[len(head):]


def validate(new_tags: str) -> list[str]:
    tags = [t.strip().lower() for t in re.findall(r"\[([^\]]+)\]", new_tags or "")]
    if not tags or len(tags) > MAX_TAGS or any(t not in ALLOWED for t in tags) or len(set(tags)) != len(tags):
        raise ValueError(f"bad tags {new_tags!r} (1..{MAX_TAGS} distinct tags from ALLOWED)")
    return tags


def prep(chunk: int) -> None:
    english = {r["path"]: r["english"] for r in read_rows(paths.STATE / "english.tsv")}
    cues = {r["id"]: r for r in read_rows(paths.STATE / "review" / "emotion_cues.tsv")} \
        if (paths.STATE / "review" / "emotion_cues.tsv").is_file() else {}
    lines = {row_key(r): r for r in read_rows(paths.STATE / "lines.tsv")}
    out = ROOT / "chunks"
    out.mkdir(parents=True, exist_ok=True)
    total = 0
    for table in sorted((paths.ROOT / "translation").glob("*.tsv")):
        rows = []
        for r in read_rows(table):
            line = lines.get(r["id"])
            if not line or line.get("rule") != "tts":
                continue
            tags, _ = split_tags(r.get("tts_text", ""))
            rows.append((r["id"], english.get(line["path"], ""), r["hungarian"], "".join(f"[{t}]" for t in tags), cue_text(cues.get(r["id"]))))
        for n in range(0, len(rows), chunk):
            path = out / f"{table.stem}_{n // chunk + 1:02d}.tsv"
            with path.open("w", encoding="utf-8", newline="") as fh:
                w = csv.writer(fh, delimiter="\t", lineterminator="\n")
                w.writerow(("id", "english", "hungarian", "tags", "cue"))
                w.writerows(rows[n:n + chunk])
            total += 1
    print(f"chunks: {total} -> {out}")


def apply(dry_run: bool) -> int:
    props: dict[str, list[str]] = {}
    bad = 0
    for path in sorted((ROOT / "proposals").glob("*.tsv")):
        for r in read_rows(path):
            try:
                props[r["id"].strip()] = validate(r.get("new_tags", ""))
            except (ValueError, KeyError) as error:
                bad += 1
                print(f"SKIP {path.name} {r.get('id')}: {error}")
    changed: set[str] = set()

    def patch(table: Path) -> int:
        text = table.read_text(encoding="utf-8").split("\n")
        header = text[0].split("\t")
        ii, ti = header.index("id"), header.index("tts_text")
        n = 0
        for k in range(1, len(text)):
            cells = text[k].split("\t")
            if len(cells) <= max(ii, ti) or cells[ii] not in props:
                continue
            old, body = split_tags(cells[ti])
            new = props[cells[ii]]
            if [t.lower() for t in old] == new:
                continue
            cells[ti] = "".join(f"[{t}]" for t in new) + " " + body.lstrip()
            text[k] = "\t".join(cells)
            changed.add(cells[ii])
            n += 1
        if n and not dry_run:
            tmp = table.with_suffix(".tsv.tmp")
            tmp.write_text("\n".join(text), encoding="utf-8")
            os.replace(tmp, table)
        return n

    n1 = sum(patch(t) for t in sorted((paths.ROOT / "translation").glob("*.tsv")))
    n2 = patch(paths.STATE / "lines.tsv")
    if not dry_run:
        ROOT.mkdir(parents=True, exist_ok=True)
        (ROOT / "changed_ids.txt").write_text("".join(f"{i}\n" for i in sorted(changed)), encoding="utf-8")
    print(f"proposals {len(props)} (invalid {bad}); translation rows {n1}, lines rows {n2}, changed ids {len(changed)}"
          + (" (dry run)" if dry_run else ""))
    return 1 if bad else 0


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("step", choices=("prep", "apply"))
    parser.add_argument("--chunk", type=int, default=250)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)
    if args.step == "prep":
        prep(args.chunk)
        return 0
    return apply(args.dry_run)


if __name__ == "__main__":
    raise SystemExit(main())
