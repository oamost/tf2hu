"""run.repair_whisper: acoustic whisper cues of the English originals (numpy only, synthetic signals, no GPU)."""

from __future__ import annotations

import sys
from pathlib import Path

import numpy as np

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

from run import repair_whisper as rw  # noqa: E402

SR = 16000


def voiced(seconds=1.0, f0=140.0):
    t = np.arange(int(SR * seconds)) / SR
    f = f0 * (1 + 0.03 * np.sin(2 * np.pi * 4 * t))                     # a little vibrato, like speech
    phase = 2 * np.pi * np.cumsum(f) / SR
    y = sum(np.sin(k * phase) / k for k in range(1, 12))
    return (0.9 * y / np.max(np.abs(y))).astype(np.float32)


def noise(seconds=1.0, seed=1):
    return (0.1 * np.random.default_rng(seed).standard_normal(int(SR * seconds))).astype(np.float32)


def test_voiced_speech_has_a_high_voiced_ratio_and_low_flatness():
    f = rw.features(voiced(), SR)
    assert f["voiced_ratio"] > 0.8
    assert f["flatness"] < 0.1


def test_whisper_like_noise_has_a_low_voiced_ratio_and_high_flatness():
    f = rw.features(noise(), SR)
    assert f["voiced_ratio"] < 0.2
    assert f["flatness"] > 0.3


def test_score_ranks_noise_above_voice():
    assert rw.score(rw.features(noise(), SR)) > 0.8
    assert rw.score(rw.features(voiced(), SR)) < 0.2


def test_silence_is_unmeasurable():
    f = rw.features(np.zeros(SR, dtype=np.float32), SR)
    assert f["n_active"] == 0 and rw.score(f) is None


def test_classify_uses_the_thresholds():
    assert rw.classify(0.9) == "whisper" and rw.classify(0.3) == "uncertain" and rw.classify(0.1) == "normal" and rw.classify(None) == "unmeasured"


def test_a_low_arousal_raises_the_score_and_a_high_one_lowers_it():
    f = {"voiced_ratio": 0.35, "flatness": 0.14, "centroid": 2000.0, "rms_db": -18.0, "n_active": 30}
    calm, loud = rw.score(f, 0.2), rw.score(f, 0.95)
    assert calm > loud and calm > 0.6
    assert 0.0 <= rw.score(f) <= 1.0
