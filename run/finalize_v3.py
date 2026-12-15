"""Finalize pipeline-v3 clips: the owner's accepted take and the owner-confirmed English-stays become ``finals`` rows.

A ``finals`` row is what locks a clip: the dashboard answers 409 for it and the
"Vegleges (locked)" view lists it (owner request 2026-12-12).  The old
``run.apply_review finalize`` hashes the review-v2 roots (``tts/`` and ``converted/``);
the v3 material lives in ``v3/mastered/<label>/<speaker>/<rel>.wav``, so this module
records the take the owner actually picked: the ``valtozat:<label>`` tag of the verdict,
else the batch's ``installed`` label from ``entries.json``.

English-stays come from two sources, both final keep decisions (owner 2026-12-12: the
machine suggestions lock too - the re-comb marked 45 more that the strategy had missed):
  * every row of ``mapping/keep_original.tsv`` (owner-confirmed AND machine suggestions);
  * clips carrying the ``angol maradjon`` review tag.

    python -m run.finalize_v3 --speaker medic --speaker merasmus
    python -m run.finalize_v3 --all
    python -m run.finalize_v3 --all --dry-run
    python -m run.finalize_v3 --all --check        # verify the recorded hashes still match
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sqlite3
import sys
import time
from pathlib import Path

from common import paths
from run.tts_batch import read_rows, relative_clip, row_key

KEEP_TAG = "angol maradjon"
FINALS_DDL = """CREATE TABLE IF NOT EXISTS finals(
    clip_id TEXT PRIMARY KEY, speaker TEXT NOT NULL, finalized_at TEXT NOT NULL,
    source TEXT NOT NULL, files TEXT NOT NULL DEFAULT '{}')"""
# owner 2026-12-14: the rejected clips got their own dashboard category ("Elutasitott (open)");
# run.reject_v3 fills this table on the owner's signal, finalizing a clip clears its row.
REJECTS_DDL = """CREATE TABLE IF NOT EXISTS rejects(
    clip_id TEXT PRIMARY KEY, speaker TEXT NOT NULL, rejected_at TEXT NOT NULL,
    source TEXT NOT NULL, files TEXT NOT NULL DEFAULT '{}')"""
# owner 2026-12-14: what the owner wrote about a rejected clip (the fault + the wanted new takes).  status
# 'requested' = yellow in the dashboard (the pipeline will reprocess the clip with this input), 'done' = handled.
# The dashboard writes it; a clip that becomes final loses its request, a regenerated clip's request turns 'done'.
FIXREQ_DDL = """CREATE TABLE IF NOT EXISTS fix_requests(
    clip_id TEXT PRIMARY KEY, speaker TEXT NOT NULL, reason TEXT NOT NULL DEFAULT '', variants TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'requested', requested_at TEXT NOT NULL, updated_at TEXT NOT NULL)"""


def now() -> str:
    stamp = time.strftime("%Y-%m-%dT%H:%M:%S%z")
    return stamp[:-2] + ":" + stamp[-2:]


def sha256_of(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for block in iter(lambda: fh.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def v3_rel(row: dict) -> str:
    return relative_clip(row["path"]) + ".wav"


def installed_labels(root: Path) -> dict[str, str]:
    """{clip id: installed take label} from every batch's entries.json."""
    out: dict[str, str] = {}
    batches = Path(root) / "batches"
    if not batches.is_dir():
        return out
    for batch in sorted(batches.iterdir()):
        path = batch / "entries.json"
        if not path.is_file():
            continue
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            continue
        if not isinstance(data, dict):
            continue
        for clip_id, entry in data.items():
            label = (entry or {}).get("installed") or ""
            if label:
                out[clip_id] = label
    return out


def chosen_label(clip_id: str, tags, installed: dict[str, str]) -> str | None:
    """The owner's picked take: the ``valtozat:<label>`` tag, else the batch's installed label."""
    try:
        parsed = json.loads(tags or "[]")
    except (json.JSONDecodeError, TypeError):
        parsed = []
    if isinstance(parsed, list):
        for tag in parsed:
            if isinstance(tag, str) and tag.startswith("változat:"):
                label = tag.split(":", 1)[1].strip().upper()
                if label:
                    return label
    return installed.get(clip_id)


