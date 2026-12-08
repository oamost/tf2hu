"""Tests for run.v3_tts (pipeline v3 task 5: five takes per line). No GPU, no engine.

A fake runner records the requests and can fail whole chunks; nothing here loads
Drama 3 or touches the real data tree.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

from run.tts_batch import output_path, seed_for  # noqa: E402
import run.v3_tts as v3tts  # noqa: E402

# A-E: five primary takes of the same reviewed text; F: one alternative-text take.
TAKES = [("A", "text_a"), ("B", "text_a"), ("C", "text_a"),
         ("D", "text_a"), ("E", "text_a"), ("F", "alt1")]


def row(name="X", **extra):
    base = {"id": f"X-{name}" if name != "X" else "X",
            "path": "sound/vo/clip1.mp3", "speaker": "heavy",
            "hungarian": "Alap szöveg.", "tts_text": "Alap szöveg.",
            "text_a": "Első átdolgozott változat.",
            "alt1": "Kukac lakott a kapuban.", "category": "speech",
            "rule": "tts", "english": ""}
    base.update(extra)
    return base


class FakeRunner:
    """Records every call; raises for any chunk containing a line id in ``fail_ids``."""

    def __init__(self, fail_ids=(), duration_ms=1500):
        self.fail_ids = set(fail_ids)
        self.duration_ms = duration_ms
        self.calls = []

    def __call__(self, requests, *, staging_dir, cpu_expert_layers=None, threads=4):
        self.calls.append([r.line_id for r in requests])
        if self.fail_ids & {r.line_id for r in requests}:
            raise RuntimeError("engine died")
        return {"items": [{"line_id": r.line_id, "output_path": r.output_path,
                           "audio_duration_ms": self.duration_ms} for r in requests]}


# ---------------------------------------------------------------------------
# plan_takes
# ---------------------------------------------------------------------------

def test_five_primary_takes_have_five_distinct_seeds(tmp_path):
    plans = v3tts.plan_takes([row()], "heavy", TAKES, tmp_path / "raw",
                             english={}, input_root=tmp_path)
    primary = [p for p in plans if p["label"] in ("A", "B", "C", "D", "E")]
    seeds = [p["request"].sampling.seed for p in primary]
    assert len(seeds) == 5
    assert len(set(seeds)) == 5
    for p in primary:
        assert p["request"].sampling.seed == seed_for(p["row"]["id"], 0)


def test_same_input_gives_identical_seeds(tmp_path):
    first = v3tts.plan_takes([row()], "heavy", TAKES, tmp_path / "raw",
                             english={}, input_root=tmp_path)
    again = v3tts.plan_takes([row()], "heavy", TAKES, tmp_path / "raw",
                             english={}, input_root=tmp_path)
    assert [p["request"].sampling.seed for p in first] == \
           [p["request"].sampling.seed for p in again]
    assert [(p["line_id"], p["label"]) for p in first] == \
           [(p["line_id"], p["label"]) for p in again]


def test_targets_land_under_the_label_dirs(tmp_path):
    raw = tmp_path / "raw"
    plans = v3tts.plan_takes([row()], "heavy", TAKES, raw,
                             english={}, input_root=tmp_path)
    assert len(plans) == len(TAKES)
    for p in plans:
        expected = output_path("heavy", "sound/vo/clip1.mp3", raw / p["label"])
        assert p["target"] == expected
        assert p["target"].is_relative_to(raw / p["label"] / "heavy")
        assert str(p["target"]).startswith(str(raw / p["label"]))


def test_line_id_and_label_keys(tmp_path):
    plans = v3tts.plan_takes([row()], "heavy", TAKES, tmp_path / "raw",
                             english={}, input_root=tmp_path)
    assert {(p["line_id"], p["label"]) for p in plans} == {("X", label) for label, _ in TAKES}
    for p in plans:
        assert p["row"]["id"] == f"X~{p['label']}"
        assert p["request"].line_id == f"X~{p['label']}"


def test_alt_takes_use_the_alt_text(tmp_path):
    plans = v3tts.plan_takes([row()], "heavy", TAKES, tmp_path / "raw",
                             english={}, input_root=tmp_path)
    by_label = {p["label"]: p for p in plans}
    assert by_label["F"]["row"]["tts_text"] == "Kukac lakott a kapuban."
    assert "kapuban" in by_label["F"]["request"].text
    assert "kapuban" not in by_label["A"]["request"].text


# ---------------------------------------------------------------------------
# synthesize
# ---------------------------------------------------------------------------

def test_one_runner_call_for_all_plans(tmp_path):
    plans = v3tts.plan_takes([row()], "heavy", TAKES, tmp_path / "raw",
                             english={}, input_root=tmp_path)
    runner = FakeRunner()
    results = v3tts.synthesize(plans, runner=runner, staging_dir=str(tmp_path / "staging"))
    assert len(runner.calls) == 1
    assert sorted(runner.calls[0]) == sorted(f"X~{label}" for label, _ in TAKES)
    assert len(results) == len(plans)
    for key, res in results.items():
        assert res["ok"] is True
        assert res["error"] == ""
        assert res["duration_s"] == pytest.approx(1.5)
        assert Path(res["path"]).name.endswith(".wav")


def test_bad_take_is_isolated_by_bisecting(tmp_path):
    plans = v3tts.plan_takes([row()], "heavy", TAKES, tmp_path / "raw",
                             english={}, input_root=tmp_path)
    runner = FakeRunner(fail_ids={"X~C"})
    results = v3tts.synthesize(plans, runner=runner, staging_dir=str(tmp_path / "staging"))
    assert len(results) == len(plans)
    assert results["X~C"]["ok"] is False
    assert results["X~C"]["error"]
    for key, res in results.items():
        if key != "X~C":
            assert res["ok"] is True, key
    # the failing chunk was bisected, the good ones still went through the runner
    assert any("X~C" in call for call in runner.calls)


def test_engine_missing_item_is_recorded_not_raised(tmp_path):
    plans = v3tts.plan_takes([row()], "heavy", TAKES[:1], tmp_path / "raw",
                             english={}, input_root=tmp_path)

    def empty_runner(requests, *, staging_dir, cpu_expert_layers=None, threads=4):
        return {"items": []}

    results = v3tts.synthesize(plans, runner=empty_runner,
                               staging_dir=str(tmp_path / "staging"))
    assert results["X~A"]["ok"] is False

def test_empty_plan_list_does_not_recurse(tmp_path):
    from run import v3_tts
    assert v3_tts.synthesize([], runner=lambda reqs, **kw: (_ for _ in ()).throw(RuntimeError("empty")), staging_dir=tmp_path) == {}


def test_engine_gets_the_24gb_expert_layer_setting_by_default(tmp_path):
    from pipeline import drama3_adapter
    from run import v3_tts
    seen = {}
    def runner(reqs, **kw):
        seen.update(kw)
        return {"items": []}
    v3_tts.synthesize([{"line_id": "L", "label": "A", "request": object(), "row": {"id": "L~A"}, "target": "/x.wav"}], runner=runner, staging_dir=tmp_path)
    assert seen["cpu_expert_layers"] == drama3_adapter.CPU_EXPERT_LAYERS_BF16_24GB
