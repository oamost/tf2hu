import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import run.tts_missing as tm  # noqa: E402


def test_missing_ids_lists_only_rows_without_wav(tmp_path, monkeypatch):
    from common import paths
    monkeypatch.setattr(paths, "TTS", tmp_path / "tts")
    lines = tmp_path / "lines.tsv"
    lines.write_text(
        "speaker\tpath\tid\thungarian\ttags\toriginal_duration_sec\ttiming_risk\ttts_text\tcategory\trule\n"
        "heavy\tsound/vo/a.mp3\tH-1\tx\t\t1\tLOW\tx\tspeech\ttts\n"
        "heavy\tsound/vo/b.mp3\tH-2\tx\t\t1\tLOW\tx\tspeech\ttts\n"
        "heavy\tsound/vo/c.mp3\tH-3\t\t\t1\tLOW\t\tnonspeech\trvc_only\n"
        "scout\tsound/vo/d.mp3\tS-1\tx\t\t1\tLOW\tx\tspeech\ttts\n", encoding="utf-8")
    done = tmp_path / "tts" / "heavy" / "a.wav"
    done.parent.mkdir(parents=True)
    done.write_bytes(b"RIFF")
    assert tm.missing_ids("heavy", lines) == ["H-2"]
    assert tm.missing_ids("scout", lines) == ["S-1"]
