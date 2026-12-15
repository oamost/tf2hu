"""Classify the owner's rejected clips into the ``rejects`` table (owner request 2026-12-14).

A ``rejects`` row is what moves a rejected clip out of the normal review list into the
"Elutasitott (open)" dashboard view; the verdict itself is never modified.  The
classification happens on the owner's signal, exactly like ``run.finalize_v3`` does for
the accepted takes.  ``--all`` is a sync: it also prunes rows whose verdict is no longer
``reject`` (the owner reset or flipped it) and never touches a clip that is already final.

    python -m run.reject_v3 --speaker soldier
    python -m run.reject_v3 --all
    python -m run.reject_v3 --all --dry-run
    python -m run.reject_v3 --all --check        # verify the recorded hashes still match
"""

from __future__ import annotations

import argparse
import json
import sqlite3
from pathlib import Path

from common import paths
from run.finalize_v3 import _connect, chosen_label, now, resolve, sha256_of, v3_files
from run.tts_batch import read_rows, row_key


def _rows(table: Path) -> dict[str, dict]:
    out: dict[str, dict] = {}
    for row in read_rows(table):
        key = row_key(row)
        if key:
            out[key] = row
    return out


def reject(speakers: list[str], *, root: Path, db: Path, table: Path, dry_run: bool = False) -> dict:
    """Insert a ``rejects`` row for every rejected clip of ``speakers`` that is not final yet."""
    rows = _rows(table)
    installed, root_of = resolve(root)
    con = _connect(db)
    finals = {r[0] for r in con.execute("SELECT clip_id FROM finals")}
    done = {r[0] for r in con.execute("SELECT clip_id FROM rejects")}
    still_rejected = dict(con.execute("SELECT clip_id, verdict FROM verdicts WHERE verdict='reject'"))
    stale = [r[0] for r in con.execute("SELECT clip_id FROM rejects").fetchall() if r[0] not in still_rejected]
    wanted = set(speakers)
    added = 0
    missing: list[tuple[str, str]] = []

    if not dry_run:
        for clip_id in stale:                                   # the owner reset or flipped the verdict
            con.execute("DELETE FROM rejects WHERE clip_id=?", (clip_id,))
            if con.execute("SELECT 1 FROM verdicts WHERE clip_id=?", (clip_id,)).fetchone():
                con.execute("DELETE FROM fix_requests WHERE clip_id=?", (clip_id,))   # flipped: the request is withdrawn
            else:                                                                      # regenerated (old verdict deleted): handled
                con.execute("UPDATE fix_requests SET status='done', updated_at=? WHERE clip_id=? AND status='requested'",
                            (now(), clip_id))

    for clip_id, tags in con.execute("SELECT clip_id, tags FROM verdicts WHERE verdict='reject'").fetchall():
        row = rows.get(clip_id)
        if row is None or clip_id in done or clip_id in finals or (wanted and row.get("speaker") not in wanted):
            continue
        label = chosen_label(clip_id, tags, installed)
        if not label:
            missing.append((clip_id, "no take label"))
            continue
        files = {name: sha256_of(path)
                 for name, path in v3_files(root_of(clip_id), row["speaker"], row, label).items() if path.is_file()}
        if "mastered" not in files:
            missing.append((clip_id, f"no mastered file for take {label}"))
            continue
        if not dry_run:
            con.execute("INSERT INTO rejects(clip_id, speaker, rejected_at, source, files) VALUES(?,?,?,?,?)",
                        (clip_id, row["speaker"], now(), "rejected", json.dumps(files)))
        done.add(clip_id)
        added += 1

    if dry_run:
        con.rollback()
    else:
        con.commit()
    con.close()
    return {"rejected": added, "pruned": len(stale), "missing": missing, "dry_run": dry_run}


def check(*, root: Path, db: Path, table: Path) -> int:
    """Verify that every classified reject still points at the same bytes and is still rejected."""
    rows = _rows(table)
    installed, root_of = resolve(root)
    con = _connect(db)
    tags = {r[0]: r[1] for r in con.execute("SELECT clip_id, tags FROM verdicts")}
    verdict = dict(con.execute("SELECT clip_id, verdict FROM verdicts"))
    bad = 0
    for clip_id, speaker, _source, files in con.execute(
            "SELECT clip_id, speaker, source, files FROM rejects").fetchall():
        row = rows.get(clip_id)
        if row is None:
            print(f"GONE    {clip_id}")
            bad += 1
            continue
        if verdict.get(clip_id) != "reject":
            print(f"STALE   {clip_id} (verdict is {verdict.get(clip_id) or 'clear'})")
            bad += 1
        try:
            recorded = json.loads(files or "{}")
        except json.JSONDecodeError:
            recorded = {}
        label = chosen_label(clip_id, tags.get(clip_id, "[]"), installed)
        current = v3_files(root_of(clip_id), speaker, row, label) if label else {}
        for name, digest in recorded.items():
            path = current.get(name)
            if path is None or not Path(path).is_file() or sha256_of(Path(path)) != digest:
                print(f"CHANGED {clip_id} {name}")
                bad += 1
    con.close()
    print(f"rejects check: {bad} changed files")
    return 1 if bad else 0


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--speaker", action="append", default=None, help="speaker slug (repeatable)")
    parser.add_argument("--all", action="store_true", help="every speaker with verdicts")
    parser.add_argument("--root", type=Path, default=paths.DATA / "v3", help="the v3 output root")
    parser.add_argument("--db", type=Path, default=paths.STATE / "review" / "review.db")
    parser.add_argument("--table", type=Path, default=paths.STATE / "lines.tsv")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args(argv)
    if args.check:
        return check(root=args.root, db=args.db, table=args.table)
    if args.all:
        con = sqlite3.connect(args.db)
        speakers = sorted(r[0] for r in con.execute("SELECT DISTINCT speaker FROM verdicts"))
        con.close()
    else:
        speakers = args.speaker or []
    if not speakers:
        parser.error("give --speaker SLUG (repeatable) or --all")
    result = reject(speakers, root=args.root, db=args.db, table=args.table, dry_run=args.dry_run)
    verb = "would classify" if result["dry_run"] else "classified"
    print(f"{verb} {result['rejected']} rejected clips, pruned {result['pruned']} stale rows ({len(speakers)} speakers)")
    for clip_id, why in result["missing"]:
        print(f"SKIP {clip_id}: {why}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
