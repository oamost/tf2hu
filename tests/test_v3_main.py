"""Pipeline v3 entry: pilot selection and pilot metrics (pure parts)."""
import json

from run import v3_main


def _rows(speaker, n):
    return [{"id": f"{speaker[:2].upper()}-{i:04d}", "speaker": speaker, "category": "speech", "rule": "tts", "path": f"p/{speaker}/{i}.mp3"} for i in range(n)]


def test_pilot_batches_pick_four_speakers_with_evenly_spaced_lines():
    rows = _rows("heavy", 200) + _rows("scout", 100) + _rows("medic", 90) + _rows("mann_brothers", 30) + _rows("pyro", 80)
    bs = v3_main.pilot_batches(rows, per_speaker=25)
    assert [b.speaker for b in bs] == ["heavy", "scout", "medic", "mann_brothers"] and all(len(b.ids) == 25 for b in bs)
    assert bs[0].id == "pilot-heavy" and bs[0].ids[0] == "HE-0000" and bs[0].ids == tuple(sorted(bs[0].ids))
    assert bs[0].ids[-1] > "HE-0150"                                  # spread over the whole speaker, not the first 25 lines


def test_pilot_batches_fall_back_to_the_busiest_speakers():
    bs = v3_main.pilot_batches(_rows("pyro", 80) + _rows("spy", 60), per_speaker=10)
    assert [b.speaker for b in bs] == ["pyro", "spy"]


def test_pilot_metrics_from_batch_files(tmp_path):
    wd = tmp_path / "batches" / "pilot-heavy"
    wd.mkdir(parents=True)
    (wd / "gate.json").write_text(json.dumps({
        "L1~A": {"verdict": "ok", "wer": 0.0}, "L1~B": {"verdict": "bad", "wer": 0.9}, "L1~C": {"verdict": "silent", "wer": 1.0},
        "L2~A": {"verdict": "bad", "wer": 0.9}, "L2~B": {"verdict": "bad", "wer": 0.8}}))
    (wd / "tts.json").write_text(json.dumps({"L2~B": {"ok": False, "error": "CUDA out of memory"}, "L1~A": {"ok": True, "error": ""}}))
    m = v3_main.pilot_metrics(tmp_path, ["pilot-heavy"], elapsed_s=50.0)
    assert m["takes"] == 5 and m["take_s"] == 10.0 and m["oom"] == 1
    assert m["silent_share"] == 0.2 and m["lines_ok_share"] == 0.5


def test_load_reviews_reads_per_speaker_tables(tmp_path):
    (tmp_path / "heavy.tsv").write_text("id\ttext_a\talt1\talt2\talt3\tcheck\nH-1\tA\tb\t\t\tOK\nH-2\tC\t\t\t\tCHECK\n", encoding="utf-8")
    got = v3_main.load_reviews(tmp_path)
    assert got["H-1"] == {"text_a": "A", "alts": ["b"], "check": "OK"} and got["H-2"]["alts"] == []
