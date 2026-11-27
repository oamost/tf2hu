import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import run.restore_missing as rm  # noqa: E402


def test_restores_the_best_verified_archived_take(tmp_path, monkeypatch):
    from common import paths
    monkeypatch.setattr(paths, "STATE", tmp_path / "state")
    monkeypatch.setattr(paths, "TTS", tmp_path / "tts")
    (paths.STATE / "tts_verify").mkdir(parents=True)
    (paths.STATE / "lines.tsv").write_text(
        "speaker\tpath\tid\thungarian\ttags\toriginal_duration_sec\ttiming_risk\ttts_text\tcategory\trule\n"
        "heavy\tsound/vo/a.mp3\tH-1\tx\t\t1\tLOW\tx\tspeech\ttts\n"
        "heavy\tsound/vo/b.mp3\tH-2\tx\t\t1\tLOW\tx\tspeech\ttts\n", encoding="utf-8")
    (paths.STATE / "tts_verify" / "heavy.tsv").write_text(
        "id\tpath\tref_text\thyp_text\twer\tmetric\tverdict\tattempt\tlimit\tswapped\n"
        "H-1\tp\tr\th\t0.9\twer\tbad\t0\t\t0\n"
        "H-1\tp\tr\th\t0.2\twer\tok\t1\t\t0\n", encoding="utf-8")
    take_dir = tmp_path / "tts" / "heavy" / "_takes"
    take_dir.mkdir(parents=True)
    (take_dir / "a.attempt0.wav").write_bytes(b"RIFF-worse")
    (take_dir / "a.attempt1.wav").write_bytes(b"RIFF-best")
    (tmp_path / "tts" / "heavy" / "b.wav").write_bytes(b"RIFF-present")
    restored, unresolved = rm.restore_speaker("heavy")
    assert (restored, unresolved) == (1, [])
    assert (tmp_path / "tts" / "heavy" / "a.wav").read_bytes() == b"RIFF-best"
    assert (take_dir / "a.attempt0.wav").is_file()          # nothing else is touched
