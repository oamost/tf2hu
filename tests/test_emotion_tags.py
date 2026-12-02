"""Tests for run.emotion_tags (pure helpers)."""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from run import emotion_tags as et  # noqa: E402


def test_split_tags():
    assert et.split_tags("[angry][shouting] Gyerünk!") == (["angry", "shouting"], "Gyerünk!")
    assert et.split_tags("Gyerünk!") == ([], "Gyerünk!")


def test_validate():
    assert et.validate("[Angry] [shouting]") == ["angry", "shouting"]
    for bad in ("", "[foo]", "[angry][angry]", "[angry][shouting][excited][proud]"):
        with pytest.raises(ValueError):
            et.validate(bad)


def test_cue_text():
    assert et.cue_text({"en_mmax": "4.5", "gap": "5", "en_range": "20", "hu_range": "10"}) == "EN kiabál/csúcsos, HU laposabb, dallam EN 20 / HU 10"
    assert et.cue_text(None) == ""


def test_validate_tts_inline_tags_and_words():
    assert et.validate_tts("[calm] Rendben.  [angry][shouting] De most már elég!", "Rendben. De most már elég!") \
        == "[calm] Rendben. [angry][shouting] De most már elég!"
    with pytest.raises(ValueError):
        et.validate_tts("Rendben.", "Rendben.")                      # no leading tag
    with pytest.raises(ValueError):
        et.validate_tts("[calm] Rendben, doki.", "Rendben.")        # words differ from the line
    with pytest.raises(ValueError):
        et.validate_tts("[calm] Rendben. [furious] Elég!", "Rendben. Elég!")   # tag not in the vocabulary


def test_risk_text_uses_the_probability_table():
    diff = {"harminc": (60, 17, "harming"), "perc": (24, 24, "")}
    assert et.risk_text("Harminc perc!", diff, set(), {"harminc": 0.30, "perc": 0.94}) == "harminc 30% ->harming"


def test_tempo_text_flags_only_clips_that_run_long():
    assert et.tempo_text(None) == ""
    assert et.tempo_text(1.1) == ""
    assert et.tempo_text(1.2) == ""
    assert et.tempo_text(1.35) == "HU 1.35x hosszabb"
    assert et.tempo_text(1.8) == "HU 1.80x hosszabb (RÖVIDÍTENI)"


def test_load_tempo_reads_f_in_per_id(tmp_path):
    table = tmp_path / "t.tsv"
    table.write_text("id\tf_in\nA-1\t1.5\nA-2\t\nA-3\tnan\n", encoding="utf-8")
    assert et.load_tempo(table) == {"A-1": 1.5}
    assert et.load_tempo(tmp_path / "missing.tsv") == {}


def test_clean_hungarian_keeps_speaker_markers_and_drops_tags():
    assert et.clean_hungarian("<redmond> [angry] Nem! <blutarch> Ne hallgassanak!") == "<redmond> Nem! <blutarch> Ne hallgassanak!"
    assert et.clean_hungarian("  [calm]  Rendben.  ") == "Rendben."
    assert et.clean_hungarian("") == ""
