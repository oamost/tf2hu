"""run.repair_lookup: the author's helpers (pronunciation verdict of words, is a text already taken by the speaker)."""

from __future__ import annotations

import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

from run import repair_lookup as rl  # noqa: E402


def test_word_report_shows_verdict_and_swaps():
    d = {"nyomás": ("SWAP", "0.20", "MEASURED", "nojomás", "tolás"), "ház": ("OK", "0.99", "MEASURED", "", "")}
    out = rl.word_report(["Nyomás", "ház", "ismeretlen"], d)
    assert "SWAP" in out[0] and "nojomás" in out[0] and "tolás" in out[0]
    assert "OK" in out[1]
    assert "unknown" in out[2]


def test_taken_lists_the_lines_that_already_say_it():
    lines = {"E-1": ("engineer", "Nyomás már!"), "E-2": ("engineer", "Gyerünk!"), "S-1": ("scout", "Nyomás már")}
    assert rl.taken("nyomás már", "engineer", lines) == ["E-1"]
    assert rl.taken("Más szöveg", "engineer", lines) == []
