"""Pipeline v3 candidate ranking: passing takes first, then by error and duration fit; the owner decides, this is a suggestion."""
from run import v3_rank


def _g(verdict, wer, dur):
    return {"verdict": verdict, "wer": wer, "duration_s": dur}


def test_passing_takes_rank_before_failing_ones():
    scored = {"L~A": _g("bad", 0.1, 2.0), "L~B": _g("ok", 0.3, 2.0), "L~C": _g("silent", 1.0, 0.0)}
    r = v3_rank.rank_line("L", scored, original_s=2.0)
    assert [x["label"] for x in r] == ["B", "A", "C"] and r[0]["rank"] == 1 and r[0]["passes"] and not r[1]["passes"]


def test_equal_error_prefers_the_duration_closer_to_the_original():
    scored = {"L~A": _g("ok", 0.0, 3.0), "L~B": _g("ok", 0.0, 2.1), "L~C": _g("ok", 0.0, 1.0)}
    assert [x["label"] for x in v3_rank.rank_line("L", scored, original_s=2.0)] == ["B", "A", "C"]


def test_candidates_json_entry_is_installed_best_and_marks_unsolved():
    scored = {"L~A": _g("bad", 0.9, 2.0), "L~F": _g("bad", 0.7, 2.0)}
    entry = v3_rank.candidate_entry("L", "heavy", scored, 2.0, wavs={"A": "/a.wav", "F": "/f.wav"}, texts={"A": "x", "F": "y"})
    assert entry["installed"] == "F" and entry["unsolved"] is True
    assert [t["label"] for t in entry["takes"]] == ["A", "F"] and entry["takes"][1]["text"] == "y" and entry["takes"][1]["wav"] == "/f.wav"
