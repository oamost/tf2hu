"""Verdict DB helpers for pipeline v3: MvM lines derived from accepted normal lines.

The dashboard (dashboard/Services/ReviewStore.cs) owns the schema; this module writes
the same tables with the same DDL and tag conventions, so the dashboard shows derived
clips as already approved.
"""
import json
import os
import re
import sqlite3
from datetime import datetime

VARIANT_TAG = re.compile(r"^változat:([A-O])$")
AUTO_TAG = "automatikus"

SCHEMA = """CREATE TABLE IF NOT EXISTS verdicts(
    clip_id TEXT PRIMARY KEY, speaker TEXT NOT NULL, verdict TEXT NOT NULL CHECK(verdict IN ('accept','reject','open')),
    comment TEXT NOT NULL DEFAULT '', tags TEXT NOT NULL DEFAULT '[]', updated_at TEXT NOT NULL);
  CREATE TABLE IF NOT EXISTS verdict_log(
    id INTEGER PRIMARY KEY AUTOINCREMENT, clip_id TEXT NOT NULL, speaker TEXT NOT NULL, verdict TEXT NOT NULL,
    comment TEXT NOT NULL DEFAULT '', tags TEXT NOT NULL DEFAULT '[]', at TEXT NOT NULL);
  CREATE INDEX IF NOT EXISTS ix_verdicts_speaker ON verdicts(speaker, verdict);"""


def _tags(raw):
    try:
        value = json.loads(raw or "[]")
    except (TypeError, ValueError):
        return []
    if not isinstance(value, list):
        return []
    return [t for t in value if isinstance(t, str)]


def open_rejects(db_path):
    """Sorted ids of the rejected clips that are not fixed yet (a final clip counts as fixed).

    Owner 2026-12-14: phase 3 (``./v3.sh derive``) may start only when this list is empty -
    under no circumstances earlier.  A missing database has nothing open.
    """
    if not os.path.exists(db_path):
        return []
    with sqlite3.connect(str(db_path)) as con:
        try:
            rows = con.execute("SELECT clip_id FROM verdicts WHERE verdict='reject'").fetchall()
        except sqlite3.OperationalError:
            return []
        try:
            final = {r[0] for r in con.execute("SELECT clip_id FROM finals")}
        except sqlite3.OperationalError:
            final = set()
    return sorted(r[0] for r in rows if r[0] not in final)


def accepted_choices(db_path):
    """{clip_id: take label A..J} for accepted verdicts carrying a 'változat:X' tag."""
    if not os.path.exists(db_path):
        return {}
    try:
        with sqlite3.connect(str(db_path)) as con:
            rows = con.execute("SELECT clip_id, tags FROM verdicts WHERE verdict='accept'").fetchall()
    except sqlite3.Error:
        return {}
    out = {}
    for clip_id, raw in rows:
        for tag in _tags(raw):
            match = VARIANT_TAG.match(tag)
            if match:
                out[clip_id] = match.group(1)
                break
    return out


def write_auto_approvals(db_path, items, now=None):
    """Upsert automatic accepts (+ log entries); never overwrite an owner verdict."""
    items = list(items)
    if not items:
        return 0
    stamp = now or datetime.now().astimezone().isoformat(timespec="seconds")
    con = sqlite3.connect(str(db_path))
    try:
        con.executescript(SCHEMA)
        written = 0
        with con:
            judged = _judged_by_owner(con, [item["clip_id"] for item in items])
            for item in items:
                clip_id = item["clip_id"]
                if clip_id in judged:
                    continue
                tags = json.dumps(["változat:" + item["label"], AUTO_TAG])
                comment = f"automatikusan a(z) {item['source_id']} normál sorból"
                con.execute(
                    "INSERT INTO verdicts(clip_id, speaker, verdict, comment, tags, updated_at)"
                    " VALUES(?,?,?,?,?,?)"
                    " ON CONFLICT(clip_id) DO UPDATE SET speaker=excluded.speaker, verdict=excluded.verdict,"
                    " comment=excluded.comment, tags=excluded.tags, updated_at=excluded.updated_at",
                    (clip_id, item["speaker"], "accept", comment, tags, stamp))
                con.execute(
                    "INSERT INTO verdict_log(clip_id, speaker, verdict, comment, tags, at)"
                    " VALUES(?,?,?,?,?,?)",
                    (clip_id, item["speaker"], "accept", comment, tags, stamp))
                written += 1
    finally:
        con.close()
    return written


def _judged_by_owner(con, clip_ids):
    """Subset of clip_ids judged by the owner: no 'automatikus' tag on the verdict row
    or on any verdict_log row for the clip (the dashboard may keep a stale auto tag)."""
    clip_ids = list(clip_ids)
    if not clip_ids:
        return set()
    marks = ",".join("?" * len(clip_ids))
    out = set()
    for table in ("verdicts", "verdict_log"):
        for clip_id, raw in con.execute(
                f"SELECT clip_id, tags FROM {table} WHERE clip_id IN ({marks})", clip_ids):
            if AUTO_TAG not in _tags(raw):
                out.add(clip_id)
    return out


def owner_decided(db_path, clip_ids):
    """Subset of clip_ids judged by the owner (see _judged_by_owner)."""
    clip_ids = list(clip_ids)
    if not clip_ids or not os.path.exists(db_path):
        return set()
    try:
        with sqlite3.connect(str(db_path)) as con:
            return _judged_by_owner(con, clip_ids)
    except sqlite3.Error:
        return set()
