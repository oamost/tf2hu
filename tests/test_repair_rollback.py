"""run.repair_rollback: remember / apply / rollback of the owner's review state around a repair batch (hermetic sqlite + json)."""

from __future__ import annotations

import json
import sqlite3
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

from run import repair_rollback as rb  # noqa: E402


def make_env(tmp_path):
    db = tmp_path / "review.db"
    with sqlite3.connect(db) as c:
        c.execute("CREATE TABLE rejects(clip_id TEXT PRIMARY KEY, speaker TEXT NOT NULL, rejected_at TEXT NOT NULL, source TEXT NOT NULL, files TEXT NOT NULL DEFAULT '{}')")
        c.execute("CREATE TABLE verdicts(clip_id TEXT PRIMARY KEY, speaker TEXT NOT NULL, verdict TEXT NOT NULL, comment TEXT NOT NULL DEFAULT '', tags TEXT NOT NULL DEFAULT '[]', updated_at TEXT NOT NULL)")
        c.execute("CREATE TABLE finals(clip_id TEXT PRIMARY KEY, speaker TEXT NOT NULL, finalized_at TEXT NOT NULL, source TEXT NOT NULL, files TEXT NOT NULL DEFAULT '{}')")
        for i in ("E-1", "E-2"):
            c.execute("INSERT INTO rejects VALUES(?,?,?,?,?)", (i, "engineer", "t", "drama3", "{}"))
            c.execute("INSERT INTO verdicts VALUES(?,?,?,?,?,?)", (i, "engineer", "reject", "rossz", "[]", "t"))
        c.execute("INSERT INTO finals VALUES('E-3','engineer','t','accepted','{}')")
        c.execute("INSERT INTO verdicts VALUES('E-3','engineer','accept','','[]','t')")
    cand = tmp_path / "candidates.json"
    cand.write_text(json.dumps({"E-1": {"takes": [{"label": "A"}]}, "E-3": {"takes": []}}), encoding="utf-8")
    return db, cand, tmp_path / "rollback.json"


def count(db, table):
    with sqlite3.connect(db) as c:
        return c.execute(f"SELECT count(*) FROM {table}").fetchone()[0]


def test_remember_records_each_id_once_and_apply_clears_review_state(tmp_path):
    db, cand, store = make_env(tmp_path)
    assert rb.remember(store, db, cand, ["E-1", "E-2"]) == 2
    assert rb.remember(store, db, cand, ["E-1", "E-2"]) == 0               # first state wins (a second batch must not overwrite it)
    rec = json.loads(store.read_text())
    assert rec["E-1"]["entry"] == {"takes": [{"label": "A"}]} and rec["E-2"]["entry"] is None and rec["E-1"]["rejects"]["source"] == "drama3"
    assert rb.apply(db, ["E-1", "E-2", "E-3"]) == {"rejects": 2, "verdicts": 2}    # E-3 is final: untouched
    assert count(db, "rejects") == 0 and count(db, "verdicts") == 1


def test_rollback_restores_entries_rejects_and_verdicts(tmp_path):
    db, cand, store = make_env(tmp_path)
    rb.remember(store, db, cand, ["E-1", "E-2"])
    rb.apply(db, ["E-1", "E-2"])
    cand.write_text(json.dumps({"E-1": {"takes": [{"label": "T"}]}, "E-2": {"takes": [{"label": "A"}]}, "E-3": {"takes": []}}), encoding="utf-8")
    out = rb.rollback(store, db, cand)
    assert out["restored"] == ["E-1", "E-2"] and out["locked"] == []
    data = json.loads(cand.read_text())
    assert data["E-1"] == {"takes": [{"label": "A"}]} and "E-2" not in data and "E-3" in data     # E-2 had no entry before
    assert count(db, "rejects") == 2 and count(db, "verdicts") == 3


def test_rollback_skips_clips_that_became_final(tmp_path):
    db, cand, store = make_env(tmp_path)
    rb.remember(store, db, cand, ["E-1"])
    rb.apply(db, ["E-1"])
    with sqlite3.connect(db) as c:
        c.execute("INSERT INTO finals VALUES('E-1','engineer','t','accepted','{}')")
    out = rb.rollback(store, db, cand)
    assert out == {"restored": [], "locked": ["E-1"]} and count(db, "rejects") == 1       # only E-2's untouched reject row remains


def test_backup_copies_once(tmp_path):
    db, cand, _ = make_env(tmp_path)
    assert sorted(rb.backup(db, cand, tmp_path / "bk")) == ["candidates.json", "review.db"]
    assert rb.backup(db, cand, tmp_path / "bk") == []
