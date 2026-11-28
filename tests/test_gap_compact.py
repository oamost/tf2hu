import hashlib
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from pipeline import gap_compact as gc  # noqa: E402

RATE = 44100


def tone(seconds, freq=220.0, amp=0.3):
    t = np.arange(int(seconds * RATE)) / RATE
    return (amp * np.sin(2 * np.pi * freq * t)).astype(np.float32)[:, None]


def silence(seconds):
    return np.zeros((int(seconds * RATE), 1), dtype=np.float32)


def test_long_gap_is_cut_to_keep_length_and_speech_is_untouched():
    clip = np.concatenate([silence(0.2), tone(0.5), silence(2.0), tone(0.5), silence(0.2)])
    out, cuts, removed, longest = gc.compact(clip, RATE)
    assert cuts == 1 and abs(longest - 2.0) < 0.02
    # 2.0 s gap -> 0.35 s kept; one 5 ms cross-fade overlap shortens by 0.005 s more
    assert abs((len(clip) - len(out)) / RATE - (removed + gc.XFADE_S)) < 0.002
    assert abs(len(out) / RATE - (len(clip) / RATE - 1.65 - gc.XFADE_S)) < 0.02
    # both tone bursts survive sample for sample (compare the middle of each)
    assert np.allclose(out[int(0.3 * RATE):int(0.6 * RATE)], clip[int(0.3 * RATE):int(0.6 * RATE)])


def test_natural_pause_and_edges_are_untouched():
    clip = np.concatenate([silence(1.0), tone(0.4), silence(0.4), tone(0.4), silence(1.0)])
    out, cuts, removed, _ = gc.compact(clip, RATE)
    assert cuts == 0 and removed == 0.0 and out is clip  # 0.4 s pause < 0.5 s; lead/trail left alone


def test_deterministic_bytes():
    clip = np.concatenate([tone(0.3), silence(1.2), tone(0.3), silence(0.9), tone(0.3)])
    a = gc.compact(clip, RATE)[0]
    b = gc.compact(clip.copy(), RATE)[0]
    assert hashlib.sha256(a.tobytes()).hexdigest() == hashlib.sha256(b.tobytes()).hexdigest()
    assert gc.compact(clip, RATE)[1] == 2


def test_no_click_at_the_junction():
    clip = np.concatenate([tone(0.3), silence(1.5), tone(0.3)])
    out = gc.compact(clip, RATE)[0]
    assert float(np.abs(np.diff(out[:, 0])).max()) < 0.1  # a tone of 0.3 amplitude at 220 Hz steps < 0.01


def test_quiet_clip_threshold_is_lowered():
    quiet = tone(0.5, amp=0.003)  # peak about -50 dBFS
    clip = np.concatenate([quiet, silence(1.0), quiet])
    assert gc.compact(clip, RATE)[1] == 1  # the soft speech is not mistaken for silence


def test_wav_roundtrip_and_process_speaker(tmp_path, monkeypatch):
    from common import paths
    from run import tts_batch as batch
    monkeypatch.setattr(paths, "STATE", tmp_path / "state")
    monkeypatch.setattr(paths, "TTS", tmp_path / "tts")
    (paths.STATE).mkdir()
    (paths.STATE / "lines.tsv").write_text(
        "speaker\tpath\tid\thungarian\ttags\toriginal_duration_sec\ttiming_risk\ttts_text\tcategory\trule\n"
        "heavy\tsound/vo/a.mp3\tH-1\tx\t\t1\tLOW\tx\tspeech\ttts\n"
        "heavy\tsound/vo/b.mp3\tH-2\tx\t\t1\tLOW\tx\tspeech\ttts\n", encoding="utf-8")
    target = batch.output_path("heavy", "sound/vo/a.mp3")
    target.parent.mkdir(parents=True)
    gc.write_wav(target, np.concatenate([tone(0.3), silence(2.0), tone(0.3)]), RATE)
    other = batch.output_path("heavy", "sound/vo/b.mp3")
    gc.write_wav(other, np.concatenate([tone(0.3), silence(0.3), tone(0.3)]), RATE)
    ids = tmp_path / "ids.txt"
    report = gc.process_speaker("heavy", emit_ids=ids)
    assert report["changed"] == 1 and ids.read_text().split() == ["H-1"]
    assert (target.parent / "_takes" / "a.attempt0.wav").is_file()  # the old take is preserved
    new, rate, _ = gc.read_wav(target)
    assert len(new) / rate < 1.3
    # resumable: a second run changes nothing and does not touch the archive
    assert gc.process_speaker("heavy")["changed"] == 0


def test_only_ids_restricts_and_overrides_the_sidecar(tmp_path, monkeypatch):
    from common import paths
    from run import tts_batch as batch
    monkeypatch.setattr(paths, "STATE", tmp_path / "state")
    monkeypatch.setattr(paths, "TTS", tmp_path / "tts")
    (paths.STATE).mkdir()
    (paths.STATE / "lines.tsv").write_text(
        "speaker\tpath\tid\thungarian\ttags\toriginal_duration_sec\ttiming_risk\ttts_text\tcategory\trule\n"
        "heavy\tsound/vo/a.mp3\tH-1\tx\t\t1\tLOW\tx\tspeech\ttts\n"
        "heavy\tsound/vo/b.mp3\tH-2\tx\t\t1\tLOW\tx\tspeech\ttts\n", encoding="utf-8")
    gapped = np.concatenate([tone(0.3), silence(2.0), tone(0.3)])
    a, b = batch.output_path("heavy", "sound/vo/a.mp3"), batch.output_path("heavy", "sound/vo/b.mp3")
    a.parent.mkdir(parents=True)
    gc.write_wav(a, gapped, RATE)
    gc.write_wav(b, gapped, RATE)
    # only H-2 is touched
    assert gc.process_speaker("heavy", only_ids={"H-2"})["changed"] == 1
    assert len(gc.read_wav(a)[0]) / RATE > 2.0 and len(gc.read_wav(b)[0]) / RATE < 1.3
    # H-2 is in the sidecar now: a plain run only picks up H-1, an explicit request compacts H-2 again
    gc.write_wav(b, gapped, RATE)
    assert gc.process_speaker("heavy")["changed"] == 1
    assert len(gc.read_wav(b)[0]) / RATE > 2.0                    # skipped by the sidecar
    assert gc.process_speaker("heavy", only_ids={"H-2"})["changed"] == 1
    assert len(gc.read_wav(b)[0]) / RATE < 1.3
