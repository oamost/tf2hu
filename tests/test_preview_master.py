"""Tests for run.preview_master: spectrum / EQ / loudness / tempo helpers (hermetic: ffmpeg helpers monkeypatched)."""

import math

import numpy as np
import pytest

from run import preview_master as pm

RATE = pm.SAMPLE_RATE
NBANDS = len(pm.BANDS)


def sine(seconds, freq, amp=0.2):
    t = np.arange(int(round(seconds * RATE))) / RATE
    return (amp * np.sin(2 * np.pi * freq * t)).astype(np.float32)


def rms(x):
    return float(np.sqrt(np.mean(x.astype(np.float64) ** 2)))


@pytest.fixture
def no_ffmpeg(monkeypatch):
    """Pure-numpy stand-ins for the ffmpeg-backed helpers of loud_match."""
    def measure(samples, rate=RATE):
        if samples.size == 0 or not np.any(samples):
            return None, None
        peak = float(np.max(np.abs(samples)))
        return 20 * math.log10(rms(samples)) - 0.691, 20 * math.log10(peak)

    monkeypatch.setattr(pm, "measure", measure)
    monkeypatch.setattr(pm, "_compress", lambda x, chain: x)
    monkeypatch.setattr(pm, "_limit", lambda x: np.clip(x, -1.0, 1.0))


@pytest.fixture
def fake_stretch(monkeypatch):
    """Linear-interpolation resampler in place of rubberband (pitch changes, fine for logic tests)."""
    def fake(core, count):
        positions = np.linspace(0, core.size - 1, count)
        return np.interp(positions, np.arange(core.size), core).astype(np.float32), "fake"

    monkeypatch.setattr(pm, "stretch_audio", fake)


# ---------------------------------------------------------------------------
# Spectrum / EQ
# ---------------------------------------------------------------------------

def test_band_levels_too_short_is_none():
    assert pm.band_levels(sine(0.05, 220.0)) is None


@pytest.mark.parametrize("freq,band", [(100.0, 100.0), (220.0, 200.0), (1000.0, 1000.0), (4000.0, 4000.0)])
def test_band_levels_peaks_in_the_tones_band(freq, band):
    levels = pm.band_levels(sine(1.0, freq))
    assert levels.shape == (NBANDS,) and float(levels.min()) > 0
    assert np.argmax(levels) == list(pm.BANDS).index(band)


def test_normalize_db_centers_on_reference_bands():
    levels = np.linspace(-5.0, 7.0, NBANDS)
    out = pm.normalize_db(levels)
    ref = (pm.BANDS >= pm.REF_LO) & (pm.BANDS <= pm.REF_HI)
    assert ref.sum() > 0
    assert np.allclose(out[ref].mean(), 0.0, atol=1e-9)
    assert np.allclose(out, levels - levels[ref].mean())


def test_tone_db_tone_off_is_the_plain_curve():
    curve = np.linspace(-4.0, 4.0, NBANDS)
    got = pm.tone_db(np.asarray(pm.BANDS, float), curve, tone=False)
    assert np.allclose(got, curve, atol=1e-9)


def test_tone_db_clamps_to_range():
    high = pm.tone_db(np.array([100.0, 1000.0]), np.full(NBANDS, 20.0), tone=False)
    low = pm.tone_db(np.array([100.0, 1000.0]), np.full(NBANDS, -20.0), tone=False)
    assert np.allclose(high, pm.TONE_MAX_DB)
    assert np.allclose(low, pm.TONE_MIN_DB)


def test_tone_db_bass_shelf_and_presence_bell():
    got = pm.tone_db(np.array([200.0, 3200.0, 1000.0]), np.zeros(NBANDS), tone=True)
    assert got[0] == pytest.approx(1.5, abs=0.05)     # BASS_DB / (1 + (200 / BASS_HZ)**4)
    assert got[1] == pytest.approx(2.0, abs=0.05)     # presence bell at its centre
    assert got[2] < 0.5                               # 1 kHz: shelf and bell both negligible


