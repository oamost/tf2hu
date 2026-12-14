"""Repair round R1, step R1.1: the dossier of the rejected lines (read-only, CPU, no GPU).

For every rejected clip one record with the facts the authoring needs: the official English, the current Hungarian and its
tags, the take that was rejected, which words the machine did NOT hear across the ten planned takes (the words Drama 3 cannot
say), how many takes passed the gate, the other lines of the same speaker that say the same thing (and their status: a
duplicate of an accepted/final line must be re-translated as well), and the acoustic cues of the English original.

    python -m run.repair_dossier                # all open rejects -> $DATA/state/repair/r1/dossier/<speaker>.tsv
    python -m run.repair_dossier --speaker sniper

A NEW module on purpose: the running v3 chain re-reads the old modules in its subprocesses, so this round's tooling never edits them.
"""

from __future__ import annotations

import argparse
import collections
import csv
import json
import re
import sqlite3
from pathlib import Path

PLANNED = "ABCDEFGHIJ"          # the ten planned takes; K-O are the five old "original" takes
FIELDS = ("id", "speaker", "path", "en", "en_asr", "hu", "tags", "dur", "timing_risk", "rejected_take", "gate_pass", "missed", "dups",
          "en_lufs", "en_rate", "en_mmax", "style", "whisper", "owner_note")


def norm(text: str) -> str:
    """The words of a line: lowercase, no tags, no punctuation (two lines with the same norm say the same thing)."""
    text = re.sub(r"\[[^\]]*\]|</?[a-z_]+>", " ", text or "").lower()
    return " ".join(re.findall(r"[a-záéíóöőúüű0-9]+", text))


def missed_words(hu: str, hyps: list[str]) -> list[tuple[str, int]]:
    """[(word, in how many takes the machine did not hear it)], most often missed first, then in line order."""
    words = norm(hu).split()
    counts: dict[str, int] = {}
    for hyp in hyps:
        heard = set(norm(hyp).split())
        for w in dict.fromkeys(words):
            if w not in heard:
                counts[w] = counts.get(w, 0) + 1
    order = {w: i for i, w in enumerate(dict.fromkeys(words))}
    return sorted(counts.items(), key=lambda kv: (-kv[1], order[kv[0]]))


def dup_groups(rows: dict[str, dict], status: dict[str, str]) -> dict[str, list[tuple[str, str]]]:
    """{id: [(other id, status)]} for every line that shares its words with another line of the same speaker."""
    groups: dict[tuple[str, str], list[str]] = collections.defaultdict(list)
    for cid, r in rows.items():
        key = norm(r.get("hungarian", ""))
        if key:
            groups[(r.get("speaker", ""), key)].append(cid)
    out = {}
    for ids in groups.values():
        if len(ids) > 1:
            for cid in ids:
                out[cid] = [(o, status.get(o, "open")) for o in sorted(ids) if o != cid]
    return out


def build(ids, rows, cands, english, cues, status, taken, notes=None, whisper=None, styles=None, asr=None) -> list[dict]:
    """One record per id (see FIELDS); ``taken`` = {id: label of the rejected take}, ``status`` = {id: final|rejected|accepted|open}."""
    notes = notes or {}
    whisper = whisper or {}
    styles = styles or {}
    asr = asr or {}
    dups = dup_groups(rows, status)
    out = []
    for cid in ids:
        r = rows[cid]
        takes = [t for t in (cands.get(cid) or {}).get("takes", []) if t.get("label") in PLANNED]
        miss = missed_words(r.get("hungarian", ""), [t.get("hyp") or "" for t in takes])
        cue = cues.get(cid, {})
        out.append({
            "id": cid, "speaker": r.get("speaker", ""), "path": r.get("path", ""),
            "en": english.get(r.get("path", ""), ""),
            # the official English is "[Textless]" for some clips: then the Whisper transcript of the English audio is the only text we have
            "en_asr": asr.get(r.get("path", ""), "") if english.get(r.get("path", ""), "").strip() in ("", "[Textless]") else "",
            "hu": r.get("hungarian", ""), "tags": r.get("tags", ""),
            "dur": r.get("original_duration_sec", ""), "timing_risk": r.get("timing_risk", ""),
            "rejected_take": taken.get(cid, ""),
            "gate_pass": f"{sum(1 for t in takes if t.get('passes'))}/{len(takes)}",
            "missed": ";".join(f"{w}:{n}" for w, n in miss),
            "dups": ";".join(f"{o}:{s}" for o, s in dups.get(cid, [])),
            "en_lufs": cue.get("en_lufs", ""), "en_rate": cue.get("en_rate", ""), "en_mmax": cue.get("en_mmax", ""),
            "style": styles.get(cid, ""), "whisper": whisper.get(cid, ""),
            "owner_note": notes.get(cid, ""),
        })
    return out


