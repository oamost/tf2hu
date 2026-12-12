"""Tests for run.finalize_v3: the accepted takes and the owner-confirmed English-stays become ``finals`` rows (no GPU, tmp data)."""

from __future__ import annotations

import json
import sqlite3
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

from run import finalize_v3 as fz  # noqa: E402

HEADER = "speaker\tpath\tid\trule\thungarian\n"


def write_lines(table: Path, rows: list[tuple[str, str, str, str]]) -> None:
    table.write_text(HEADER + "".join("\t".join(r) + "\n" for r in rows), encoding="utf-8")


def write_db(db: Path, verdicts: list[tuple[str, str, str, list[str]]]) -> None:
    con = sqlite3.connect(db)
    con.execute("""CREATE TABLE verdicts(clip_id TEXT PRIMARY KEY, speaker TEXT NOT NULL, verdict TEXT NOT NULL,
                   comment TEXT NOT NULL DEFAULT '', tags TEXT NOT NULL DEFAULT '[]', updated_at TEXT NOT NULL)""")
    for clip, speaker, verdict, tags in verdicts:
        con.execute("INSERT INTO verdicts VALUES(?,?,?,?,?,'2026-12-12T00:00:00+01:00')",
                    (clip, speaker, verdict, "owner", json.dumps(tags)))
    con.commit()
    con.close()


def touch(path: Path, payload: bytes = b"RIFFxxxxWAVE") -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(payload)
    return path


@pytest.fixture()
def world(tmp_path):
    """Two speakers, one accepted tts row, one tagged keep row, one keep-file row, one untouched copy row."""
    root, state, inp = tmp_path / "v3", tmp_path / "state", tmp_path / "input"
    state.mkdir()
    table, db, keep = state / "lines.tsv", state / "review.db", tmp_path / "keep_original.tsv"
    write_lines(table, [
        ("medic", "sound/vo/medic_yes01.mp3", "MEDIC-0001", "tts"),             # accepted, tag says take M
        ("medic", "sound/vo/medic_yes02.mp3", "MEDIC-0002", "tts"),             # accepted, no tag -> installed label
        ("medic", "sound/vo/medic_yes03.mp3", "MEDIC-0003", "tts"),             # accepted but its mastered file is gone
        ("merasmus", "sound/vo/halloween_merasmus/sf12_ranged_attack07.mp3", "MERAS-0001", "copy"),   # tagged "angol maradjon"
        ("heavy", "sound/vo/heavy_h01.mp3", "HEAVY-0001", "copy"),              # owner note in keep_original.tsv
        ("heavy", "sound/vo/heavy_h02.mp3", "HEAVY-0002", "copy"),              # machine suggestion: locked too (owner 2026-12-12)
    ])
    write_db(db, [
        ("MEDIC-0001", "medic", "accept", ["változat:M"]),
        ("MEDIC-0002", "medic", "accept", []),
        ("MEDIC-0003", "medic", "accept", ["változat:K"]),
        ("MERAS-0001", "merasmus", "reject", ["angol maradjon"]),
        ("HEAVY-0002", "heavy", "reject", []),
    ])
    keep.write_text(
        "path\tspeaker\tid\tnote\n"
        "sound/vo/heavy_h01.mp3\theavy\tHEAVY-0001\towner review: the English original stays\n"
        "sound/vo/heavy_h02.mp3\theavy\tHEAVY-0002\tmachine suggestion (owner pattern), not yet confirmed\n",
        encoding="utf-8")
    touch(root / "mastered" / "M" / "medic" / "medic_yes01.wav", b"RIFF-M-mastered")
    touch(root / "converted" / "M" / "medic" / "medic_yes01.wav", b"RIFF-M-converted")
    touch(root / "mastered" / "K" / "medic" / "medic_yes02.wav", b"RIFF-K-mastered")
    touch(root / "converted" / "K" / "medic" / "medic_yes02.wav", b"RIFF-K-converted")
    touch(inp / "sound/vo/heavy_h01.mp3")
    touch(inp / "sound/vo/heavy_h02.mp3")
    touch(inp / "sound/vo/halloween_merasmus/sf12_ranged_attack07.mp3")
    entries = root / "batches" / "medic-000"
    entries.mkdir(parents=True)
    (entries / "entries.json").write_text(json.dumps({"MEDIC-0002": {"installed": "K"}, "MEDIC-0001": {"installed": "A"}}),
                                         encoding="utf-8")
    return {"root": root, "db": db, "table": table, "keep": keep, "input": inp}


def run_finalize(w, **kw):
    return fz.finalize(["medic", "merasmus", "heavy"], root=w["root"], db=w["db"], table=w["table"],
                       keep_file=w["keep"], input_root=w["input"], **kw)


def finals(w) -> dict:
    con = sqlite3.connect(w["db"])
    out = {r[0]: (r[1], r[2], r[3], json.loads(r[4])) for r in
           con.execute("SELECT clip_id, speaker, finalized_at, source, files FROM finals")}
    con.close()
    return out


