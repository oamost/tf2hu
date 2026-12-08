"""Hermetic tests of the pure parts of run.drama3_ab (no GPU, no engine, no real state)."""

from __future__ import annotations

from pipeline.synthesis_request import Request, Sampling
from run import drama3_ab as ab


def _cands(n_round2=20):
    data = {f"A-{i:03d}": {"round": 31, "speaker": "heavy", "takes": [1]} for i in range(n_round2)}
    data["OLD-1"] = {"round": 30, "speaker": "heavy", "takes": [1]}
    data["EMPTY"] = {"round": 31, "speaker": "heavy", "takes": []}
    data["MED-1"] = {"round": 31, "speaker": "medic", "takes": [1]}
    return data


def test_pick_ids_only_round2_with_takes_and_reproducible():
    first = ab.pick_ids(_cands(), 5, 7)
    assert first == ab.pick_ids(_cands(), 5, 7)
    assert len(first) == 5 and "OLD-1" not in first and "EMPTY" not in first
    assert first == sorted(first)


def test_pick_ids_speaker_filter_and_short_pool():
    assert ab.pick_ids(_cands(), 99, 1, speakers={"medic"}) == ["MED-1"]
    assert len(ab.pick_ids(_cands(3), 10, 1)) == 4   # 3 heavy + 1 medic, capped at the pool size


def test_duration_ratio_handles_unknowns():
    assert ab.duration_ratio(3.0, 2.0) == 1.5
    assert ab.duration_ratio(0, 2.0) is None
    assert ab.duration_ratio(3.0, 0) is None


def test_summarise_counts_and_distribution():
    rows = [{"ok": 1, "ratio": "1.0"}, {"ok": 1, "ratio": "1.4"}, {"ok": 1, "ratio": "1.6"}, {"ok": 0, "ratio": ""}]
    s = ab.summarise(rows)
    assert (s["clips"], s["ok"], s["failed"]) == (4, 3, 1)
    assert s["median_ratio"] == 1.4
    assert abs(s["share_over_1_2"] - 2 / 3) < 1e-9 and abs(s["share_over_1_5"] - 1 / 3) < 1e-9


def test_summarise_with_no_successes_is_safe():
    s = ab.summarise([{"ok": 0, "ratio": ""}])
    assert s["ok"] == 0 and s["median_ratio"] is None and s["share_over_1_2"] is None


def test_paired_delta_uses_shared_ids_only():
    out = ab.paired_delta({"a": 2.0, "b": 3.0, "c": 5.0}, {"a": 4.0, "b": 3.0, "z": 1.0})
    assert out["paired"] == 2 and out["median_vs_baseline"] == 0.75 and out["shorter_share"] == 0.5
    assert ab.paired_delta({}, {"a": 1.0})["median_vs_baseline"] is None


def test_with_top_k_changes_only_top_k():
    request = Request(line_id="X", text="szia", output_path="o.wav", sampling=Sampling(seed=5, top_p=0.8))
    changed = ab.with_top_k(request, 4097)
    assert changed.sampling.top_k == 4097
    assert (changed.sampling.seed, changed.sampling.top_p, changed.sampling.temperature) == (5, 0.8, 1.0)
    assert ab.with_top_k(request, None) is request
    assert request.sampling.top_k == 30


def test_seed_namespace_is_not_a_production_attempt():
    from run import tts_batch
    assert ab.ATTEMPT >= 900
    assert tts_batch.seed_for("X-1", ab.ATTEMPT) != tts_batch.seed_for("X-1", 151)
