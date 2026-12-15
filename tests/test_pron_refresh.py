"""run.pron_refresh: the dictionary is refreshed from measured rates, names and artifacts are kept, old takes of repaired clips count (hermetic)."""

from __future__ import annotations

import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

from run import pron_refresh as pr  # noqa: E402


def row(word, verdict="OK", evidence="MODEL", p="0.96", takes="19"):
    return {"word": word, "lines": "5", "verdict": verdict, "evidence": evidence, "p_measured": p, "takes": takes, "heard_as": "", "approved_swaps": "", "model_guess": ""}


def test_measured_rates_set_verdict_and_evidence():
    rows = [row("nyomás"), row("jó", "RISK", "MEASURED", "0.60"), row("ritka")]
    st = {"nyomás": (1890, 827), "jó": (400, 380), "ritka": (5, 0)}
    new, changes = pr.refresh(rows, st)
    by = {r["word"]: r for r in new}
    assert by["nyomás"]["verdict"] == "SWAP" and by["nyomás"]["evidence"] == "MEASURED_V3" and by["nyomás"]["p_measured"] == "0.44" and by["nyomás"]["takes"] == "1890"
    assert by["jó"]["verdict"] == "OK"
    assert by["ritka"] == rows[2]                                              # too few takes: untouched
    assert {c["word"] for c in changes} == {"nyomás", "jó"}


def test_names_and_spelling_artifacts_are_kept():
    rows = [row("blutarch", "SWAP", "NAME", "0.10"), row("tolja", "OK", "SPELLING_ARTIFACT", "0.30")]
    new, changes = pr.refresh(rows, {"blutarch": (500, 40), "tolja": (500, 100)})
    assert new == rows and changes == []


def test_old_takes_of_repaired_clips_are_counted_and_set_aside_takes_are_not(tmp_path):
    wav = tmp_path / "a.wav"; wav.write_bytes(b"x")
    gone = str(tmp_path / "missing.wav")
    cands = {"E-1": {"takes": [{"label": "A", "wav": str(wav), "text": "nyomás van", "hyp": "nyomás van"},
                                {"label": "B", "wav": gone, "text": "nyomás van", "hyp": "nyomás van nyomás van"}]}}
    rollback = {"E-1": {"entry": {"takes": [{"label": "C", "wav": str(wav), "text": "nyomás", "hyp": "nyomos"}]}}, "E-2": {"entry": None}}
    st = pr.measure(cands, rollback)
    assert st["nyomás"] == (2, 1) and st["van"] == (1, 1)                     # new A + old C counted, set-aside B not


def test_a_compound_split_by_the_recognizer_still_counts_as_heard(tmp_path):
    wav = tmp_path / "a.wav"; wav.write_bytes(b"x")
    cands = {"E-1": {"takes": [{"label": "A", "wav": str(wav), "text": "autóbaleset", "hyp": "autó baleset"}]}}
    assert pr.stats(cands)["autóbaleset"] == (1, 1)
