"""Fifteen takes per line (owner 2026-12-09): A-J are the ten variants, K-O five ORIGINAL takes (plain text, no swap, no alternative tags)."""
from run import v3_rank, v3_steps, v3_tts
from run import v3_derive_db as vdb


def test_labels_cover_fifteen_takes_and_the_originals_are_k_to_o():
    assert v3_steps.LABELS == "ABCDEFGHIJKLMNO" and v3_steps.ORIGINAL_LABELS == "KLMNO"


def test_original_takes_mirror_the_five_step_sampling_ladder():
    for i, lab in enumerate("KLMNO"):
        assert v3_tts.profile_for(lab) == v3_tts.TAKE_PROFILES[i]


def test_rank_lists_the_original_takes_first_on_the_dashboard():
    scored = {f"L~{lab}": {"verdict": "ok", "hyp": "x", "wer": 0.0, "duration_s": 2.0} for lab in "ABKLO"}
    entry = v3_rank.candidate_entry("L", "heavy", scored, 2.0, wavs={}, texts={})
    assert [t["label"] for t in entry["takes"]] == ["K", "L", "O", "A", "B"]


def test_an_accepted_original_take_is_a_valid_choice(tmp_path):
    import sqlite3, json
    db = tmp_path / "r.db"
    con = sqlite3.connect(db)
    con.executescript(vdb.SCHEMA)
    con.execute("INSERT INTO verdicts VALUES('a1','heavy','accept',?,?,?)", ("", json.dumps(["változat:K"]), "2026-12-09T10:00:00+01:00"))
    con.commit()
    con.close()
    assert vdb.accepted_choices(db) == {"a1": "K"}
