"""Tests for pipeline.mastering (no GPU; ffmpeg needed for loudness/decode)."""

import os
import shutil
import wave

import numpy as np
import pytest

from pipeline import mastering

RATE = mastering.SAMPLE_RATE
HAVE_FFMPEG = shutil.which("ffmpeg") is not None
needs_ffmpeg = pytest.mark.skipif(not HAVE_FFMPEG, reason="ffmpeg missing")


def sine(seconds, amp=0.1, freq=220.0):
    t = np.arange(int(round(seconds * RATE))) / RATE
    return (amp * np.sin(2 * np.pi * freq * t)).astype(np.float32)


def clip_with_edges(lead, core, trail, amp=0.1):
    return np.concatenate([np.zeros(int(lead * RATE), np.float32), sine(core, amp),
                           np.zeros(int(trail * RATE), np.float32)])


def fake_stretch(core, count):
    """Resample by linear interpolation (changes pitch, fine for logic tests)."""
    positions = np.linspace(0, core.size - 1, count)
    return np.interp(positions, np.arange(core.size), core).astype(np.float32), "fake"


def write_wav(path, samples, rate=RATE):
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(rate)
        out.writeframes((np.clip(samples, -1, 1) * 32767).astype("<i2").tobytes())


def read_wav(path):
    with wave.open(str(path), "rb") as src:
        assert (src.getnchannels(), src.getsampwidth(), src.getframerate()) == (1, 2, RATE)
        return np.frombuffer(src.readframes(src.getnframes()), dtype="<i2").astype(np.float32) / 32768


@pytest.mark.parametrize("ratio,expected", [
    (0.84, "retake"), (0.85, "strong"), (0.9199, "strong"), (0.92, "fit"), (1.0, "fit"),
    (1.08, "fit"), (1.0801, "strong"), (1.15, "strong"), (1.16, "retake"), (3.0, "retake")])
def test_ratio_classes(ratio, expected):
    assert mastering.classify_ratio(ratio) == expected


def test_edges_follow_the_20ms_rule():
    lead, trail = mastering.edges(clip_with_edges(0.1, 0.5, 0.2))   # a sine starts below -50 dB for a few samples
    assert abs(lead - int(0.1 * RATE)) <= 5 and abs(trail - int(0.2 * RATE)) <= 5
    assert mastering.edges(clip_with_edges(0.01, 0.5, 0.01)) == (0, 0)  # shorter than 20 ms: not silence
    quiet = np.full(RATE, 0.001, np.float32)                            # below -50 dB
    assert mastering.edges(quiet) == (RATE, 0)


@needs_ffmpeg
def test_gain_only_loudness_on_sine():
    original = clip_with_edges(0.2, 1.5, 0.2, amp=0.2)
    clip = clip_with_edges(0.2, 1.5, 0.2, amp=0.05)
    result = mastering.master_clip(clip, original, stretch=fake_stretch)
    assert abs(result.lufs_out - result.lufs_orig) <= 0.5
    assert result.gain_db == pytest.approx(result.lufs_orig - result.lufs_in, abs=0.01)
    assert result.gain_db == pytest.approx(20 * np.log10(4), abs=0.3)
    # gain only: same shape (the cores correlate), level scaled by exactly the applied gain
    core = result.audio[int(0.3 * RATE):int(1.5 * RATE)]
    ref = clip[int(0.3 * RATE):int(1.5 * RATE)]
    assert np.corrcoef(core, ref)[0, 1] > 0.999
    assert np.sqrt(np.mean(core ** 2)) / np.sqrt(np.mean(ref ** 2)) == pytest.approx(10 ** (result.gain_db / 20), rel=0.01)
    assert float(np.max(np.abs(result.audio))) <= 10 ** (-1 / 20) + 1e-4


@needs_ffmpeg
def test_true_peak_ceiling_when_gain_would_clip():
    original = clip_with_edges(0.1, 1.0, 0.1, amp=0.9)
    clip = clip_with_edges(0.1, 1.0, 0.1, amp=0.01)
    result = mastering.master_clip(clip, original, stretch=fake_stretch)
    _, true_peak = mastering.measure(result.audio)
    assert true_peak <= mastering.TRUE_PEAK_CEILING_DBTP + 0.05


