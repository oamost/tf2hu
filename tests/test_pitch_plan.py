"""Tests for run.pitch_plan: the semitone math and the pitch proposal (pure, no RMVPE model)."""

import math

import pytest

from run import pitch_plan as pp


@pytest.mark.parametrize("a,b,expected", [
    (200.0, 100.0, 12.0),                       # a octave higher
    (440.0, 220.0, 12.0),
    (100.0, 100.0, 0.0),                        # equal
    (220.0, 440.0, -12.0),                      # sign flips when a < b
    (100.0, 150.0, 12 * math.log2(100.0 / 150.0)),
])
def test_semitones_is_12_log2_ratio(a, b, expected):
    assert pp.semitones(a, b) == pytest.approx(expected, abs=1e-9)


@pytest.mark.parametrize("a,b", [
    (None, 100.0), (100.0, None), (None, None),
    (0.0, 100.0), (100.0, 0.0),                 # zero f0 is unusable too
])
def test_semitones_none_when_either_missing(a, b):
    assert pp.semitones(a, b) is None


def test_propose_returns_current_when_no_f0():
    assert pp.propose(None, 100.0, 7) == 7
    assert pp.propose(100.0, None, 7) == 7
    assert pp.propose(0.0, 100.0, -3) == -3


def test_propose_rounds_the_offset():
    assert pp.propose(100.0 * 2 ** (1.4 / 12), 100.0, 0) == 1
    assert pp.propose(100.0 * 2 ** (2.4 / 12), 100.0, 0) == 2
    assert pp.propose(100.0 * 2 ** (2.6 / 12), 100.0, 0) == 3
    assert pp.propose(100.0 * 2 ** (-1.4 / 12), 100.0, 0) == -1


def test_propose_clamps_to_limit():
    assert pp.propose(200.0, 100.0, 0) == 12        # exactly one octave
    assert pp.propose(300.0, 100.0, 0) == 12        # 18.9 st clamps to +12
    assert pp.propose(100.0, 300.0, 0) == -12       # -18.9 st clamps to -12
