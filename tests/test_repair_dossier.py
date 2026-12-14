"""run.repair_dossier: per rejected line the facts the repair authoring needs (read-only, no GPU, hermetic)."""

from __future__ import annotations

import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

from run import repair_dossier as rd  # noqa: E402


def test_norm_drops_tags_punctuation_and_case():
    assert rd.norm("[angry][shouting] Nyomás már!") == "nyomás már"


def test_missed_words_counts_over_the_takes():
    hyps = ["nojomás már", "nyomás már", "nojomás mar"]
    assert rd.missed_words("Nyomás már!", hyps) == [("nyomás", 2), ("már", 1)]


def test_missed_words_empty_when_everything_was_heard():
    assert rd.missed_words("Segíts!", ["segíts", "segíts"]) == []


def test_dup_groups_report_the_other_lines_of_the_same_speaker_with_status():
    rows = {"E-1": {"speaker": "engineer", "hungarian": "Nyomás már!"},
            "E-2": {"speaker": "engineer", "hungarian": "nyomás már"},
            "E-3": {"speaker": "engineer", "hungarian": "Nyomás már."},
            "S-1": {"speaker": "scout", "hungarian": "Nyomás már!"},
            "E-4": {"speaker": "engineer", "hungarian": "Más szöveg"}}
    status = {"E-1": "rejected", "E-2": "final", "E-3": "rejected"}
    got = rd.dup_groups(rows, status)
    assert got["E-1"] == [("E-2", "final"), ("E-3", "rejected")]
    assert got["E-3"] == [("E-1", "rejected"), ("E-2", "final")]
    assert "S-1" not in got and "E-4" not in got


def test_build_row_has_the_facts():
    rows = {"E-1": {"speaker": "engineer", "path": "sound/vo/engineer_go01.mp3", "hungarian": "Nyomás már!", "tags": "[angry]",
                    "original_duration_sec": "1.2", "timing_risk": "LOW"}}
    cands = {"E-1": {"takes": [{"label": "A", "hyp": "nojomás már", "passes": False, "text": "[angry] Nyomás már!"},
                               {"label": "B", "hyp": "nyomás már", "passes": True, "text": "[angry] Nyomás már!"},
                               {"label": "K", "hyp": "x", "passes": False, "text": "[angry] Nyomás már!"}]}}
    english = {"sound/vo/engineer_go01.mp3": "Move it!"}
    cues = {"E-1": {"en_lufs": "-12.0", "en_rate": "0.7", "en_mmax": "2.0"}}
    out = rd.build(["E-1"], rows, cands, english, cues, {"E-1": "rejected"}, {"E-1": "E"})
    r = out[0]
    assert (r["id"], r["en"], r["hu"], r["rejected_take"]) == ("E-1", "Move it!", "Nyomás már!", "E")
    assert r["missed"] == "nyomás:1" and r["gate_pass"] == "1/2"          # only A-J count, K-O are the old originals
    assert r["dups"] == "" and r["en_lufs"] == "-12.0"


def test_write_makes_one_tsv_per_speaker(tmp_path):
    recs = [{"id": "E-1", "speaker": "engineer", "en": "a", "hu": "b"}, {"id": "S-1", "speaker": "scout", "en": "c", "hu": "d"}]
    paths = rd.write(recs, tmp_path)
    assert sorted(p.name for p in paths) == ["engineer.tsv", "scout.tsv"]
    assert "E-1" in (tmp_path / "engineer.tsv").read_text(encoding="utf-8")


def test_build_carries_the_owners_ear_and_the_whisper_hint():
    rows = {"E-1": {"speaker": "engineer", "path": "p.mp3", "hungarian": "Szó.", "tags": "", "original_duration_sec": "1.0", "timing_risk": "LOW"}}
    out = rd.build(["E-1"], rows, {}, {}, {}, {"E-1": "rejected"}, {}, whisper={"E-1": "0.46/whisper"}, styles={"E-1": "whisper"})
    assert out[0]["style"] == "whisper" and out[0]["whisper"] == "0.46/whisper"


def test_textless_clips_get_the_whisper_transcript():
    rows = {"E-1": {"speaker": "engineer", "path": "p.mp3", "hungarian": "Szó.", "tags": "", "original_duration_sec": "1.0", "timing_risk": "LOW"},
            "E-2": {"speaker": "engineer", "path": "q.mp3", "hungarian": "Más.", "tags": "", "original_duration_sec": "1.0", "timing_risk": "LOW"}}
    out = rd.build(["E-1", "E-2"], rows, {}, {"p.mp3": "[Textless]", "q.mp3": "Real text."}, {}, {}, {}, asr={"p.mp3": "come on now", "q.mp3": "come on now"})
    assert out[0]["en_asr"] == "come on now" and out[1]["en_asr"] == ""
