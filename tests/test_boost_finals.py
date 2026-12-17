"""run.boost_finals: the one-time boost starts from the locked master, never stacks and re-renders on changed parameters (hermetic)."""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
import wave
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

from run import boost_finals as bf  # noqa: E402


def make_wav(path: Path, amp: int = 8000, n: int = 4800) -> None:
    import math
    import struct
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(48000)
        w.writeframes(b"".join(struct.pack("<h", int(amp * math.sin(i / 20))) for i in range(n)))


def test_filter_chain_has_gain_bass_and_limiter():
    f = bf.params()
    assert f.startswith("volume=1.75,") and "bass=g=9.2:f=110" in f and "alimiter=limit=0.97" in f
    assert bf.params(1.25, 0) .startswith("volume=1.25,bass=g=0")


def test_boost_is_idempotent_and_rerenders_only_on_change(tmp_path):
    src = tmp_path / "m.wav"; src.write_bytes(b"master")
    calls = []

    def fake(s, d, filt, nice=15):
        calls.append((Path(s).name, filt)); Path(d).write_bytes(b"boosted:" + Path(s).read_bytes())
    items = [{"id": "E-1", "wav": src}]
    done, bad = bf.boost(items, tmp_path / "out", runner=fake)
    assert not bad and (tmp_path / "out" / "E-1.wav").read_bytes() == b"boosted:master" and len(calls) == 1
    bf.boost(items, tmp_path / "out", runner=fake)
    assert len(calls) == 1                                                       # second run: nothing re-rendered, nothing stacked
    bf.boost(items, tmp_path / "out", gain=1.25, runner=fake)
    assert len(calls) == 2 and (tmp_path / "out" / "E-1.wav").read_bytes() == b"boosted:master"      # always from the master
    src.write_bytes(b"new master")
    bf.boost(items, tmp_path / "out", gain=1.25, runner=fake)
    assert len(calls) == 3
    assert json.loads((tmp_path / "out" / "manifest.json").read_text())["E-1"]["filter"] == bf.params(1.25)
    assert src.read_bytes() == b"new master"                                       # the master is never touched


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg missing")
def test_real_ffmpeg_raises_the_level_without_clipping(tmp_path):
    src = tmp_path / "m.wav"; make_wav(src, amp=8000)
    _, bad = bf.boost([{"id": "E-1", "wav": src}], tmp_path / "o")
    assert not bad
    def peak(p):
        with wave.open(str(p)) as w:
            import array
            a = array.array("h"); a.frombytes(w.readframes(w.getnframes())); return max(abs(x) for x in a)
    assert peak(tmp_path / "o" / "E-1.wav") > peak(src)
    loud = tmp_path / "l.wav"; make_wav(loud, amp=32000)
    bf.boost([{"id": "E-2", "wav": loud}], tmp_path / "o")
    assert peak(tmp_path / "o" / "E-2.wav") <= 32767 * 0.98                         # the limiter holds


def test_second_generation_is_replaced_not_accumulated(tmp_path):
    a, b = tmp_path / "a.wav", tmp_path / "b.wav"
    a.write_bytes(b"A"); b.write_bytes(b"B")

    def fake(s, d, filt, nice=15):
        Path(d).write_bytes(b"gen2:" + Path(s).read_bytes())
    out = tmp_path / "out"
    bf.boost([{"id": "E-1", "wav": a}, {"id": "E-2", "wav": b}], out, runner=fake)
    assert sorted(p.name for p in out.glob("*.wav")) == ["E-1.wav", "E-2.wav"]
    bf.boost([{"id": "E-1", "wav": a}], out, gain=1.3, runner=fake)                   # E-2 left the list, new parameters
    assert sorted(p.name for p in out.glob("*.wav")) == ["E-1.wav"]
    assert sorted(json.loads((out / "manifest.json").read_text())) == ["E-1"]
    assert a.read_bytes() == b"A" and b.read_bytes() == b"B"                          # generation 1 untouched


def test_the_approved_baseline_is_the_default():
    base = json.loads((REPO / "mapping" / "gen2_baseline.json").read_text(encoding="utf-8"))
    assert base["approved_by"] == "owner"
    assert (bf.GAIN, bf.BASS_DB, bf.BASS_HZ, bf.LIMIT) == (base["gain"], base["bass_db"], base["bass_hz"], base["limit"])
    assert bf.params() == f"volume={base['gain']:g},bass=g={base['bass_db']:g}:f={base['bass_hz']},w=0.7,alimiter=limit={base['limit']:g}:level=disabled".replace(",w=0.7", ":w=0.7")


def test_echo_applies_only_to_the_listed_speakers_before_the_limiter(tmp_path):
    a, b = tmp_path / "a.wav", tmp_path / "b.wav"
    a.write_bytes(b"A"); b.write_bytes(b"B")
    seen = {}

    def fake(s, d, filt, nice=15):
        seen[Path(s).name] = filt; Path(d).write_bytes(b"x")
    bf.boost([{"id": "ADM-1", "speaker": "administrator", "wav": a}, {"id": "SCO-1", "speaker": "scout", "wav": b}], tmp_path / "o", runner=fake,
             extra_by_speaker={"administrator": "aecho=0.85:0.9:75|150:0.28|0.14"})
    assert "aecho=0.85:0.9:75|150:0.28|0.14,alimiter" in seen["a.wav"] and "aecho" not in seen["b.wav"]
    assert seen["a.wav"].startswith(bf.params().split(",alimiter")[0])                 # loudness + bass unchanged: the baseline
    m = json.loads((tmp_path / "o" / "manifest.json").read_text())
    assert "aecho" in m["ADM-1"]["filter"] and "aecho" not in m["SCO-1"]["filter"]
    n = len(seen)
    bf.boost([{"id": "SCO-1", "speaker": "scout", "wav": b}, {"id": "ADM-1", "speaker": "administrator", "wav": a}], tmp_path / "o", runner=fake,
             extra_by_speaker={"administrator": "aecho=0.85:0.9:75|150:0.28|0.14"})
    assert len(seen) == n                                                              # nothing re-rendered, nothing stacked


def test_the_effects_file_lists_the_five_planned_speakers():
    assert sorted(bf.effects()) == ["administrator", "blutarch", "bombinomicon", "mann_brothers", "redmond"]
