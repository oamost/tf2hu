import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import run.pron_check as pc  # noqa: E402


def row(id_, ref, hyp, wer="1.0"):
    return {"id": id_, "ref_text": ref, "hyp_text": hyp, "wer": wer, "verdict": "bad", "path": "x"}


def test_hu_asr_acceptance_is_noise():
    klass, reason, _ = pc.decide(row("A", "nép fogát", "népfogát"), "nép fogát", set())
    assert klass == "noise_ok" and reason == "hu_asr_accepts"


def test_distorted_word_goes_to_f5_unless_the_clip_was_gap_cut():
    r = row("B", "a gepagyus egy kem", "a gepa jus egy kem")
    assert pc.decide(r, "a gepa jus egy kem", set())[0] == "pronunciation"
    klass, reason, _ = pc.decide(r, "a gepa jus egy kem", {"B"})
    assert (klass, reason) == ("retake_other", "gap_clip")


def test_other_failures_are_retaken():
    assert pc.decide(row("C", "hopp", ""), "", set())[:2] == ("retake_other", "empty")


def test_run_speaker_writes_lists(tmp_path, monkeypatch):
    from common import paths
    monkeypatch.setattr(paths, "STATE", tmp_path / "state")
    (paths.STATE / "tts_verify").mkdir(parents=True)
    wav = tmp_path / "a.wav"
    wav.write_bytes(b"RIFF")
    header = "id\tpath\tref_text\thyp_text\twer\tmetric\tverdict\tattempt\tlimit\tswapped\n"
    (paths.STATE / "tts_verify" / "heavy.tsv").write_text(
        header + f"H-1\t{wav}\ta gepagyus egy kem\ta gepa jus egy kem\t0.5\twer\tbad\t0\t\t0\n"
                 f"H-2\t{wav}\thopp\t\t1.0\tcer\tbad\t0\t\t0\n", encoding="utf-8")
    report = pc.run_speaker("heavy", lambda clips: ["a gepa jus egy kem", ""])
    assert report["pronunciation"] == 1 and report["retake"] == 1
    out = paths.STATE / "pron_check"
    assert (out / "heavy.f5.txt").read_text().split() == ["H-1"]
    assert (out / "heavy.retake.txt").read_text().split() == ["H-2"]


def test_scan_finds_hidden_errors_among_passing_clips(tmp_path, monkeypatch):
    from common import paths
    monkeypatch.setattr(paths, "STATE", tmp_path / "state")
    (paths.STATE / "tts_verify").mkdir(parents=True)
    wav = tmp_path / "a.wav"
    wav.write_bytes(b"RIFF")
    header = "id\tpath\tref_text\thyp_text\twer\tmetric\tverdict\tattempt\tlimit\tswapped\n"
    (paths.STATE / "tts_verify" / "heavy.tsv").write_text(
        header + f"H-1\t{wav}\ta siker kulcsa\ta sziker kulcsa\t0.33\twer\tok\t0\t\t0\n"      # hidden distortion
                 f"H-2\t{wav}\ta siker kulcsa\ta siker kulcsa\t0.0\twer\tok\t0\t\t0\n"       # heard exactly: skipped
                 f"H-3\t{wav}\ta siker kulcsa\ta sziker kulcsa\t0.33\twer\tok\t0\t\t0\n",    # only generic hears it
        encoding="utf-8")
    seen = []

    def fake_hu(clips):
        seen.append(len(clips))
        return ["a sziker kulcsa", "a siker kulcsa"]     # H-1 confirmed, H-3 not

    report = pc.scan_speaker("heavy", fake_hu)
    assert seen == [2]                                    # H-2 was never sent to the second ASR
    assert report["pronunciation"] == 1
    assert (paths.STATE / "pron_check" / "heavy.f5scan.txt").read_text().split() == ["H-1"]