def test_chosen_label_prefers_the_owner_tag_then_the_installed_take():
    installed = {"MEDIC-0001": "A"}
    assert fz.chosen_label("MEDIC-0001", json.dumps(["változat:m"]), installed) == "M"
    assert fz.chosen_label("MEDIC-0001", "[]", installed) == "A"
    assert fz.chosen_label("NEW-0001", "[]", installed) is None
    assert fz.chosen_label("NEW-0001", "not json", {}) is None


def test_owner_keeps_locks_machine_suggestions_too(world):
    """Owner 2026-12-12: every keep_original.tsv row is a keep decision - the machine
    suggestions lock with the owner-confirmed ones (the re-comb marked 45 more)."""
    rows = fz.owner_keeps(world["keep"])
    assert [(i, p) for i, p, _ in rows] == [("HEAVY-0001", "sound/vo/heavy_h01.mp3"),
                                            ("HEAVY-0002", "sound/vo/heavy_h02.mp3")]


def test_finalize_locks_accepted_and_owner_keeps(world):
    result = run_finalize(world)
    got = finals(world)
    assert sorted(got) == ["HEAVY-0001", "HEAVY-0002", "MEDIC-0001", "MEDIC-0002", "MERAS-0001"]
    assert got["MEDIC-0001"][0] == "medic" and got["MEDIC-0001"][2] == "accepted"
    assert set(got["MEDIC-0001"][3]) == {"mastered", "converted"}          # the take the owner tagged (M)
    assert got["MEDIC-0002"][3]["mastered"] != got["MEDIC-0001"][3]["mastered"]   # the installed take (K)
    assert got["MERAS-0001"][2] == "keep_original" and list(got["MERAS-0001"][3]) == ["original"]
    assert got["HEAVY-0001"][2] == "keep_original"
    assert got["HEAVY-0002"][2] == "keep_original"                         # machine suggestion locks too
    assert result["accepted"] == 2 and result["keep_original"] == 3
    assert [(clip, why) for clip, why in result["missing"]] == [("MEDIC-0003", "no mastered file for take K")]


def test_finalize_is_idempotent(world):
    run_finalize(world)
    again = run_finalize(world)
    assert again["accepted"] == 0 and again["keep_original"] == 0
    assert len(finals(world)) == 5


def test_dry_run_writes_nothing(world):
    result = run_finalize(world, dry_run=True)
    assert result["dry_run"] is True and result["accepted"] == 2
    assert finals(world) == {}


def test_missing_original_file_is_reported_not_locked(world):
    (world["input"] / "sound/vo/heavy_h01.mp3").unlink()
    result = run_finalize(world)
    assert "HEAVY-0001" not in finals(world)
    assert ("HEAVY-0001", "original file missing") in result["missing"]


def test_check_detects_a_changed_delivered_file(world):
    run_finalize(world)
    assert fz.check(root=world["root"], db=world["db"], table=world["table"], input_root=world["input"]) == 0
    (world["root"] / "mastered" / "M" / "medic" / "medic_yes01.wav").write_bytes(b"RIFFother")
    assert fz.check(root=world["root"], db=world["db"], table=world["table"], input_root=world["input"]) == 1


def test_finalize_locks_keeps_of_id_less_rows(world):
    """NS- rows: 575 keep rows point at lines.tsv rows without an id.  The dashboard and
    apply_review resolve them with run.tts_batch.row_key; finalize used raw ids only and
    silently skipped them (owner 2026-12-12: every keep row locks, no remainder)."""
    from run.tts_batch import row_key
    with world["table"].open("a", encoding="utf-8") as fh:
        fh.write("medic\tsound/vo/medic_laugh01.mp3\t\trvc_only\n")            # no id -> NS- key
    with world["keep"].open("a", encoding="utf-8") as fh:
        fh.write("sound/vo/medic_laugh01.mp3\tmedic\t\tmachine suggestion (owner pattern), not yet confirmed\n")
    touch(world["input"] / "sound/vo/medic_laugh01.mp3")
    result = run_finalize(world)
    ns = row_key({"id": "", "path": "sound/vo/medic_laugh01.mp3"})
    got = finals(world)
    assert ns in got and got[ns][0] == "medic" and got[ns][2] == "keep_original"
    assert list(got[ns][3]) == ["original"]
    assert result["keep_original"] == 4                                         # MERAS-0001 + 2 HEAVY + the NS- row


def test_all_speakers_covers_the_table_too(world):
    """Owner 2026-12-12: the machine suggestions span 9 speakers, some without verdicts
    yet - --all must lock their keeps too, so the speaker scope includes the table."""
    with world["table"].open("a", encoding="utf-8") as fh:
        fh.write("scout\tsound/vo/scout_x01.mp3\tSCOUT-9999\ttts\n")
    assert "scout" not in fz.all_speakers(world["db"])                         # verdicts only
    assert "scout" in fz.all_speakers(world["db"], world["table"])             # + the lines table
    assert {"medic", "heavy", "merasmus"} <= set(fz.all_speakers(world["db"], world["table"]))