@needs_ffmpeg
@pytest.mark.parametrize("core_dur,expected_class", [(1.0, "fit"), (0.95, "fit"), (1.05, "fit"), (1.15, "strong"), (0.88, "strong")])
def test_duration_fit_within_10ms(core_dur, expected_class):
    original = clip_with_edges(0.1, 1.0, 0.1)           # 1.2 s
    clip = clip_with_edges(0.1, core_dur, 0.1)
    result = mastering.master_clip(clip, original, stretch=fake_stretch)
    assert result.stretch_class == expected_class
    assert abs(result.audio.size - original.size) / RATE <= 0.010
    assert not result.needs_retake


@needs_ffmpeg
def test_retake_is_not_stretched_but_loudness_matched():
    original = clip_with_edges(0.1, 1.0, 0.1, amp=0.2)
    clip = clip_with_edges(0.1, 1.6, 0.1, amp=0.1)       # ratio 1.5
    called = []
    result = mastering.master_clip(clip, original, stretch=lambda *a: called.append(a))
    assert result.needs_retake and result.stretch_class == "retake" and not called
    assert result.audio.size == pytest.approx(clip.size, abs=int(0.001 * RATE))
    assert abs(result.lufs_out - result.lufs_orig) <= 1.0


@needs_ffmpeg
def test_silence_trim_and_pad_to_original_edges():
    original = clip_with_edges(0.30, 1.0, 0.05)          # long lead, short trail
    clip = clip_with_edges(0.05, 1.0, 0.30)              # opposite
    result = mastering.master_clip(clip, original, stretch=fake_stretch)
    assert abs(result.lead_ms_out - result.lead_ms_orig) <= 20
    assert abs(result.trail_ms_out - result.trail_ms_orig) <= 20
    assert abs(result.lead_ms_orig - 300) <= 1


@needs_ffmpeg
def test_core_stretch_beyond_20_percent_is_retake():
    original = clip_with_edges(0.5, 0.5, 0.5)            # core 0.5 s of 1.5 s
    clip = clip_with_edges(0.0, 1.5, 0.0)                # same total, core 3x
    result = mastering.master_clip(clip, original, stretch=fake_stretch)
    assert result.needs_retake


@needs_ffmpeg
def test_silent_clip_gets_no_gain():
    result = mastering.master_clip(np.zeros(RATE, np.float32), clip_with_edges(0.1, 0.8, 0.1),
                                   stretch=fake_stretch)
    assert result.gain_db == 0 and not np.any(result.audio)


@pytest.mark.skipif(not (HAVE_FFMPEG and shutil.which("rubberband")), reason="rubberband missing")
def test_real_rubberband_keeps_pitch_and_hits_duration():
    original = clip_with_edges(0.1, 1.0, 0.1)
    clip = clip_with_edges(0.1, 1.1, 0.1)
    result = mastering.master_clip(clip, original)
    assert result.tool == "rubberband"
    assert abs(result.audio.size - original.size) / RATE <= 0.010
    core = result.audio[int(0.15 * RATE):int(1.05 * RATE)]
    spectrum = np.abs(np.fft.rfft(core * np.hanning(core.size)))
    assert abs(np.argmax(spectrum) * RATE / core.size - 220.0) < 5.0


# ---------------------------------------------------------------------------
# Batch: selection, table, resume
# ---------------------------------------------------------------------------

def build_tree(tmp_path):
    inp, src = tmp_path / "input", tmp_path / "src"
    for name in "abc":
        write_wav(inp / f"sound/vo/heavy_{name}.wav", clip_with_edges(0.1, 1.0, 0.1, amp=0.2))
    write_wav(src / "heavy/heavy_a.wav", clip_with_edges(0.1, 1.05, 0.1, amp=0.05))
    write_wav(src / "heavy/heavy_b.wav", clip_with_edges(0.1, 2.0, 0.1, amp=0.05))   # retake
    write_wav(src / "heavy/heavy_c.wav", clip_with_edges(0.1, 1.0, 0.1))
    lines = tmp_path / "lines.tsv"
    rows = ["speaker\tpath\tid\tcategory\trule",
            "heavy\tsound/vo/heavy_a.wav\tHEAVY-1\tspeech\ttts",
            "heavy\tsound/vo/heavy_b.wav\tHEAVY-2\tspeech\ttts",
            "heavy\tsound/vo/heavy_c.wav\tHEAVY-3\tnonspeech\tcopy",
            "heavy\tsound/vo/heavy_gone.wav\tHEAVY-4\tspeech\ttts",
            "scout\tsound/vo/heavy_c.wav\tSCOUT-1\tspeech\ttts"]
    lines.write_text("\n".join(rows) + "\n", encoding="utf-8")
    return dict(speaker="heavy", src_root=src, lines=lines, input_root=inp,
                out_root=tmp_path / "out", state_root=tmp_path / "state", stretch=fake_stretch, jobs=2)


