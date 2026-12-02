"""Pure parts of run.emotion_meter (no model, no audio)."""
from run import emotion_meter as em


def test_compare_is_hu_minus_en_per_dimension():
    d = em.compare({"a": 0.8, "d": 0.7, "v": 0.5}, {"a": 0.5, "d": 0.7, "v": 0.6})
    assert round(d["d_a"], 3) == -0.3
    assert round(d["d_d"], 3) == 0.0
    assert round(d["d_v"], 3) == 0.1


def test_verdict_flags_flat_or_overacted_by_arousal_delta_only():
    assert em.verdict({"d_a": -0.20, "d_d": 0.0, "d_v": 0.0}) == "flat"
    assert em.verdict({"d_a": 0.25, "d_d": 0.0, "d_v": 0.0}) == "over"
    assert em.verdict({"d_a": -0.05, "d_d": -0.3, "d_v": 0.3}) == "ok"      # only arousal decides: dominance/valence drift is expected across languages


def test_verdict_is_calm_aware_a_quiet_original_is_not_flagged_flat():
    # the original itself is calm (arousal < 0.35): a lower Hungarian arousal is not a defect
    assert em.verdict({"d_a": -0.20, "d_d": 0.0, "d_v": 0.0}, en_arousal=0.30) == "ok"


def test_rank_orders_candidates_by_closeness_to_the_original_arousal_and_dominance():
    en = {"a": 0.8, "d": 0.7, "v": 0.5}
    cands = {"A": {"a": 0.3, "d": 0.4, "v": 0.5}, "B": {"a": 0.75, "d": 0.65, "v": 0.2}, "C": {"a": 0.6, "d": 0.7, "v": 0.5}}
    assert em.rank(en, cands) == ["B", "C", "A"]


def test_rank_ignores_valence():
    en = {"a": 0.5, "d": 0.5, "v": 0.9}
    cands = {"X": {"a": 0.5, "d": 0.5, "v": 0.1}, "Y": {"a": 0.6, "d": 0.5, "v": 0.9}}
    assert em.rank(en, cands) == ["X", "Y"]
