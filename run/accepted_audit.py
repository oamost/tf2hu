"""Audit of the accepted Hungarian finals: duplicated utterances inside a speaker, and words overused across speakers (owner 2026-12-15).

    python -m run.accepted_audit [--out DIR]     # prints a summary, writes dups_by_speaker.tsv and overused_words.tsv

* ``dups``: per speaker, every group of accepted clips that say exactly the same thing (words only: tags, punctuation and case ignored).
  The owner's rule: inside one speaker every utterance must be unique, so each group beyond its first clip is a clip to re-author later.
* ``words``: words that appear in many accepted lines of several speakers (an insult like "tökfej" in half the cast sounds like one writer);
  a word list is NOT a verdict: the report ranks, a human/LLM judges which ones are the cast's shared tics.
Read-only: review.db is opened ``mode=ro``; nothing in the pipeline is touched.
"""

from __future__ import annotations

import argparse
import collections
import csv
import json
import re
import sqlite3
from pathlib import Path

_TAG = re.compile(r"\[[^\]]*\]|</?[a-z_]+>")
_WORD = re.compile(r"[a-záéíóöőúüű]+")


def norm(text: str) -> str:
    return " ".join(_WORD.findall(_TAG.sub(" ", (text or "").lower())))


def accepted_texts(db: Path, candidates: Path, installed: dict[str, str]) -> list[dict]:
    """[{id, speaker, label, text}] of every accepted final: the Drama 3 text of the owner's picked take (variant tag, else the installed one)."""
    from run.finalize_v3 import chosen_label
    cands = json.loads(Path(candidates).read_text(encoding="utf-8")) if Path(candidates).is_file() else {}
    con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    tags = {r[0]: r[1] for r in con.execute("SELECT clip_id, tags FROM verdicts")}
    finals = con.execute("SELECT clip_id, speaker FROM finals WHERE source='accepted' ORDER BY clip_id").fetchall()
    con.close()
    out = []
    for cid, speaker in finals:
        label = chosen_label(cid, tags.get(cid, "[]"), installed)
        take = next((t for t in cands.get(cid, {}).get("takes", []) if t.get("label") == label), None)
        out.append({"id": cid, "speaker": speaker, "label": label or "", "text": (take or {}).get("text", "")})
    return out


def duplicates(rows: list[dict]) -> dict[str, list[list[dict]]]:
    """{speaker: [group of clips with the same words]} for groups of 2 or more."""
    by: dict[tuple[str, str], list[dict]] = collections.defaultdict(list)
    for r in rows:
        key = norm(r["text"])
        if key:
            by[(r["speaker"], key)].append(r)
    out: dict[str, list[list[dict]]] = collections.defaultdict(list)
    for (speaker, _key), group in by.items():
        if len(group) > 1:
            out[speaker].append(group)
    return dict(out)


def overused_words(rows: list[dict], min_lines: int = 8, min_speakers: int = 3, min_len: int = 4) -> list[dict]:
    """Words (length >= ``min_len``) in at least ``min_lines`` accepted lines spoken by at least ``min_speakers`` speakers, most frequent first."""
    lines: dict[str, int] = collections.Counter()
    speakers: dict[str, collections.Counter] = collections.defaultdict(collections.Counter)
    total = collections.Counter(r["speaker"] for r in rows)
    for r in rows:
        for w in set(norm(r["text"]).split()):
            if len(w) >= min_len:
                lines[w] += 1
                speakers[w][r["speaker"]] += 1
    res = [{"word": w, "lines": n, "speakers": len(speakers[w]), "share_pct": round(100.0 * n / max(1, len(rows)), 2),
            "by_speaker": "; ".join(f"{s} {c}" for s, c in speakers[w].most_common(6))}
           for w, n in lines.items() if n >= min_lines and len(speakers[w]) >= min_speakers]
    res.sort(key=lambda d: (-d["lines"], d["word"]))
    return res


def write_reports(rows: list[dict], out: Path) -> dict:
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    dups = duplicates(rows)
    with (out / "dups_by_speaker.tsv").open("w", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh, delimiter="\t", lineterminator="\n")
        w.writerow(["speaker", "group_size", "text", "ids"])
        for speaker in sorted(dups):
            for g in sorted(dups[speaker], key=lambda g: -len(g)):
                w.writerow([speaker, len(g), norm(g[0]["text"]), " ".join(r["id"] for r in g)])
    words = overused_words(rows)
    with (out / "overused_words.tsv").open("w", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh, delimiter="\t", lineterminator="\n")
        w.writerow(["word", "lines", "speakers", "share_pct", "by_speaker"])
        for d in words:
            w.writerow([d["word"], d["lines"], d["speakers"], d["share_pct"], d["by_speaker"]])
    per_speaker = {s: (sum(len(g) - 1 for g in gs), sum(len(g) for g in gs)) for s, gs in dups.items()}
    return {"accepted": len(rows), "dup_groups": sum(len(g) for g in dups.values()), "extra_clips": sum(a for a, _ in per_speaker.values()),
            "per_speaker": per_speaker, "words": len(words)}


def main(argv=None) -> int:
    from common import paths
    from run.finalize_v3 import resolve
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--out", type=Path, default=paths.STATE / "audit")
    args = ap.parse_args(argv)
    installed, _ = resolve(paths.DATA / "v3")
    rows = accepted_texts(paths.STATE / "review" / "review.db", paths.STATE / "review" / "candidates.json", installed)
    rep = write_reports(rows, args.out)
    print(f"{rep['accepted']} accepted clips; {rep['dup_groups']} duplicated utterance groups ({rep['extra_clips']} clips beyond the first); {rep['words']} overused words -> {args.out}")
    for s, (extra, total) in sorted(rep["per_speaker"].items(), key=lambda kv: -kv[1][0]):
        print(f"  {s:14s} {extra:4d} extra clips in {total} clips of duplicated groups")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