def resolve(root: Path, repair_dir: Path | None = None):
    """(installed label per clip, function clip id -> the root that holds its takes).

    A clip regenerated in an ACTIVE repair round (run.repair_roots, ``$STATE/repair/active.json``) has its takes in that round's own
    root; every other clip keeps ``root``.  ``repair_dir`` defaults to the real state dir only for the real v3 root (tests stay hermetic)."""
    from run import repair_roots
    installed = installed_labels(root)
    if repair_dir is None and Path(root) == paths.DATA / "v3":
        repair_dir = paths.STATE / "repair"
    if repair_dir is None:
        return installed, lambda clip_id: Path(root)
    for _name, rnd in sorted(repair_roots.load(repair_dir)["rounds"].items()):
        if rnd.get("active"):
            ids = set(rnd.get("ids", []))
            installed.update({k: v for k, v in installed_labels(Path(rnd["root"])).items() if k in ids})
    return installed, lambda clip_id: repair_roots.root_for(clip_id, repair_dir, Path(root))


def v3_files(root: Path, speaker: str, row: dict, label: str) -> dict[str, Path]:
    rel = v3_rel(row)
    return {"mastered": Path(root) / "mastered" / label / speaker / rel,
            "converted": Path(root) / "converted" / label / speaker / rel}


def owner_keeps(path: Path) -> list[tuple[str, str, str]]:
    """(clip id, path, note) of every keep_original.tsv row.

    Owner 2026-12-12: the machine suggestions lock too - they are keep-English decisions
    like the owner-confirmed ones (the re-comb marked 45 more that the strategy had missed)."""
    if not Path(path).is_file():
        return []
    out = []
    for row in read_rows(path):
        clip_id = (row.get("id") or "").strip()
        clip_path = (row.get("path") or "").strip()
        if not clip_id and not clip_path:
            continue
        out.append((clip_id, clip_path, (row.get("note") or "").strip()))
    return out


def tagged_keeps(con: sqlite3.Connection) -> list[tuple[str, str]]:
    """(clip id, speaker) of the clips the owner tagged ``angol maradjon`` in the review."""
    out = []
    for clip_id, speaker, tags in con.execute("SELECT clip_id, speaker, tags FROM verdicts"):
        try:
            parsed = json.loads(tags or "[]")
        except (json.JSONDecodeError, TypeError):
            continue
        if isinstance(parsed, list) and KEEP_TAG in parsed:
            out.append((clip_id, speaker))
    return out


def _connect(db: Path) -> sqlite3.Connection:
    con = sqlite3.connect(db, timeout=30)
    con.execute(FINALS_DDL)
    con.execute(REJECTS_DDL)
    con.execute(FIXREQ_DDL)
    return con


def finalize(speakers: list[str], *, root: Path, db: Path, table: Path, keep_file: Path,
             input_root: Path | None = None, dry_run: bool = False) -> dict:
    """Lock the accepted clips of ``speakers`` plus every owner-confirmed English-stay."""
    input_root = Path(input_root if input_root is not None else paths.INPUT)
    # rows are keyed with run.tts_batch.row_key (the id, or NS-<sha1(path)[:10]> for the
    # id-less rows): 575 keep rows point at such rows and the dashboard/verdicts use the
    # same key, so raw-id lookup silently skipped them (owner 2026-12-12: no remainder).
    rows = {}
    for row in read_rows(table):
        key = row_key(row)
        if key:
            rows[key] = row
    by_path = {(r.get("path") or "").strip(): r for r in rows.values()}
    installed, root_of = resolve(root)
    con = _connect(db)
    done = {r[0] for r in con.execute("SELECT clip_id FROM finals")}
    wanted = set(speakers)
    accepted = keep = 0
    missing: list[tuple[str, str]] = []

    def insert(clip_id: str, speaker: str, source: str, files: dict[str, str]) -> None:
        if not dry_run:
            con.execute("INSERT INTO finals(clip_id, speaker, finalized_at, source, files) VALUES(?,?,?,?,?)",
                        (clip_id, speaker, now(), source, json.dumps(files)))
            con.execute("DELETE FROM rejects WHERE clip_id=?", (clip_id,))     # final beats rejected
            con.execute("DELETE FROM fix_requests WHERE clip_id=?", (clip_id,))  # a final clip needs no fix
        done.add(clip_id)

    # 1) the owner's accepted takes
    for clip_id, tags in con.execute(
            "SELECT clip_id, tags FROM verdicts WHERE verdict='accept'").fetchall():
        row = rows.get(clip_id)
        if row is None or clip_id in done or (wanted and row.get("speaker") not in wanted):
            continue
        label = chosen_label(clip_id, tags, installed)
        if not label:
            missing.append((clip_id, "no take label"))
            continue
        files = {name: sha256_of(path) for name, path in v3_files(root_of(clip_id), row["speaker"], row, label).items()
                 if path.is_file()}
        if "mastered" not in files:
            missing.append((clip_id, f"no mastered file for take {label}"))
            continue
        insert(clip_id, row["speaker"], "accepted", files)
        accepted += 1

    # 2) the owner's "angol maradjon" tags
    keeps: list[tuple[dict, str]] = []
    for clip_id, speaker in tagged_keeps(con):
        row = rows.get(clip_id)
        if row is not None and (not wanted or row.get("speaker") in wanted):
            keeps.append((row, "review tag"))
    # 3) every row of mapping/keep_original.tsv (owner-confirmed and machine suggestions)
    for clip_id, path, _note in owner_keeps(keep_file):
        row = rows.get(clip_id) if clip_id else by_path.get(path)
        if row is not None and (not wanted or row.get("speaker") in wanted):
            keeps.append((row, "keep_original.tsv"))
    for row, _why in keeps:
        clip_id = row_key(row)
        if clip_id in done:
            continue
        original = input_root / (row.get("path") or "")
        if not original.is_file():
            missing.append((clip_id, "original file missing"))
            continue
        insert(clip_id, row["speaker"], "keep_original", {"original": sha256_of(original)})
        keep += 1

    if dry_run:
        con.rollback()
    else:
        con.commit()
    con.close()
    return {"accepted": accepted, "keep_original": keep, "missing": missing, "dry_run": dry_run}


