"""Per-position sampling profiles: the ten takes of a line must differ (owner 2026-12-08: the five base takes barely differed)."""
from __future__ import annotations

from pathlib import Path

import pytest

import run.v3_tts as v3tts
from pipeline.synthesis_request import Sampling
from run.tts_batch import seed_for

TAKES = [(lab, "text_a") for lab in "ABCDE"] + [(lab, "text_b") for lab in "FGHIJ"]


def row():
    return {"id": "X-0001", "path": "sound/vo/clip1.mp3", "speaker": "heavy", "hungarian": "Alap szöveg.",
            "tts_text": "Alap szöveg.", "text_a": "[angry] Első változat.", "text_b": "[angry] Második változat.",
            "category": "speech", "rule": "tts", "english": "This is the English original line."}


@pytest.fixture()
def plans(tmp_path):
    clip = tmp_path / "sound" / "vo" / "clip1.mp3"
    clip.parent.mkdir(parents=True)
    clip.write_bytes(b"x")                                     # the reference clip exists, so reference_decision says "used"
    return {p["label"]: p for p in v3tts.plan_takes([row()], "heavy", TAKES, tmp_path / "raw", english={}, input_root=tmp_path)}


def test_second_half_mirrors_the_first_and_unknown_labels_get_the_baseline():
    for a, f in zip("ABCDE", "FGHIJ"):
        assert v3tts.profile_for(a) == v3tts.profile_for(f)
    assert v3tts.profile_for("Z") == v3tts.profile_for("A")
    assert v3tts.profile_for("A")["temperature"] == 1.0 and v3tts.profile_for("A")["top_k"] == 30      # the old default


def test_every_profile_is_a_valid_sampling_and_they_all_differ():
    seen = set()
    for pos in range(5):
        p = v3tts.TAKE_PROFILES[pos]
        assert p["temperature"] >= 0 and 0 <= p["top_p"] <= 1 and p["top_k"] >= 1
        seen.add((p["temperature"], p["top_p"], p["top_k"], p["reference"]))
    assert len(seen) == 5


def test_sampling_follows_the_profile_but_the_seed_is_untouched(plans):
    b = plans["B"]["request"].sampling
    assert (b.temperature, b.top_p, b.top_k) == (1.15, 0.95, 50)
    for lab, p in plans.items():
        assert p["request"].sampling.seed == seed_for(p["row"]["id"], 0)
    assert plans["G"]["request"].sampling.top_k == 50                      # F-J mirror A-E


def test_late_takes_run_without_the_english_reference(plans):
    assert plans["A"]["request"].references and plans["A"]["used"] is True
    assert plans["B"]["request"].references and plans["C"]["request"].references
    for lab in "DEIJ":
        assert plans[lab]["request"].references == () and plans[lab]["used"] is False
        assert plans[lab]["reason"] == "profile_no_reference"
