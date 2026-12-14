"""Phase 3 (./v3.sh derive) may only start when every rejected clip is fixed (owner 2026-12-14): the guard counts open rejects."""

from __future__ import annotations

import sqlite3
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

from run import v3_derive_db  # noqa: E402


def make_db(path: Path, verdicts: list[tuple[str, str]], finals: list[str] | None = None) -> None:
    con = sqlite3.connect(path)
    con.executescript(v3_derive_db.SCHEMA)
    for clip, verdict in verdicts:
        con.execute("INSERT INTO verdicts VALUES(?,?,?,'','[]','2026-12-14T00:00:00+01:00')", (clip, clip.split("-")[0].lower(), verdict))
    if finals is not None:
        con.execute("CREATE TABLE finals(clip_id TEXT PRIMARY KEY, speaker TEXT NOT NULL, finalized_at TEXT NOT NULL, source TEXT NOT NULL, files TEXT NOT NULL DEFAULT '{}')")
        for clip in finals:
            con.execute("INSERT INTO finals VALUES(?,?,?,?,?)", (clip, "x", "2026-12-14", "accepted", "{}"))
    con.commit()
    con.close()


def test_no_database_means_nothing_open(tmp_path):
    assert v3_derive_db.open_rejects(tmp_path / "missing.db") == []


def test_open_rejects_are_listed(tmp_path):
    db = tmp_path / "review.db"
    make_db(db, [("MEDIC-0001", "reject"), ("MEDIC-0002", "accept"), ("HEAVY-0001", "reject"), ("HEAVY-0002", "open")], finals=[])
    assert v3_derive_db.open_rejects(db) == ["HEAVY-0001", "MEDIC-0001"]


def test_a_final_clip_is_not_an_open_reject(tmp_path):
    db = tmp_path / "review.db"
    make_db(db, [("MEDIC-0001", "reject"), ("MEDIC-0002", "reject")], finals=["MEDIC-0001"])     # English-stay: final beats rejected
    assert v3_derive_db.open_rejects(db) == ["MEDIC-0002"]


def test_database_without_finals_table(tmp_path):
    db = tmp_path / "review.db"
    make_db(db, [("MEDIC-0001", "reject")])
    assert v3_derive_db.open_rejects(db) == ["MEDIC-0001"]


def test_everything_fixed_means_empty(tmp_path):
    db = tmp_path / "review.db"
    make_db(db, [("MEDIC-0001", "accept"), ("MEDIC-0002", "accept")], finals=["MEDIC-0001", "MEDIC-0002"])
    assert v3_derive_db.open_rejects(db) == []


def test_main_guard_refuses_while_rejects_are_open(tmp_path, monkeypatch, capsys):
    from common import paths
    from run import v3_main
    (tmp_path / "review").mkdir()
    make_db(tmp_path / "review" / "review.db", [("MEDIC-0001", "reject")], finals=[])
    monkeypatch.setattr(paths, "STATE", tmp_path)
    assert v3_main._derive_blocked() is True
    assert "REFUSED" in capsys.readouterr().out
    make_db(tmp_path / "review" / "clean.db", [("MEDIC-0001", "accept")], finals=["MEDIC-0001"])
    (tmp_path / "review" / "review.db").unlink()
    (tmp_path / "review" / "clean.db").rename(tmp_path / "review" / "review.db")
    assert v3_main._derive_blocked() is False
