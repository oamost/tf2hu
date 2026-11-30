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
    for bad in ("", "[foo]", "[angry][angry]", "[a][b][c][d]"):
        with pytest.raises(ValueError):
            et.validate(bad)


def test_cue_text():
    assert et.cue_text({"en_mmax": "4.5", "gap": "5", "en_range": "20", "hu_range": "10"}) == "EN kiabál/csúcsos, HU laposabb, dallam EN 20 / HU 10"
    assert et.cue_text(None) == ""
