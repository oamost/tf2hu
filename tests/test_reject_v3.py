"""Tests for run.reject_v3: the owner's rejected clips are classified into ``rejects`` rows (no GPU, tmp data)."""

from __future__ import annotations

import json
import sqlite3
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

from run import finalize_v3 as fz  # noqa: E402
from run import reject_v3 as rj  # noqa: E402

HEADER = "speaker\tpath\tid\trule\thungarian\n"


def write_lines(table: Path, rows: list[tuple[str, str, str, str]]) -> None:
    table.write_text(HEADER + "".join("\t".join(r) + "\n" for r in rows), encoding="utf-8")


def write_db(db: Path, verdicts: list[tuple[str, str, str, list[str]]]) -> None:
    con = sqlite3.connect(db)
    con.execute("""CREATE TABLE verdicts(clip_id TEXT PRIMARY KEY, speaker TEXT NOT NULL, verdict TEXT NOT NULL,
                   comment TEXT NOT NULL DEFAULT '', tags TEXT NOT NULL DEFAULT '[]', updated_at TEXT NOT NULL)""")
    for clip, speaker, verdict, tags in verdicts:
        con.execute("INSERT INTO verdicts VALUES(?,?,?,?,?,'2026-12-14T00:00:00+01:00')",
                    (clip, speaker, verdict, "owner", json.dumps(tags)))
    con.commit()
    con.close()


def set_verdict(db: Path, clip: str, verdict: str) -> None:
    con = sqlite3.connect(db)
    con.execute("UPDATE verdicts SET verdict=? WHERE clip_id=?", (verdict, clip))
    con.commit()
    con.close()


def touch(path: Path, payload: bytes = b"RIFFxxxxWAVE") -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(payload)
    return path


@pytest.fixture()
def world(tmp_path):
    """medic: one rejected with a take tag, one rejected with the installed take, one rejected with no mastered
    file; heavy: an accepted clip; merasmus: an English-stay (final, so never a reject)."""
    root, state, inp = tmp_path / "v3", tmp_path / "state", tmp_path / "input"
    state.mkdir()
    table, db, keep = state / "lines.tsv", state / "review.db", tmp_path / "keep_original.tsv"
    write_lines(table, [
        ("medic", "sound/vo/medic_yes01.mp3", "MEDIC-0001", "tts"),
        ("medic", "sound/vo/medic_yes02.mp3", "MEDIC-0002", "tts"),
        ("medic", "sound/vo/medic_yes03.mp3", "MEDIC-0003", "tts"),
        ("heavy", "sound/vo/heavy_h01.mp3", "HEAVY-0001", "tts"),
        ("merasmus", "sound/vo/halloween_merasmus/sf12_ranged_attack07.mp3", "MERAS-0001", "copy"),
    ])
    write_db(db, [
        ("MEDIC-0001", "medic", "reject", ["újra kell generálni", "változat:M"]),
        ("MEDIC-0002", "medic", "reject", []),
        ("MEDIC-0003", "medic", "reject", ["változat:K"]),
        ("HEAVY-0001", "heavy", "accept", ["változat:A"]),
        ("MERAS-0001", "merasmus", "reject", ["angol maradjon"]),
    ])
    keep.write_text("path\tspeaker\tid\tnote\n", encoding="utf-8")
    touch(root / "mastered" / "M" / "medic" / "medic_yes01.wav")
    touch(root / "converted" / "M" / "medic" / "medic_yes01.wav")
    touch(root / "mastered" / "K" / "medic" / "medic_yes02.wav")          # installed take, no converted file
    touch(root / "mastered" / "A" / "heavy" / "heavy_h01.wav")
    touch(inp / "sound/vo/medic_yes01.mp3")
    (root / "batches" / "medic-000").mkdir(parents=True)
    (root / "batches" / "medic-000" / "entries.json").write_text(
        json.dumps({"MEDIC-0002": {"installed": "K"}}), encoding="utf-8")
    return {"root": root, "db": db, "table": table, "keep": keep, "input": inp}


def run_reject(w, speakers=("medic",), **kw):
    return rj.reject(list(speakers), root=w["root"], db=w["db"], table=w["table"], **kw)


def rejects(w) -> dict:
    con = sqlite3.connect(w["db"])
    out = {r[0]: (r[1], r[2], json.loads(r[3])) for r in
           con.execute("SELECT clip_id, speaker, source, files FROM rejects")}
    con.close()
    return out


