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


@pytest.mark.parametrize("factor,expected", [
    (0.5, "shorter"), (0.97, "shorter"), (0.98, "fit"), (1.0, "fit"), (1.02, "fit"),
    (1.03, "speedup"), (1.10, "speedup"), (1.20, "speedup"), (1.21, "capped"), (1.5, "capped")])
def test_factor_classes(factor, expected):
    assert mastering.classify_factor(factor) == expected


def test_speedup_cap_constants():
    assert mastering.MAX_SPEEDUP == 1.20
    assert mastering.TABLE_HEADER[-2:] == ("speed", "overrun_sec")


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
    # gain only: the very same samples (the core is not stretched), level scaled by the gain
    lead_o, _ = mastering.edges(original)
    lead_i, _ = mastering.edges(clip)
    count = int(1.0 * RATE)
    core = result.audio[lead_o:lead_o + count]
    ref = clip[lead_i:lead_i + count]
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
@pytest.mark.parametrize("core_dur,expected_class,speed", [
    (0.95, "shorter", 1.0), (1.00, "fit", 1.0), (1.10, "speedup", 1.10),
    (1.15, "speedup", 1.15)])
def test_duration_policy(core_dur, expected_class, speed):
    original = clip_with_edges(0.1, 1.0, 0.1)           # 1.2 s
    clip = clip_with_edges(0.1, core_dur, 0.1)
    result = mastering.master_clip(clip, original, stretch=fake_stretch)
    assert result.stretch_class == expected_class
    assert result.speed == pytest.approx(speed, abs=1e-3)
    assert not result.needs_retake
    if expected_class == "speedup":
        assert abs(result.audio.size - original.size) <= 10   # now fits the original
    else:
        assert result.audio.size == clip.size                 # untouched, may end earlier/later
    assert result.overrun_sec == pytest.approx(
        max(0.0, (result.audio.size - original.size) / RATE), abs=1e-3)


@needs_ffmpeg
def test_shorter_clip_is_untouched_and_keeps_its_samples():
    original = clip_with_edges(0.1, 1.0, 0.1, amp=0.2)
    clip = clip_with_edges(0.1, 0.8, 0.1, amp=0.2)       # same level, factor 0.8
    called = []
    result = mastering.master_clip(clip, original, stretch=lambda *a: called.append(a))
    assert result.stretch_class == "shorter" and not called
    assert result.speed == 1.0 and result.overrun_sec == 0.0
    assert result.audio.size == clip.size                # no slowing down, no padding
    assert np.allclose(result.audio, clip * np.float32(10 ** (result.gain_db / 20)),
                       atol=1e-6)                        # the very same samples, gain only
    assert result.audio.size < original.size             # simply ends earlier


@needs_ffmpeg
def test_capped_clip_is_sped_up_by_exactly_120_percent():
    original = clip_with_edges(0.1, 1.0, 0.1, amp=0.2)
    clip = clip_with_edges(0.1, 1.6, 0.1, amp=0.1)       # factor 1.6
    counts = []
    result = mastering.master_clip(clip, original, stretch=lambda core, count: (
        counts.append(count), fake_stretch(core, count))[1])
    assert result.stretch_class == "capped"
    assert result.speed == pytest.approx(1.20, abs=1e-6)
    assert abs(counts[0] - int(round(1.6 * RATE / 1.20))) <= 5   # sped up by exactly 1.20
    expected = int(0.1 * RATE) + counts[0] + int(0.1 * RATE)
    assert result.audio.size == pytest.approx(expected, abs=10)
    assert result.overrun_sec == pytest.approx((expected - original.size) / RATE, abs=1e-3)
    assert 0.3 < result.overrun_sec < 2.0
    assert not result.needs_retake                       # still longer, but under 2 s


@needs_ffmpeg
def test_capped_overrun_marks_needs_retake():
    original = clip_with_edges(0.1, 1.0, 0.1)
    clip = clip_with_edges(0.1, 3.8, 0.1)                # factor 3.8
    result = mastering.master_clip(clip, original, stretch=fake_stretch)
    assert result.stretch_class == "capped" and result.speed == pytest.approx(1.20)
    assert result.overrun_sec > 2.0 and result.needs_retake


@needs_ffmpeg
def test_force_plain_skips_the_speedup_but_matches_loudness():
    original = clip_with_edges(0.1, 1.0, 0.1, amp=0.2)
    clip = clip_with_edges(0.1, 1.6, 0.1, amp=0.1)
    called = []
    result = mastering.master_clip(clip, original, stretch=lambda *a: called.append(a),
                                   force_plain=True)
    assert result.stretch_class == "capped+plain" and not called
    assert result.speed == 1.0 and result.overrun_sec > 0.5
    assert result.audio.size == pytest.approx(clip.size, abs=10)   # no stretch at all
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
    for name in "abcde":
        write_wav(inp / f"sound/vo/heavy_{name}.wav", clip_with_edges(0.1, 1.0, 0.1, amp=0.2))
    write_wav(src / "heavy/heavy_a.wav", clip_with_edges(0.1, 1.05, 0.1, amp=0.05))  # speedup
    write_wav(src / "heavy/heavy_b.wav", clip_with_edges(0.1, 2.0, 0.1, amp=0.05))   # capped
    write_wav(src / "heavy/heavy_c.wav", clip_with_edges(0.1, 1.0, 0.1))
    write_wav(src / "heavy/heavy_d.wav", clip_with_edges(0.1, 3.8, 0.1, amp=0.05))   # capped, overrun
    write_wav(src / "heavy/heavy_e.wav", clip_with_edges(0.1, 0.8, 0.1, amp=0.05))   # shorter
    lines = tmp_path / "lines.tsv"
    rows = ["speaker\tpath\tid\tcategory\trule",
            "heavy\tsound/vo/heavy_a.wav\tHEAVY-1\tspeech\ttts",
            "heavy\tsound/vo/heavy_b.wav\tHEAVY-2\tspeech\ttts",
            "heavy\tsound/vo/heavy_c.wav\tHEAVY-3\tnonspeech\tcopy",
            "heavy\tsound/vo/heavy_gone.wav\tHEAVY-4\tspeech\ttts",
            "heavy\tsound/vo/heavy_d.wav\tHEAVY-5\tspeech\ttts",
            "heavy\tsound/vo/heavy_e.wav\tHEAVY-6\tspeech\ttts",
            "scout\tsound/vo/heavy_c.wav\tSCOUT-1\tspeech\ttts"]
    lines.write_text("\n".join(rows) + "\n", encoding="utf-8")
    return dict(speaker="heavy", src_root=src, lines=lines, input_root=inp,
                out_root=tmp_path / "out", state_root=tmp_path / "state", stretch=fake_stretch, jobs=2)


