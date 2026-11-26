import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from run import audiocpp_pins as ap  # noqa: E402


def test_write_and_load_roundtrip(tmp_path):
    for name, rel in ap.FILES.items():
        target = tmp_path / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(rel.encode())
    pins_file = tmp_path / "pins.json"
    pins = ap.write(root=tmp_path, path=pins_file)
    assert set(pins) == set(ap.FILES)
    loaded = ap.load(pins_file)
    assert loaded["audiocpp_cli"]["bytes"] == len(ap.FILES["audiocpp_cli"].encode())
    assert len(loaded["audiocpp_cli"]["sha256"]) == 64


def test_missing_file_is_refused_and_absent_pins_mean_defaults(tmp_path):
    import pytest
    with pytest.raises(FileNotFoundError):
        ap.write(root=tmp_path, path=tmp_path / "p.json")
    assert ap.load(tmp_path / "none.json") == {}
    (tmp_path / "bad.json").write_text("{not json")
    assert ap.load(tmp_path / "bad.json") == {}
