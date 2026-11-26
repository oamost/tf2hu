"""Tests for pipeline.fallback_tts (III.9). No GPU: nothing is synthesised here.

The F5 stack lives in ``thirdparty/alt_tts_env``; these tests run in the plain
project venv and only exercise the text cleaning, the duration planning and the
argument guards, so ``import pipeline.fallback_tts`` must never pull in torch.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

import pipeline.fallback_tts as fallback  # noqa: E402


# ---------------------------------------------------------------------------
# clean_text
# ---------------------------------------------------------------------------

def test_clean_text_drops_tag_groups():
    assert fallback.clean_text("[sad] Kész! Utálok búcsúzni.") == "Kész! Utálok búcsúzni."
    assert fallback.clean_text("[worried][shouting] Riadó!") == "Riadó!"
    assert fallback.clean_text("Riadó! [language: hu]") == "Riadó!"


def test_clean_text_drops_speaker_markers_and_angle_tags():
    assert fallback.clean_text("<|speaker:1|> Szia!") == "Szia!"
    assert fallback.clean_text("Szia <|speaker:2|> barátom!") == "Szia barátom!"
    assert fallback.clean_text("<emph>Gyere</emph> ide!") == "Gyere ide!"


def test_clean_text_collapses_spaces_and_pulls_punctuation_back():
    assert fallback.clean_text("Szó    szó\t\tszó") == "Szó szó szó"
    assert fallback.clean_text("Szép volt [x] , bajtársak [y] !") == "Szép volt, bajtársak!"


def test_clean_text_keeps_hungarian_letters_and_punctuation():
    text = "Árvíztűrő tükörfúrógép: ő, ű, ö, ü, ó, é, í, á — „idézet”?"
    assert fallback.clean_text(text) == text
    assert fallback.clean_text("  Árvíz  ") == "Árvíz"


def test_clean_text_of_empty_and_tag_only_text():
    assert fallback.clean_text("") == ""
    assert fallback.clean_text(None) == ""
    assert fallback.clean_text("[sad] <|speaker:1|>  ") == ""


def test_clean_text_is_nfc():
    decomposed = "Sze\u0301p volt"
    assert fallback.clean_text(decomposed) == "Szép volt"


# ---------------------------------------------------------------------------
# Model text and duration planning
# ---------------------------------------------------------------------------

def test_model_text_lowercases_because_the_vocab_has_no_capitals():
    assert fallback.model_text("Szép VOlT, Bajtársak!") == "szép volt, bajtársak!"


def test_natural_seconds_follows_the_reference_ratio():
    assert fallback.natural_seconds(6.0, 30, 15) == pytest.approx(3.0)
    assert fallback.natural_seconds(6.0, 0, 15) == 0.0


def test_plan_fix_duration_adds_the_reference_offset():
    plan = fallback.plan_fix_duration(6.0, 30, 15, target_seconds=3.0)
    assert plan["natural_seconds"] == pytest.approx(3.0)
    assert plan["wanted_seconds"] == pytest.approx(3.0)
    assert plan["fix_duration"] == pytest.approx(9.0)   # total length, reference included


def test_plan_fix_duration_clamps_to_the_natural_band():
    short = fallback.plan_fix_duration(6.0, 30, 15, target_seconds=0.5)
    assert short["wanted_seconds"] == pytest.approx(0.8 * 3.0)
    long = fallback.plan_fix_duration(6.0, 30, 15, target_seconds=30.0)
    assert long["wanted_seconds"] == pytest.approx(1.25 * 3.0)
    assert long["target_seconds"] == 30.0


def test_plan_fix_duration_without_a_target_is_the_natural_length():
    plan = fallback.plan_fix_duration(6.0, 30, 15, target_seconds=None)
    assert plan["fix_duration"] is None
    assert plan["natural_seconds"] == pytest.approx(3.0)


# ---------------------------------------------------------------------------
# Guards and the torch-free import
# ---------------------------------------------------------------------------

def test_synthesize_rejects_other_engines_and_missing_reference(tmp_path):
    with pytest.raises(ValueError, match="unsupported engine"):
        fallback.synthesize("piper", "Szia", tmp_path / "x.wav", reference=tmp_path / "r.wav")
    with pytest.raises(ValueError, match="reference"):
        fallback.synthesize("f5", "Szia", tmp_path / "x.wav")


def test_importing_the_modules_does_not_import_torch():
    import run.fallback_run  # noqa: F401

    assert "torch" not in sys.modules
    assert "f5_tts" not in sys.modules
