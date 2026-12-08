"""Pipeline v3 take gate: scoring of raw takes with injected ASR and audio probe (no GPU, no model)."""
from run import v3_gate


def _take(i, text="hol van a doki"):
    return {"take_id": f"L-1~{i}", "path": f"/x/{i}.wav", "text": text}


def test_good_bad_and_silent_takes():
    takes = [_take("A"), _take("B"), _take("C")]
    heard = {"/x/A.wav": "hol van a doki", "/x/B.wav": "tök más szöveg egészen"}
    probe = lambda p: (1.2, 0.05) if not p.endswith("C.wav") else (0.05, 0.0)   # noqa: E731
    seen = []
    def transcribe(paths):
        seen.extend(paths)
        return [heard[p] for p in paths]
    got = v3_gate.score_takes(takes, transcribe, probe)
    assert got["L-1~A"]["verdict"] == "ok" and got["L-1~B"]["verdict"] == "bad"
    assert got["L-1~C"]["verdict"] == "silent" and "/x/C.wav" not in seen        # silent takes cost no ASR
    assert got["L-1~A"]["hyp"] == "hol van a doki" and got["L-1~A"]["duration_s"] == 1.2


def test_tags_in_the_reference_are_ignored():
    got = v3_gate.score_takes([_take("A", "[angry] hol van a doki")], lambda ps: ["hol van a doki"], lambda p: (1.0, 0.05))
    assert got["L-1~A"]["verdict"] == "ok"


def test_line_summary_picks_passing_takes_in_error_order():
    scored = {"L-1~A": {"verdict": "bad", "wer": 0.9}, "L-1~B": {"verdict": "ok", "wer": 0.1},
              "L-1~C": {"verdict": "ok", "wer": 0.0}, "L-1~D": {"verdict": "silent", "wer": 1.0}}
    s = v3_gate.line_summary("L-1", scored)
    assert s["passing"] == ["C", "B"] and s["solved"] and s["labels"] == ["A", "B", "C", "D"]
    assert not v3_gate.line_summary("L-2", {"L-2~A": {"verdict": "bad", "wer": 0.9}})["solved"]


def test_literal_listener_transcript_is_stored_when_given():
    got = v3_gate.score_takes([_take("A")], lambda ps: ["hol van a doki"], lambda p: (1.0, 0.05), literal=lambda ps: ["hol van a toki"])
    assert got["L-1~A"]["lit"] == "hol van a toki" and got["L-1~A"]["verdict"] == "ok"
