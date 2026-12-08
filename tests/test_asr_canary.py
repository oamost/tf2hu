"""Hermetic tests of the pure parts of run.asr_canary (no NeMo, no model, no files)."""

from __future__ import annotations

from types import SimpleNamespace

from run import asr_canary


def test_hypothesis_text_accepts_objects_and_strings():
    assert asr_canary.hypothesis_text(SimpleNamespace(text="  szia  doki ")) == "szia  doki"
    assert asr_canary.hypothesis_text("kész") == "kész"
    assert asr_canary.hypothesis_text(SimpleNamespace(text=None)) == ""


def test_extend_row_adds_all_canary_columns_and_keeps_the_rest():
    row = {"id": "X-1", "ref": "Szia doki", "whisper_hyp": "szia doki", "buzz_hyp": "szia doktor"}
    out = asr_canary.extend_row(row, "szia doki")
    for column in asr_canary.NEW_COLUMNS:
        assert column in out
    assert out["id"] == "X-1" and out["whisper_hyp"] == "szia doki"
    assert out["canary_wer"] == "0.000"
    assert out["agree_canary_whisper"] == "1.000"
    assert float(out["agree_canary_buzz"]) < 1.0


def test_extend_row_scores_a_wrong_hypothesis_worse():
    row = {"id": "X-2", "ref": "Szia doki", "whisper_hyp": "", "buzz_hyp": ""}
    good = asr_canary.extend_row(row, "szia doki")
    bad = asr_canary.extend_row(row, "teljesen más szöveg")
    assert float(bad["canary_wer"]) > float(good["canary_wer"])


def test_summarise_counts_three_way_agreement():
    rows = [
        {"whisper_verdict": "ok", "buzz_verdict": "ok", "canary_verdict": "ok",
         "whisper_wer": "0.0", "buzz_wer": "0.2", "canary_wer": "0.1"},
        {"whisper_verdict": "ok", "buzz_verdict": "bad", "canary_verdict": "ok",
         "whisper_wer": "0.4", "buzz_wer": "0.6", "canary_wer": "0.3"},
    ]
    text = asr_canary.summarise(rows)
    assert "clips: 2" in text
    assert "whisper~buzz 1/2" in text and "whisper~canary 2/2" in text and "all three 1/2" in text
    assert "canary 0.200" in text


def test_summarise_of_nothing_is_safe():
    assert asr_canary.summarise([]) == "no rows"
