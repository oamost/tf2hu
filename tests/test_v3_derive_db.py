"""Pipeline v3 derived MvM approvals: verdict DB helpers (stdlib sqlite only, no GPU)."""
import json
import re
import sqlite3

from run import v3_derive_db as vdb

DDL = """CREATE TABLE IF NOT EXISTS verdicts(
    clip_id TEXT PRIMARY KEY, speaker TEXT NOT NULL, verdict TEXT NOT NULL CHECK(verdict IN ('accept','reject','open')),
    comment TEXT NOT NULL DEFAULT '', tags TEXT NOT NULL DEFAULT '[]', updated_at TEXT NOT NULL);
  CREATE TABLE IF NOT EXISTS verdict_log(
    id INTEGER PRIMARY KEY AUTOINCREMENT, clip_id TEXT NOT NULL, speaker TEXT NOT NULL, verdict TEXT NOT NULL,
    comment TEXT NOT NULL DEFAULT '', tags TEXT NOT NULL DEFAULT '[]', at TEXT NOT NULL);"""


def tags(*items):
    return json.dumps(list(items))


def make_db(path, rows=(), log=()):
    con = sqlite3.connect(str(path))
    con.executescript(DDL)
    con.executemany(
        "INSERT INTO verdicts(clip_id, speaker, verdict, comment, tags, updated_at) VALUES(?,?,?,?,?,?)", rows)
    con.executemany(
        "INSERT INTO verdict_log(clip_id, speaker, verdict, comment, tags, at) VALUES(?,?,?,?,?,?)", log)
    con.commit()
    con.close()


def read_rows(path):
    con = sqlite3.connect(str(path))
    con.row_factory = sqlite3.Row
    rows = {r["clip_id"]: dict(r) for r in con.execute("SELECT * FROM verdicts")}
    log = [dict(r) for r in con.execute("SELECT * FROM verdict_log ORDER BY id")]
    con.close()
    return rows, log


def test_accepted_choices_ignores_reject_open_and_missing_variant(tmp_path):
    p = tmp_path / "review.db"
    make_db(p, rows=[
        ("a1", "heavy", "accept", "", tags("változat:C"), "t"),
        ("a2", "heavy", "accept", "", tags("automatikus", "változat:J"), "t"),
        ("a3", "heavy", "accept", "", tags("nincs itt"), "t"),
        ("a4", "heavy", "accept", "", tags("változat:Z"), "t"),
        ("a5", "heavy", "accept", "", tags("változat:B", "változat:D"), "t"),
        ("r1", "heavy", "reject", "", tags("változat:B"), "t"),
        ("o1", "heavy", "open", "", tags("változat:D"), "t"),
    ])
    assert vdb.accepted_choices(p) == {"a1": "C", "a2": "J", "a5": "B"}


def test_write_auto_approvals_inserts_rows_and_log(tmp_path):
    p = tmp_path / "review.db"
    now = "2026-12-08T20:56:16+01:00"
    items = [
        {"clip_id": "heavy-mvm-001", "speaker": "heavy", "label": "C", "source_id": "heavy-1234"},
        {"clip_id": "heavy-mvm-002", "speaker": "heavy", "label": "G", "source_id": "heavy-1250"},
    ]
    assert vdb.write_auto_approvals(p, items, now=now) == 2
    rows, log = read_rows(p)
    first = rows["heavy-mvm-001"]
    assert first["verdict"] == "accept"
    assert first["speaker"] == "heavy"
    assert json.loads(first["tags"]) == ["változat:C", "automatikus"]
    assert first["comment"] == "automatikusan a(z) heavy-1234 normál sorból"
    assert first["updated_at"] == now
    second = rows["heavy-mvm-002"]
    assert json.loads(second["tags"]) == ["változat:G", "automatikus"]
    assert re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d[+-]\d\d:\d\d", second["updated_at"])
    assert [(e["clip_id"], e["verdict"], e["tags"]) for e in log] == [
        ("heavy-mvm-001", "accept", tags("változat:C", "automatikus")),
        ("heavy-mvm-002", "accept", tags("változat:G", "automatikus")),
    ]
    assert log[0]["at"] == now
    assert log[0]["comment"] == "automatikusan a(z) heavy-1234 normál sorból"
    assert log[1]["at"] == second["updated_at"]