def test_tone_db_highpass_rolls_off_12db_per_octave():
    got = pm.tone_db(np.array([60.0, 30.0, 15.0]), np.zeros(NBANDS), tone=True)
    assert got[0] - got[1] == pytest.approx(12.0, abs=0.1)
    assert got[1] - got[2] == pytest.approx(12.0, abs=0.1)


def test_apply_eq_flat_curve_without_tone_is_identity():
    x = sine(1.0, 1000.0)
    out = pm.apply_eq(x, np.zeros(NBANDS), tone=False)
    assert np.allclose(out, x)


def test_apply_eq_preserves_shape_and_dtype():
    x = sine(0.3, 500.0)
    out = pm.apply_eq(x, np.linspace(-3.0, 3.0, NBANDS), tone=True)
    assert out.shape == x.shape and out.dtype == np.float32


def test_apply_eq_six_db_band_raises_that_band():
    x = sine(1.0, 1000.0, amp=0.2)
    curve = np.zeros(NBANDS)
    curve[list(pm.BANDS).index(1000.0)] = 6.0
    out = pm.apply_eq(x, curve, tone=False)
    assert rms(out) / rms(x) == pytest.approx(10 ** (6.0 / 20), rel=0.05)


def test_apply_eq_empty_input_passes_through():
    assert pm.apply_eq(np.zeros(0, np.float32), np.zeros(NBANDS), tone=False).size == 0


# ---------------------------------------------------------------------------
# Loudness
# ---------------------------------------------------------------------------

def test_loud_match_returns_4_tuple_and_keeps_length(no_ffmpeg):
    x = sine(1.0, 300.0, amp=0.05)
    out, lufs, tp, steps = pm.loud_match(x, -14.0)
    assert isinstance(out, np.ndarray) and out.size == x.size and out.dtype == np.float32
    assert isinstance(lufs, float) and isinstance(tp, float)
    assert isinstance(steps, int) and steps >= 1
    assert lufs == pytest.approx(-14.0, abs=pm.LOUD_TOLERANCE)


def test_loud_match_louder_target_gives_larger_rms(no_ffmpeg):
    x = sine(1.0, 300.0, amp=0.05)
    out_loud, lufs_loud, _, _ = pm.loud_match(x, -10.0)
    out_soft, lufs_soft, _, _ = pm.loud_match(x, -20.0)
    assert lufs_loud > lufs_soft
    assert rms(out_loud) > rms(out_soft)
    assert rms(out_loud) / rms(out_soft) == pytest.approx(10 ** (10.0 / 20), rel=0.02)


def test_loud_match_silence_returns_input_untouched(no_ffmpeg):
    x = np.zeros(RATE, np.float32)
    out, lufs, tp, steps = pm.loud_match(x, -14.0)
    assert np.array_equal(out, x)
    assert (lufs, tp, steps) == (None, None, 0)


# ---------------------------------------------------------------------------
# Tempo
# ---------------------------------------------------------------------------

def test_tempo_speeds_up_to_fit_the_target_core(fake_stretch):
    core = sine(1.0, 440.0)
    out, speed = pm.tempo(core, int(0.8 * RATE))
    assert isinstance(out, np.ndarray) and isinstance(speed, float)
    assert speed == pytest.approx((core.size / (0.8 * RATE)) / pm.TARGET_FIT, rel=1e-6)
    assert out.size == int(round(core.size / speed))
    assert abs(out.size - int(0.8 * RATE * pm.TARGET_FIT)) <= 1
    assert out.size < core.size


def test_tempo_never_falls_below_the_minimum_speedup(fake_stretch):
    core = sine(1.0, 440.0)
    out, speed = pm.tempo(core, int(1.2 * RATE))     # target longer than the core
    assert speed == pm.MIN_SPEEDUP
    assert out.size == int(round(core.size / pm.MIN_SPEEDUP))


def test_tempo_never_speeds_up_past_the_maximum(fake_stretch):
    core = sine(1.0, 440.0)
    out, speed = pm.tempo(core, int(0.2 * RATE))     # target far shorter than the core
    assert speed == pm.MAX_SPEEDUP
    assert out.size == int(round(core.size / pm.MAX_SPEEDUP))
