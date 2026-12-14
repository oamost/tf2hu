"""run.repair_wordstats: how reliably the machine heard each word across all rendered takes (read-only)."""

from __future__ import annotations

import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

from run import repair_wordstats as ws  # noqa: E402


def test_stats_count_heard_and_total_per_word():
    cands = {"A-1": {"takes": [{"label": "A", "text": "[x] Nyomás már!", "hyp": "nojomás már"},
                               {"label": "B", "text": "Nyomás már!", "hyp": "nyomás már"}]},
             "A-2": {"takes": [{"label": "A", "text": "Jó nyomás.", "hyp": "jó nyomás"}]}}
    st = ws.stats(cands)
    assert st["nyomás"] == (3, 2)
    assert st["már"] == (2, 2)
    assert st["jó"] == (1, 1)


def test_takes_without_a_transcript_are_ignored():
    st = ws.stats({"A-1": {"takes": [{"label": "A", "text": "Szó.", "hyp": None}]}})
    assert st == {}


def test_unreliable_words_need_enough_evidence():
    st = {"nyomás": (30, 3), "ritka": (4, 0), "jó": (50, 49)}
    assert ws.unreliable(st, min_takes=20, max_rate=0.35) == ["nyomás"]