@needs_ffmpeg
def test_run_table_retake_list_and_resume(tmp_path, capsys):
    kwargs = build_tree(tmp_path)
    assert mastering.run(**kwargs) == 0
    table_file = mastering.table_path("heavy", kwargs["state_root"])
    table = mastering.read_table(table_file)
    assert sorted(table) == ["HEAVY-1", "HEAVY-2", "HEAVY-5", "HEAVY-6"]  # copy, missing, other speaker skipped
    assert table["HEAVY-1"]["stretch_class"] == "speedup" and table["HEAVY-1"]["needs_retake"] == "0"
    assert table["HEAVY-1"]["speed"] == "1.050" and table["HEAVY-1"]["overrun_sec"] == "0.000"
    assert table["HEAVY-2"]["stretch_class"] == "capped" and table["HEAVY-2"]["needs_retake"] == "0"
    assert table["HEAVY-2"]["speed"] == "1.200" and float(table["HEAVY-2"]["overrun_sec"]) > 0.5
    assert table["HEAVY-5"]["stretch_class"] == "capped" and table["HEAVY-5"]["needs_retake"] == "1"
    assert float(table["HEAVY-5"]["overrun_sec"]) > 2.0
    assert table["HEAVY-6"]["stretch_class"] == "shorter" and table["HEAVY-6"]["speed"] == "1.000"
    header = table_file.read_text(encoding="utf-8").splitlines()[0].split("\t")
    assert header[:3] == ["id", "path", "ratio"] and header[-2:] == ["speed", "overrun_sec"]
    retake = (kwargs["state_root"] / "mastering" / "heavy.retake.txt").read_text().split()
    assert retake == ["HEAVY-5"]
    out = read_wav(kwargs["out_root"] / "heavy" / "heavy_a.wav")
    assert abs(out.size - int(1.2 * RATE)) / RATE <= 0.010
    assert read_wav(kwargs["out_root"] / "heavy" / "heavy_e.wav").size == pytest.approx(int(1.0 * RATE), abs=10)  # ends earlier
    assert not list((kwargs["out_root"] / "heavy").glob(".*"))      # no temp leftovers

    stamp = (kwargs["out_root"] / "heavy" / "heavy_a.wav").stat().st_mtime_ns
    capsys.readouterr()
    assert mastering.run(**kwargs) == 0
    assert "pending=0" in capsys.readouterr().out
    assert (kwargs["out_root"] / "heavy" / "heavy_a.wav").stat().st_mtime_ns == stamp


@needs_ffmpeg
def test_no_speedup_ids_masters_plain_and_redoes(tmp_path, capsys):
    kwargs = build_tree(tmp_path)
    assert mastering.run(**kwargs) == 0
    ids = tmp_path / "revert.txt"
    ids.write_text("HEAVY-5\n", encoding="utf-8")
    capsys.readouterr()
    assert mastering.run(**{**kwargs, "no_speedup": ids}) == 0
    assert "pending=1" in capsys.readouterr().out                  # always redone
    row = mastering.read_table(mastering.table_path("heavy", kwargs["state_root"]))["HEAVY-5"]
    assert row["stretch_class"] == "capped+plain" and row["speed"] == "1.000"
    assert read_wav(kwargs["out_root"] / "heavy" / "heavy_d.wav").size == pytest.approx(int(4.0 * RATE), abs=10)
    capsys.readouterr()
    assert mastering.run(**{**kwargs, "no_speedup": ids}) == 0
    assert "pending=1" in capsys.readouterr().out


@needs_ffmpeg
def test_old_table_without_new_columns_stays_readable(tmp_path):
    state = tmp_path / "state"
    table_file = mastering.table_path("heavy", state)
    table_file.parent.mkdir(parents=True)
    old_header = "\t".join(mastering.TABLE_HEADER[:13])
    table_file.write_text(old_header + "\nHEAVY-9\tsound/vo/x.mp3\t1.1000\tfit\t-1\t-2\t-1\t1.00\t"
                           "10.0\t10.0\t20.0\t20.0\t0\n", encoding="utf-8")
    rows = mastering.read_table(table_file)
    assert "speed" not in rows["HEAVY-9"]
    mastering.write_table(table_file, rows)
    lines = table_file.read_text(encoding="utf-8").splitlines()
    assert lines[0].split("\t")[-2:] == ["speed", "overrun_sec"]
    assert lines[1].endswith("\t0\t\t")                             # missing cells stay blank
    assert mastering.read_table(table_file)["HEAVY-9"]["stretch_class"] == "fit"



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
    assert sorted(mastering.read_table(table_file)) == ["HEAVY-1", "HEAVY-2", "HEAVY-5", "HEAVY-6"]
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