def check(*, root: Path, db: Path, table: Path, input_root: Path | None = None) -> int:
    """Verify that every finalized file is still byte-identical to what was recorded."""
    input_root = Path(input_root if input_root is not None else paths.INPUT)
    rows = {}
    for row in read_rows(table):
        key = row_key(row)
        if key:
            rows[key] = row
    installed, root_of = resolve(root)
    con = _connect(db)
    tags = {r[0]: r[1] for r in con.execute("SELECT clip_id, tags FROM verdicts")}
    bad = 0
    for clip_id, speaker, source, files in con.execute(
            "SELECT clip_id, speaker, source, files FROM finals").fetchall():
        row = rows.get(clip_id)
        if row is None:
            print(f"GONE    {clip_id}")
            bad += 1
            continue
        try:
            recorded = json.loads(files or "{}")
        except json.JSONDecodeError:
            recorded = {}
        if source == "keep_original":
            current = {"original": input_root / (row.get("path") or "")}
        else:
            label = chosen_label(clip_id, tags.get(clip_id, "[]"), installed)
            current = v3_files(root_of(clip_id), speaker, row, label) if label else {}
        for name, digest in recorded.items():
            path = current.get(name)
            if path is None or not Path(path).is_file() or sha256_of(Path(path)) != digest:
                print(f"CHANGED {clip_id} {name}")
                bad += 1
    con.close()
    print(f"finals check: {bad} changed files")
    return 1 if bad else 0


def all_speakers(db: Path, table: Path | None = None) -> list[str]:
    """The speakers to finalize.  Without ``table``: every speaker with verdicts.  With it:
    also every speaker of the lines table - the keep decisions (owner notes AND machine
    suggestions, owner 2026-12-12) span speakers that have no verdicts yet."""
    con = _connect(db)
    names = {r[0] for r in con.execute("SELECT DISTINCT speaker FROM verdicts")}
    con.close()
    if table is not None:
        names |= {(r.get("speaker") or "").strip() for r in read_rows(table)}
        names.discard("")
    return sorted(names)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--speaker", action="append", default=None, help="speaker slug (repeatable)")
    parser.add_argument("--all", action="store_true", help="every speaker that has verdicts")
    parser.add_argument("--root", type=Path, default=paths.DATA / "v3", help="the v3 output root")
    parser.add_argument("--db", type=Path, default=paths.STATE / "review" / "review.db")
    parser.add_argument("--table", type=Path, default=paths.STATE / "lines.tsv")
    parser.add_argument("--input-root", type=Path, default=paths.INPUT)
    parser.add_argument("--keep-file", type=Path, default=paths.ROOT / "mapping" / "keep_original.tsv")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args(argv)
    if args.check:
        return check(root=args.root, db=args.db, table=args.table, input_root=args.input_root)
    speakers = all_speakers(args.db, args.table) if args.all else (args.speaker or [])
    if not speakers:
        parser.error("give --speaker SLUG (repeatable) or --all")
    result = finalize(speakers, root=args.root, db=args.db, table=args.table, keep_file=args.keep_file,
                      input_root=args.input_root, dry_run=args.dry_run)
    verb = "would finalize" if result["dry_run"] else "finalized"
    print(f"{verb} {result['accepted']} accepted + {result['keep_original']} keep_original clips "
          f"({len(speakers)} speakers)")
    for clip_id, why in result["missing"]:
        print(f"SKIP {clip_id}: {why}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