def write(records: list[dict], out_dir: Path) -> list[Path]:
    """One TSV per speaker (sorted by id); returns the files written."""
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    by_speaker: dict[str, list[dict]] = collections.defaultdict(list)
    for rec in records:
        by_speaker[rec["speaker"]].append(rec)
    paths = []
    for speaker, recs in sorted(by_speaker.items()):
        path = out_dir / f"{speaker}.tsv"
        with path.open("w", encoding="utf-8", newline="") as fh:
            w = csv.DictWriter(fh, fieldnames=FIELDS, delimiter="\t", extrasaction="ignore")
            w.writeheader()
            w.writerows(sorted(recs, key=lambda x: x["id"]))
        paths.append(path)
    return paths


def _tsv(path: Path, key: str, value: str | None = None) -> dict:
    out = {}
    if Path(path).is_file():
        for r in csv.DictReader(Path(path).open(encoding="utf-8"), delimiter="\t"):
            out[r[key]] = r if value is None else r.get(value, "")
    return out


def main(argv=None) -> int:
    from common import paths
    from run.finalize_v3 import chosen_label, installed_labels
    from run.tts_batch import read_rows, row_key

    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--speaker", action="append", default=[])
    ap.add_argument("--out", type=Path, default=paths.STATE / "repair" / "r1" / "dossier")
    args = ap.parse_args(argv)

    db = sqlite3.connect(f"file:{paths.STATE / 'review' / 'review.db'}?mode=ro", uri=True)
    rejects = {r[0] for r in db.execute("SELECT clip_id FROM rejects")}
    finals = {r[0] for r in db.execute("SELECT clip_id FROM finals")}
    verdicts = {r[0]: (r[1], r[2], r[3]) for r in db.execute("SELECT clip_id, verdict, tags, comment FROM verdicts")}
    rows = {row_key(r): r for r in read_rows(paths.STATE / "lines.tsv") if row_key(r)}
    status = {}
    for cid in rows:
        v = verdicts.get(cid, (None,))[0]
        status[cid] = "final" if cid in finals else "rejected" if (cid in rejects or v == "reject") else "accepted" if v == "accept" else "open"
    english = {**_tsv(paths.STATE / "english.tsv", "path", "english"),
               **{p: e for p, e in _tsv(paths.STATE / "tf2_phonemes_en.tsv", "path", "english").items() if e}}
    cues = _tsv(paths.STATE / "review" / "emotion_cues.tsv", "id")
    cpath = paths.STATE / "review" / "candidates.json"
    cands = json.loads(cpath.read_text(encoding="utf-8")) if cpath.is_file() else {}
    installed = installed_labels(paths.DATA / "v3")
    taken = {cid: chosen_label(cid, verdicts[cid][1], installed) or "" for cid in rejects if cid in verdicts}
    notes = {cid: verdicts[cid][2] for cid in rejects if cid in verdicts and verdicts[cid][2].strip()}
    ids = sorted(cid for cid in rejects if cid in rows and (not args.speaker or rows[cid].get("speaker") in args.speaker))
    wc = _tsv(paths.STATE / "repair" / "r1" / "whisper_cues.tsv", "id")
    whisper = {cid: f"{r['score']}/{r['class']}" for cid, r in wc.items() if r.get("score")}
    try:
        styles = {r[0]: r[1] for r in db.execute("SELECT clip_id, style FROM original_style")}     # the owner's ear (dashboard chips)
    except sqlite3.OperationalError:
        styles = {}
    asr = _tsv(paths.STATE / "english.tsv", "path", "english")
    files = write(build(ids, rows, cands, english, cues, status, taken, notes, whisper, styles, asr), args.out)
    print(f"{len(ids)} rejected lines -> {len(files)} dossier files in {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
