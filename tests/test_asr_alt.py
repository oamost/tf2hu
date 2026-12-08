"""Tests for run.asr_alt: the pure cross-engine helpers only.

No model and no files here: ``agreement`` and ``disagreement_flag`` are pure
functions over text, so these tests stay hermetic on any machine (the BuzzASR
transcriber itself needs torch/transformers, which live only in the RVC venv).
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

import run.asr_alt as asr_alt  # noqa: E402


# ---------------------------------------------------------------------------
# agreement
# ---------------------------------------------------------------------------

def test_identical_hypotheses_agree_completely():
    assert asr_alt.agreement("Riadó!", "riadó") == 1.0


def test_one_wrong_word_in_four():
    # one substitution over four reference words: 3/4 agreement
    assert asr_alt.agreement("a kutya nagyon boldog", "a macska nagyon boldog") == 0.75


def test_agreement_is_symmetric():
    a, b = "gyere ide gyorsan", "gyere ide"
    assert asr_alt.agreement(a, b) == asr_alt.agreement(b, a)


def test_both_empty_is_full_agreement():
    assert asr_alt.agreement("", None) == 1.0


def test_one_empty_side_disagrees_completely():
    assert asr_alt.agreement("", "valami") == 0.0
    assert asr_alt.agreement("valami", "") == 0.0


def test_accents_are_significant():
    # Hungarian vowels are part of the word: this is a real ASR difference
    assert asr_alt.agreement("árvíz", "arviz") == 0.0


def test_punctuation_is_ignored():
    assert asr_alt.agreement("Riadó, emberek!", "riadó emberek") == 1.0


def test_long_hypothesis_stays_inside_the_range():
    # five extra words over a one-word reference: normalised by the longer side
    score = asr_alt.agreement("igen", "igen nem talán soha semmi más")
    assert 0.0 <= score < 0.2


# ---------------------------------------------------------------------------
# disagreement_flag
# ---------------------------------------------------------------------------

def test_same_verdicts_do_not_flag():
    assert asr_alt.disagreement_flag("ok", "ok") is False
    assert asr_alt.disagreement_flag("bad", "bad") is False


def test_different_verdicts_flag():
    assert asr_alt.disagreement_flag("ok", "bad") is True
    assert asr_alt.disagreement_flag("bad", "ok") is True


def test_verdict_case_and_space_are_normalised():
    assert asr_alt.disagreement_flag(" OK ", "ok") is False


def test_missing_verdict_is_its_own_value():
    assert asr_alt.disagreement_flag(None, "ok") is True
    assert asr_alt.disagreement_flag(None, None) is False


# ---------------------------------------------------------------------------
# word_error (the plain WER written into the table)
# ---------------------------------------------------------------------------

def test_word_error_counts_words_not_limits():
    assert asr_alt.word_error("a kutya ugat", "a kutya ugat") == 0.0
    assert asr_alt.word_error("a kutya ugat", "a kutya") == pytest.approx(1 / 3)
    assert asr_alt.word_error("", "bármi") == 1.0
