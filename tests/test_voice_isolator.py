"""Unit tests for pipeline.voice_isolator (no torch, no soundfile needed) plus a smoke test."""

import os
import subprocess
import sys
import wave
from pathlib import Path

import numpy as np
import pytest

from common import paths
from pipeline import voice_isolator as vi

ISOLATOR_PYTHON = paths.THIRDPARTY / "isolator_env" / "bin" / "python"
REPO = Path(__file__).resolve().parents[1]
RATE = 48000


def write_pcm16(path, wav, rate=RATE):
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as stream:
        stream.setnchannels(1)
        stream.setsampwidth(2)
        stream.setframerate(rate)
        stream.writeframes((np.clip(wav, -1, 1) * 32767).astype("<i2").tobytes())


def fake_reader(path):
    with wave.open(str(path), "rb") as stream:
        rate = stream.getframerate()
        data = np.frombuffer(stream.readframes(stream.getnframes()), dtype="<i2")
    return data.astype(np.float32) / 32767, rate


def fake_writer(path, wav, rate):
    """Stdlib stand-in for vi.write_wav: same atomic rename, same scale-down."""
    wav = np.asarray(wav, dtype=np.float32)
    top = vi.peak(wav)
    if top > 1.0:
        wav = wav / np.float32(top)
    staging = path.with_name(f".partial-{path.name}")
    write_pcm16(staging, wav, rate)
    os.replace(staging, path)
    return wav


def tone(seconds=0.5, amp=0.5):
    t = np.arange(int(seconds * RATE)) / RATE
    return (amp * np.sin(2 * np.pi * 220 * t)).astype(np.float32)


def half(wav, rate):  # injected "isolator": removes half the level
    return wav * 0.5


@pytest.fixture
def tree(tmp_path):
    src = tmp_path / "converted"
    write_pcm16(src / "heavy" / "b.wav", tone())
    write_pcm16(src / "heavy" / "sub" / "a.wav", tone(amp=0.8))
    write_pcm16(src / "heavy" / "sub" / "skip.txt", tone())
    write_pcm16(src / "heavy" / "_takes" / "old.stale.wav", tone())
    write_pcm16(src / "heavy" / ".partial-1-x.wav", tone())
    return tmp_path


def run(tree, **kw):
    return vi.run_speaker("heavy", src_root=tree / "converted", dst_root=tree / "final",
                          state_root=tree / "state", process=half, reader=fake_reader,
                          writer=fake_writer, log=lambda *_: None, **kw)


def test_path_mapping_and_listing(tree):
    src_dir = tree / "converted" / "heavy"
    clips = vi.list_clips(src_dir)
    assert [c.relative_to(src_dir).as_posix() for c in clips] == ["b.wav", "sub/a.wav"]
    dst = vi.map_destination(clips[1], src_dir, tree / "final" / "heavy")
    assert dst == tree / "final" / "heavy" / "sub" / "a.wav"
    assert vi.list_clips(tree / "missing") == []


def test_processes_all_and_resumes(tree):
    counts = run(tree)
    assert (counts["total"], counts["done"], counts["skipped"], counts["failed"]) == (2, 2, 0, 0)
    assert (tree / "final" / "heavy" / "sub" / "a.wav").is_file()
    again = run(tree)
    assert (again["done"], again["skipped"]) == (0, 2)
    rows = (tree / "state" / "isolator" / "heavy.tsv").read_text().splitlines()
    assert len(rows) == 3  # header + 2 rows, nothing appended on the resumed run


def test_resume_reprocesses_when_source_is_newer(tree):
    run(tree)
    src = tree / "converted" / "heavy" / "b.wav"
    dst = tree / "final" / "heavy" / "b.wav"
    os.utime(dst, (1000, 1000))
    assert not vi.is_up_to_date(src, dst)
    assert run(tree)["done"] == 1


def test_limit_counts_pending_clips_only(tree):
    assert run(tree, limit=1)["done"] == 1
    assert run(tree, limit=1)["done"] == 1
    assert run(tree, limit=1)["done"] == 0


def test_stats_row_format(tree):
    run(tree)
    lines = (tree / "state" / "isolator" / "heavy.tsv").read_text().splitlines()
    assert lines[0].split("\t") == list(vi.STATS_HEADER)
    cells = lines[1].split("\t")
    assert len(cells) == 7 and cells[0] == "b.wav"
    src_rms, dst_rms, src_peak, dst_peak, removed, seconds = map(float, cells[1:])
    assert dst_rms == pytest.approx(src_rms - 6.02, abs=0.1)  # halved amplitude
    assert removed == pytest.approx(src_rms - 6.02, abs=0.1)  # src - dst is half of src
    assert dst_peak == pytest.approx(src_peak / 2, abs=1e-3)
    assert seconds >= 0


def test_stats_helpers():
    assert vi.rms_db(np.zeros(10)) == vi.SILENCE_DB
    assert vi.rms_db(np.ones(10)) == pytest.approx(0.0)
    assert vi.peak(np.array([0.1, -0.7])) == pytest.approx(0.7)
    row = vi.stats_row("x.wav", np.ones(4), np.ones(4), 1.5)
    assert row[5] == vi.SILENCE_DB  # nothing removed
    assert vi.format_row(row).split("\t")[0] == "x.wav"


def test_atomic_write_leaves_no_partial_on_failure(tree):
    def broken_process(wav, rate):
        raise RuntimeError("boom")
    messages = []
    counts = vi.run_speaker("heavy", src_root=tree / "converted", dst_root=tree / "final",
                            state_root=tree / "state", process=broken_process,
                            reader=fake_reader, writer=fake_writer, log=messages.append)
    assert counts["failed"] == 2 and counts["done"] == 0
    assert not (tree / "final").exists() or not list((tree / "final").rglob("*.wav"))
    assert not (tree / "state" / "isolator" / "heavy.tsv").exists()


def test_scale_down_instead_of_clipping(tree):
    out = tree / "loud.wav"
    wav = np.array([0.5, -1.5, 1.0], dtype=np.float32)
    written = fake_writer(out, wav, RATE)
    assert vi.peak(written) == pytest.approx(1.0)
    assert not list(tree.glob(".partial-*"))


def test_bad_speaker_slug_rejected(tree):
    with pytest.raises(ValueError):
        vi.run_speaker("../x", src_root=tree, dst_root=tree, process=half)


@pytest.mark.skipif(not ISOLATOR_PYTHON.exists() or not vi.WEIGHTS.exists(),
                    reason="isolator_env or weights missing")
def test_real_model_smoke_cpu(tmp_path):
    src = tmp_path / "in" / "heavy"
    write_pcm16(src / "t.wav", tone(1.0), RATE)
    result = subprocess.run(
        ["nice", "-n", "10", str(ISOLATOR_PYTHON), "-m", "pipeline.voice_isolator",
         "--speaker", "heavy", "--src-root", str(tmp_path / "in"),
         "--dst-root", str(tmp_path / "out"), "--device", "cpu", "--threads", "2", "--limit", "1",
         "--state-root", str(tmp_path / "state")],
        cwd=REPO, capture_output=True, text=True, timeout=600,
        env=os.environ)
    assert result.returncode == 0, result.stderr[-2000:]
    out = tmp_path / "out" / "heavy" / "t.wav"
    with wave.open(str(out), "rb") as stream:
        assert (stream.getframerate(), stream.getnchannels(), stream.getsampwidth()) == (RATE, 1, 2)
        assert stream.getnframes() == RATE
    assert not list(tmp_path.rglob(".partial-*"))