@needs_ffmpeg
def test_run_table_retake_list_and_resume(tmp_path, capsys):
    kwargs = build_tree(tmp_path)
    assert mastering.run(**kwargs) == 0
    table = mastering.read_table(mastering.table_path("heavy", kwargs["state_root"]))
    assert sorted(table) == ["HEAVY-1", "HEAVY-2"]                 # copy, missing and other speaker skipped
    assert table["HEAVY-1"]["stretch_class"] == "fit" and table["HEAVY-1"]["needs_retake"] == "0"
    assert table["HEAVY-2"]["stretch_class"] == "retake" and table["HEAVY-2"]["needs_retake"] == "1"
    retake = (kwargs["state_root"] / "mastering" / "heavy.retake.txt").read_text().split()
    assert retake == ["HEAVY-2"]
    out = read_wav(kwargs["out_root"] / "heavy" / "heavy_a.wav")
    assert abs(out.size - int(1.2 * RATE)) / RATE <= 0.010
    assert not list((kwargs["out_root"] / "heavy").glob(".*"))      # no temp leftovers

    stamp = (kwargs["out_root"] / "heavy" / "heavy_a.wav").stat().st_mtime_ns
    capsys.readouterr()
    assert mastering.run(**kwargs) == 0
    assert "pending=0" in capsys.readouterr().out
    assert (kwargs["out_root"] / "heavy" / "heavy_a.wav").stat().st_mtime_ns == stamp


@needs_ffmpeg
def test_resume_redoes_clip_when_row_missing_or_source_newer(tmp_path, capsys):
    kwargs = build_tree(tmp_path)
    assert mastering.run(**kwargs) == 0
    table_file = mastering.table_path("heavy", kwargs["state_root"])
    rows = mastering.read_table(table_file)
    del rows["HEAVY-2"]
    mastering.write_table(table_file, rows)
    capsys.readouterr()
    assert mastering.run(**kwargs) == 0
    assert "pending=1" in capsys.readouterr().out
    assert sorted(mastering.read_table(table_file)) == ["HEAVY-1", "HEAVY-2"]
    source = kwargs["src_root"] / "heavy" / "heavy_a.wav"
    target = kwargs["out_root"] / "heavy" / "heavy_a.wav"
    future = target.stat().st_mtime + 100
    os.utime(source, (future, future))
    capsys.readouterr()
    assert mastering.run(**kwargs) == 0
    assert "pending=1" in capsys.readouterr().out


@needs_ffmpeg
def test_limit_and_failed_clip_rc(tmp_path):
    kwargs = build_tree(tmp_path)
    assert mastering.run(**{**kwargs, "limit": 1}) == 0
    assert sorted(mastering.read_table(mastering.table_path("heavy", kwargs["state_root"]))) == ["HEAVY-1"]

    def broken(core, count):
        raise RuntimeError("boom")

    kwargs["state_root"] = tmp_path / "state2"
    kwargs["out_root"] = tmp_path / "out2"
    assert mastering.run(**{**kwargs, "stretch": broken}) == 1


def test_bad_speaker_slug_rejected(tmp_path):
    with pytest.raises(ValueError):
        mastering.run(speaker="../x", lines=tmp_path / "none.tsv")


def test_default_src_root_prefers_final_when_isolator_ran(tmp_path, monkeypatch):
    monkeypatch.setattr(mastering.paths, "FINAL", tmp_path / "final")
    monkeypatch.setattr(mastering.paths, "CONVERTED", tmp_path / "converted")
    assert mastering.default_src_root("heavy") == tmp_path / "converted"
    write_wav(tmp_path / "final" / "heavy" / "x.wav", sine(0.1))
    assert mastering.default_src_root("heavy") == tmp_path / "final"