def test_classify_records_the_rejected_take_with_hashes(world):
    result = run_reject(world)
    got = rejects(world)
    assert sorted(got) == ["MEDIC-0001", "MEDIC-0002"]
    assert got["MEDIC-0001"][0] == "medic" and got["MEDIC-0001"][1] == "rejected"
    assert set(got["MEDIC-0001"][2]) == {"mastered", "converted"}
    assert list(got["MEDIC-0002"][2]) == ["mastered"]                      # the installed take has no converted file
    assert result["rejected"] == 2
    assert [(clip, why) for clip, why in result["missing"]] == [("MEDIC-0003", "no mastered file for take K")]


def test_classify_skips_accepted_and_english_stay_clips(world):
    run_reject(world, speakers=("medic", "heavy", "merasmus"))
    assert "HEAVY-0001" not in rejects(world)                             # accepted, not rejected
    assert "MERAS-0001" not in rejects(world)                             # English-stay: locked by finalize


def test_classify_is_idempotent(world):
    run_reject(world)
    again = run_reject(world)
    assert again["rejected"] == 0 and len(rejects(world)) == 2


def test_dry_run_writes_nothing(world):
    result = run_reject(world, dry_run=True)
    assert result["dry_run"] is True and result["rejected"] == 2
    assert rejects(world) == {}


def test_prune_drops_rows_whose_verdict_changed(world):
    run_reject(world)
    set_verdict(world["db"], "MEDIC-0001", "accept")
    result = run_reject(world)
    assert result["pruned"] == 1
    assert sorted(rejects(world)) == ["MEDIC-0002"]


def test_finalizing_a_clip_clears_its_rejects_row(world):
    run_reject(world)
    assert "MEDIC-0001" in rejects(world)
    set_verdict(world["db"], "MEDIC-0001", "accept")                      # the owner flips it after all
    fz.finalize(["medic"], root=world["root"], db=world["db"], table=world["table"],
                keep_file=world["keep"], input_root=world["input"])
    assert "MEDIC-0001" not in rejects(world)                             # final beats rejected


def test_check_detects_a_changed_file(world):
    run_reject(world)
    assert rj.check(root=world["root"], db=world["db"], table=world["table"]) == 0
    (world["root"] / "mastered" / "M" / "medic" / "medic_yes01.wav").write_bytes(b"RIFFother")
    assert rj.check(root=world["root"], db=world["db"], table=world["table"]) == 1


def test_check_flags_a_stale_row(world):
    run_reject(world)
    set_verdict(world["db"], "MEDIC-0002", "clear")
    assert rj.check(root=world["root"], db=world["db"], table=world["table"]) == 1


# ---- owner 2026-12-14: fix requests (the yellow state of a rejected clip) ----------------------------------------

def add_request(w, clip: str, status: str = "requested") -> None:
    con = sqlite3.connect(w["db"])
    con.execute(fz.FIXREQ_DDL)
    con.execute("INSERT INTO fix_requests(clip_id, speaker, reason, variants, status, requested_at, updated_at)"
                " VALUES(?,?,?,?,?,?,?)", (clip, "medic", "wrong word", "3 new takes", status,
                                           "2026-12-14T10:00:00+01:00", "2026-12-14T10:00:00+01:00"))
    con.commit()
    con.close()


def requests(w) -> dict:
    con = sqlite3.connect(w["db"])
    out = {r[0]: r[1] for r in con.execute("SELECT clip_id, status FROM fix_requests")}
    con.close()
    return out


def test_regenerated_clip_marks_its_request_done(world):
    run_reject(world)
    add_request(world, "MEDIC-0001")
    con = sqlite3.connect(world["db"])
    con.execute("DELETE FROM verdicts WHERE clip_id='MEDIC-0001'")         # run.v3_steps.step_ready after the regeneration
    con.commit()
    con.close()
    run_reject(world)
    assert requests(world) == {"MEDIC-0001": "done"}
    assert "MEDIC-0001" not in rejects(world)


def test_flipped_verdict_withdraws_the_request(world):
    run_reject(world)
    add_request(world, "MEDIC-0001")
    set_verdict(world["db"], "MEDIC-0001", "accept")
    run_reject(world)
    assert requests(world) == {}


def test_dry_run_keeps_the_requests(world):
    run_reject(world)
    add_request(world, "MEDIC-0001")
    set_verdict(world["db"], "MEDIC-0001", "accept")
    run_reject(world, dry_run=True)
    assert requests(world) == {"MEDIC-0001": "requested"}


def test_finalizing_a_clip_clears_its_request(world):
    run_reject(world)
    add_request(world, "MEDIC-0001")
    set_verdict(world["db"], "MEDIC-0001", "accept")
    fz.finalize(["medic"], root=world["root"], db=world["db"], table=world["table"],
                keep_file=world["keep"], input_root=world["input"])
    assert requests(world) == {}
