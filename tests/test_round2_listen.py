import random

from run.round2_listen import pick_clips


def _rec(speaker, round_no=31, takes=True):
    return {"speaker": speaker, "round": round_no, "takes": [{"label": "A", "wav": "x.wav"}] if takes else []}


def test_picks_only_round2_clips_with_takes_per_speaker():
    cands = {f"H-{i}": _rec("heavy") for i in range(10)}
    cands.update({"M-1": _rec("medic"), "M-2": _rec("medic", round_no=30), "M-3": _rec("medic", takes=False)})
    got = pick_clips(cands, 5, random.Random(1))
    assert list(got) == ["heavy", "medic"]
    assert len(got["heavy"]) == 5 and len(set(got["heavy"])) == 5
    assert got["medic"] == ["M-1"]


def test_speaker_filter_and_fixed_seed_is_reproducible():
    cands = {f"H-{i}": _rec("heavy") for i in range(20)}
    cands["M-1"] = _rec("medic")
    a = pick_clips(cands, 3, random.Random(7), only="heavy")
    b = pick_clips(cands, 3, random.Random(7), only="heavy")
    assert a == b and list(a) == ["heavy"]
