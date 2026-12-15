"""run.repair_dupcheck: a sentence spoken twice in one take is detected, a normal take is not (hermetic)."""

from __future__ import annotations

import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

from run.repair_dupcheck import repeated  # noqa: E402


def test_the_whole_line_spoken_twice_is_flagged():
    assert "2 times" in repeated("[happy] Jöjjön ide, doktor!", "jöjjön ide doktor jöjjön ide doktor")
    assert "2 times" in repeated("Doktor!", "doktor doktor")


def test_a_repeated_phrase_inside_a_longer_line_is_flagged():
    why = repeated("A mag hazaért a páncélterembe.", "a mag hazaért a páncélterembe hazaért a páncélterembe")
    assert why.startswith("repeated phrase")


def test_text_that_repeats_by_design_passes():
    assert repeated("Ha ha ha ha!", "ha ha ha ha") == ""
    assert repeated("Gyere ide, gyere ide!", "gyere ide gyere ide") == ""
    assert repeated("Nem, nem, nem tudom.", "nem nem nem tudom") == ""


def test_normal_takes_pass():
    assert repeated("Kitűnő munka, uraim.", "kitűnő munka uraim") == ""
    assert repeated("Jó!", "jó") == ""
    assert repeated("", "bármi") == ""


def test_an_overlong_take_with_extra_words_is_flagged_only_with_the_duration_signal():
    asked, heard = "Menjünk.", "menjünk menjünk tovább tovább haladjunk haladjunk"
    assert repeated(asked, heard, 6.0, 1.5).startswith("overlong") or repeated(asked, heard, 6.0, 1.5).startswith("repeated")
    assert repeated("Menjünk.", "menjünk tovább haladjunk", 1.0, 1.5) == ""
