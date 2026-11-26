import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import run.make_native_refs as mr  # noqa: E402


def test_make_writes_wav_and_text_and_skips_when_present(tmp_path, monkeypatch):
    voices = tmp_path / "voices"
    voices.mkdir()
    (voices / "hu_HU-imre-medium.onnx").write_bytes(b"x")
    monkeypatch.setattr(mr, "VOICE_DIR", voices)
    fake = tmp_path / "piper"
    fake.write_text(
        "#!/bin/sh\n"
        "cat > /dev/null\n"
        "while [ $# -gt 0 ]; do\n"
        "  if [ \"$1\" = --output_file ]; then out=\"$2\"; fi\n"
        "  shift\n"
        "done\n"
        "printf RIFF > \"$out\"\n")
    fake.chmod(0o755)
    out_dir = tmp_path / "refs"
    wav = mr.make("imre", piper=fake, out_dir=out_dir)
    assert wav.read_bytes() == b"RIFF"
    assert (out_dir / "native_imre.txt").read_text().strip() == mr.TEXT
    wav.write_bytes(b"KEEP")                       # an existing clip is not regenerated without --force
    assert mr.make("imre", piper=fake, out_dir=out_dir).read_bytes() == b"KEEP"


def test_missing_voice_is_reported(tmp_path, monkeypatch):
    import pytest
    monkeypatch.setattr(mr, "VOICE_DIR", tmp_path)
    with pytest.raises(FileNotFoundError):
        mr.make("berta", out_dir=tmp_path / "o")
