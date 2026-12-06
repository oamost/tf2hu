"""Tests for run.tf2_line_audit: pure-function checks, no file or network access."""

from __future__ import annotations

import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

from run import tf2_line_audit as audit  # noqa: E402

GLOSSARY = (("Sentry", "Őrszem"), ("Dispenser", "Adagoló"), ("", "kihagyott"))


# --- numbers -----------------------------------------------------------------


def test_numbers_equal_words_pass() -> None:
    assert audit.numbers_mismatch("Three men.", "Három ember.") is None


def test_numbers_equal_digits_pass() -> None:
    assert audit.numbers_mismatch("Wave 3.", "3. hullám.") is None


def test_numbers_digit_vs_word_pass() -> None:
    assert audit.numbers_mismatch("Kill 2.", "Ölj meg kettőt.") is None


def test_numbers_conflict_flags() -> None:
    detail = audit.numbers_mismatch("Kill two.", "Három maradt.")
    assert detail is not None and "2" in detail


def test_numbers_missing_on_hu_flags() -> None:
    assert audit.numbers_mismatch("One shot.", "Lőj!") is not None


def test_numbers_ignore_tags_and_markers() -> None:
    assert audit.numbers_mismatch("[loud] Three!", "<soldier> Három!") is None


def test_numbers_half_prefix_is_ignored() -> None:
    assert audit.numbers_mismatch("Two.", "Fél kettő.") is None


def test_numbers_article_egy_is_not_a_number() -> None:
    assert audit.numbers_mismatch("Sentry up ahead!", "Ott egy ágyú!") is None


def test_numbers_article_does_not_hide_real_mismatch() -> None:
    assert audit.numbers_mismatch("Two men.", "Egy ágyú és három ember.") is not None


# --- negation ----------------------------------------------------------------


def test_negation_no_interjection_passes() -> None:
    assert audit.negation_mismatch("No!", "Nem!") is None


def test_negation_both_sides_pass() -> None:
    assert audit.negation_mismatch("I don't care.", "Nem érdekel.") is None


def test_negation_only_english_flags() -> None:
    assert audit.negation_mismatch("Nobody moves!", "Mozogj!") is not None


def test_negation_only_hungarian_flags() -> None:
    assert audit.negation_mismatch("Get ready.", "Soha ne add fel!") is not None


def test_negation_none_side_passes() -> None:
    assert audit.negation_mismatch("Move out!", "Mozgás!") is None


def test_negation_short_se_counts() -> None:
    assert audit.negation_mismatch("Not one survives.", "Egyikőtök se éli túl!") is None


# --- question ----------------------------------------------------------------


def test_question_both_pass() -> None:
    assert audit.question_mismatch("Ready?", "Kész?") is None


def test_question_neither_pass() -> None:
    assert audit.question_mismatch("Move out!", "Mozgás!") is None


def test_question_missing_on_hu_flags() -> None:
    assert audit.question_mismatch("Ready?", "Kész vagy.") is not None


def test_question_extra_on_hu_flags() -> None:
    assert audit.question_mismatch("Move out!", "Mozgunk?") is not None


# --- glossary terms ----------------------------------------------------------


def test_term_present_passes() -> None:
    assert (
        audit.term_mismatch("Build a Sentry.", "Építs egy őrszemet!", GLOSSARY)
        is None
    )


def test_term_missing_flags_with_pair() -> None:
    detail = audit.term_mismatch("Build a Sentry.", "Építs egy tornyot!", GLOSSARY)
    assert detail == "Sentry -> Őrszem"


def test_term_absent_from_english_passes() -> None:
    assert audit.term_mismatch("Build a barricade.", "Építs barikádot!", GLOSSARY) is None


def test_term_requires_whole_word() -> None:
    assert audit.term_mismatch("Sentrygun here.", "Itt a torony.", GLOSSARY) is None


# --- length and wiring -------------------------------------------------------


def test_length_delta_reports_ratio() -> None:
    ratio = audit.length_delta("Three men.", "Három ember.")
    assert isinstance(ratio, float) and ratio > 0


def test_audit_collects_flags_and_syl_ratio() -> None:
    result = audit.audit("[loud] Kill two!", "Három maradt?", GLOSSARY)
    assert result["flags"] == ["number", "question"]
    assert result["details"]["negation"] is None
    assert isinstance(result["syl_ratio"], float)


def test_audit_rows_sorted_by_flag_count_then_id() -> None:
    rows = [
        {"id": "B", "speaker": "spy", "path": "p", "en": "Ready?", "hu": "Kész vagy."},
        {"id": "A", "speaker": "spy", "path": "p", "en": "Move out!", "hu": "Mozgás!"},
        {"id": "C", "speaker": "spy", "path": "p", "en": "Two?", "hu": "Három."},
    ]
    audited = audit.audit_rows(rows, GLOSSARY)
    assert [row["id"] for row in audited] == ["C", "B", "A"]
