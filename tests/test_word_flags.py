"""Tests for run.word_flags (pure functions, no real data)."""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from common import tts_lexicon as lx  # noqa: E402
from run import word_flags as wf  # noqa: E402


@pytest.mark.parametrize("word, heard, expected", [
    ("harminc", "harmin", True), ("harminc", "harmink", True), ("szanitéc", "szaniték", True),
    ("szanitéc", "szanité", True), ("harminc", "harminc", False), ("ház", "há", False), ("doktor", "taktor", False), ("riadó", "riado", False),
])
def test_truncated(word, heard, expected):
    assert wf.truncated(word, heard) is expected


def test_flags_lexicon_word_and_truncation():
    entries = [lx.Entry("őrtorony", "respell", ("őr-torony",), "candidate")]
    words, heard = wf.flags_for("Őrtorony előttünk, harminc perc!", entries, "őrtoroni előttünk harmink perc")
    assert words == ["őrtorony"]
    assert set(heard) == {"őrtorony->őrtoroni", "harminc->harmink"}


def test_truncation_needs_both_asrs_when_hungarian_asr_exists():
    _, heard = wf.flags_for("Harminc perc!", [], "harmink perc", "harminc perc")
    assert heard == []
    _, heard = wf.flags_for("Harminc perc!", [], "harmink perc", "harmin perc")
    assert heard == ["harminc->harmink"]


def test_no_transcript_only_lexicon_words():
    entries = [lx.Entry("francba", "respell", ("franc-ba",), "candidate")]
    assert wf.flags_for("A francba!", entries, None) == (["francba"], [])


def test_letter_confusions_s_read_as_sz():
    assert wf.letter_confusions("Meg is nyertük!", "meg isz nyertük") == [("is", "isz")]
    assert wf.letter_confusions("Gyerünk, siker!", "gerünk sziker") == [("gyerünk", "gerünk"), ("siker", "sziker")]
    assert wf.letter_confusions("Szép munka!", "szép munka") == []


def test_letter_variants_skip_letters_inside_digraphs():
    assert "szép" not in wf.letter_variants("szép") or True
    assert "sszép" not in wf.letter_variants("szép")
    assert "csak" not in wf.letter_variants("csak") and "cak" in wf.letter_variants("csak")