def test_write_auto_approvals_skips_owner_but_updates_earlier_automatic(tmp_path):
    p = tmp_path / "review.db"
    make_db(p, rows=[
        ("owner1", "heavy", "reject", "nem jó", tags("változat:A"), "2026-12-01T10:00:00+01:00"),
        ("auto1", "heavy", "accept", "automatikusan a(z) heavy-1 normál sorból",
         tags("változat:B", "automatikus"), "2026-12-02T10:00:00+01:00"),
    ])
    now = "2026-12-09T08:00:00+01:00"
    items = [
        {"clip_id": "owner1", "speaker": "heavy", "label": "D", "source_id": "heavy-9"},
        {"clip_id": "auto1", "speaker": "heavy", "label": "E", "source_id": "heavy-10"},
        {"clip_id": "new1", "speaker": "heavy", "label": "F", "source_id": "heavy-11"},
    ]
    assert vdb.write_auto_approvals(p, items, now=now) == 2
    rows, log = read_rows(p)
    owner = rows["owner1"]
    assert owner["verdict"] == "reject"
    assert owner["comment"] == "nem jó"
    assert json.loads(owner["tags"]) == ["változat:A"]
    assert owner["updated_at"] == "2026-12-01T10:00:00+01:00"
    updated = rows["auto1"]
    assert updated["verdict"] == "accept"
    assert json.loads(updated["tags"]) == ["változat:E", "automatikus"]
    assert updated["comment"] == "automatikusan a(z) heavy-10 normál sorból"
    assert updated["updated_at"] == now
    assert rows["new1"]["verdict"] == "accept"
    assert [e["clip_id"] for e in log] == ["auto1", "new1"]
    assert all(e["verdict"] == "accept" for e in log)


def test_owner_decided(tmp_path):
    p = tmp_path / "review.db"
    make_db(p, rows=[
        ("c1", "soldier", "accept", "", tags("változat:A"), "t"),
        ("c2", "soldier", "accept", "", tags("változat:C", "automatikus"), "t"),
        ("c3", "soldier", "reject", "nem", tags("változat:B"), "t"),
    ])
    assert vdb.owner_decided(p, ["c1", "c2", "c3", "c4"]) == {"c1", "c3"}
    assert vdb.owner_decided(p, []) == set()


def test_owner_decided_from_verdict_log_with_stale_auto_tag(tmp_path):
    p = tmp_path / "review.db"
    make_db(p, rows=[
        ("d1", "heavy", "reject", "kiejtés rossz", tags("változat:C", "automatikus"),
         "2026-12-03T10:00:00+01:00"),
    ], log=[
        ("d1", "heavy", "accept", "automatikusan a(z) heavy-1 normál sorból",
         tags("változat:C", "automatikus"), "2026-12-02T10:00:00+01:00"),
        ("d1", "heavy", "reject", "kiejtés rossz", tags("kiejtés / rossz szó"),
         "2026-12-03T10:00:00+01:00"),
        ("d3", "heavy", "reject", "hangsúly rossz", tags("hangsúly"), "2026-12-03T11:00:00+01:00"),
    ])
    assert vdb.owner_decided(p, ["d1", "d2", "d3"]) == {"d1", "d3"}
    now = "2026-12-09T08:00:00+01:00"
    items = [{"clip_id": "d1", "speaker": "heavy", "label": "A", "source_id": "heavy-99"}]
    assert vdb.write_auto_approvals(p, items, now=now) == 0
    rows, log = read_rows(p)
    assert rows["d1"]["verdict"] == "reject"
    assert rows["d1"]["comment"] == "kiejtés rossz"
    assert json.loads(rows["d1"]["tags"]) == ["változat:C", "automatikus"]
    assert rows["d1"]["updated_at"] == "2026-12-03T10:00:00+01:00"
    assert len(log) == 3


def test_owner_decided_ignores_automatic_log_rows(tmp_path):
    p = tmp_path / "review.db"
    make_db(p, rows=[
        ("e1", "heavy", "accept", "automatikusan a(z) heavy-2 normál sorból",
         tags("változat:B", "automatikus"), "2026-12-02T10:00:00+01:00"),
    ], log=[
        ("e1", "heavy", "accept", "automatikusan a(z) heavy-1 normál sorból",
         tags("változat:A", "automatikus"), "2026-12-01T10:00:00+01:00"),
        ("e1", "heavy", "accept", "automatikusan a(z) heavy-2 normál sorból",
         tags("változat:B", "automatikus"), "2026-12-02T10:00:00+01:00"),
    ])
    assert vdb.owner_decided(p, ["e1"]) == set()
    now = "2026-12-09T08:00:00+01:00"
    items = [{"clip_id": "e1", "speaker": "heavy", "label": "E", "source_id": "heavy-10"}]
    assert vdb.write_auto_approvals(p, items, now=now) == 1
    rows, log = read_rows(p)
    assert rows["e1"]["verdict"] == "accept"
    assert json.loads(rows["e1"]["tags"]) == ["változat:E", "automatikus"]
    assert rows["e1"]["updated_at"] == now
    assert [e["clip_id"] for e in log] == ["e1", "e1", "e1"]


def test_missing_db_is_empty(tmp_path):
    p = tmp_path / "nincs.db"
    assert vdb.accepted_choices(p) == {}
    assert vdb.owner_decided(p, ["x"]) == set()
    assert vdb.write_auto_approvals(p, [], now=None) == 0
    assert not p.exists()

    empty = tmp_path / "empty.db"
    sqlite3.connect(str(empty)).close()
    assert vdb.accepted_choices(empty) == {}
    assert vdb.owner_decided(empty, ["x"]) == set()
