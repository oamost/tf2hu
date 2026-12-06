"""Tests for run.tf2_phonemes.parse: inline fixtures only, no VPK access."""

from __future__ import annotations

import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

from run.tf2_phonemes import parse  # noqa: E402

FIXTURE = (
    "vo\\soldier_mvm_tank_dead01.mp3\n"
    "{\n"
    "VERSION 1.0\n"
    "PLAINTEXT\n"
    "{\n"
    "Tank is DOWN, men!\n"
    "}\n"
    "WORDS\n"
    "{\n"
    "WORD Tank 0.000 0.288\n"
    "{\n"
    "116 t 0.000 0.032 1\n"
    "}\n"
    "}\n"
    "EMPHASIS\n"
    "{\n"
    "}\n"
    "}\n"
    "\n"
    "vo\\taunts\\soldier\\soldier_trade_12.mp3\n"
    "{\n"
    "VERSION 1.0\n"
    "PLAINTEXT\n"
    "{\n"
    "all mine\n"
    "}\n"
    "WORDS\n"
    "{\n"
    "}\n"
    "}\n"
    "\n"
    "vo\\soldier_no_plaintext.mp3\n"
    "{\n"
    "VERSION 1.0\n"
    "WORDS\n"
    "{\n"
    "WORD nothing 0.000 0.100\n"
    "}\n"
    "}\n"
)


def test_parse_two_blocks() -> None:
    mapping = parse(FIXTURE)
    assert mapping == {
        "sound/vo/soldier_mvm_tank_dead01.mp3": "Tank is DOWN, men!",
        "sound/vo/taunts/soldier/soldier_trade_12.mp3": "all mine",
    }


def test_parse_crlf_and_stripped_text() -> None:
    text = FIXTURE.replace("\n", "\r\n").replace("all mine", "  all mine  ")
    mapping = parse(text)
    assert mapping["sound/vo/taunts/soldier/soldier_trade_12.mp3"] == "all mine"
    assert len(mapping) == 2


def test_parse_skips_block_without_plaintext() -> None:
    assert "sound/vo/soldier_no_plaintext.mp3" not in parse(FIXTURE)


def test_parse_malformed_never_raises() -> None:
    for broken in ("", "vo\\x.mp3\nPLAINTEXT\n", "vo\\x.mp3\n{\nPLAINTEXT\n{\n",
                   "PLAINTEXT\n{\ntext\n}\n", "vo\\x.mp3\nPLAINTEXT\nnot-a-brace\n"):
        assert isinstance(parse(broken), dict)


def test_parse_keeps_first_text_of_duplicate_key() -> None:
    text = ("vo\\x.mp3\nPLAINTEXT\n{\nfirst\n}\n"
            "vo\\x.mp3\nPLAINTEXT\n{\nsecond\n}\n")
    assert parse(text) == {"sound/vo/x.mp3": "first"}
