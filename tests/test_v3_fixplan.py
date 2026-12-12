"""Tests for run.v3_fixplan: the frozen batch plan and the fix batches that run before it (no GPU)."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

from run import v3_fixplan as fp  # noqa: E402
from run.v3_plan import Batch  # noqa: E402


def rows(speaker: str, n: int) -> list[dict]:
    return [{"speaker": speaker, "path": f"sound/vo/{speaker}_{i:03d}.mp3", "id": f"{speaker[:5].upper()}-{i:04d}",
             "category": "speech", "rule": "tts"} for i in range(n)]


def test_load_or_freeze_writes_once_and_stays_frozen(tmp_path):
    plan = tmp_path / "plan.json"
    first = fp.load_or_freeze(rows("medic", 40), plan, size=32)
    assert [b.id for b in first] == ["medic-000", "medic-001"]
    assert plan.is_file()
    # a changed line table must NOT reshuffle the frozen plan
    second = fp.load_or_freeze(rows("medic", 10), plan, size=32)
    assert [b.id for b in second] == ["medic-000", "medic-001"]
    assert second[0].ids == first[0].ids


def test_add_fix_batches_prepends_and_refuses_duplicates(tmp_path):
    plan = tmp_path / "plan.json"
    fp.load_or_freeze(rows("medic", 40), plan, size=32)
    fix = Batch("fix-medic-000", "medic", ("MEDIC-0001", "MEDIC-0002"))
    fp.add_fix_batches(plan, [fix])
    batches = fp.load(plan)
    assert batches[0] == fix and batches[1].id == "medic-000"
    with pytest.raises(ValueError):
        fp.add_fix_batches(plan, [fix])              # the same id twice


def test_plan_round_trip_keeps_ids_in_order(tmp_path):
    plan = tmp_path / "plan.json"
    fp.load_or_freeze(rows("heavy", 3), plan, size=2)
    b = fp.load(plan)
    assert [x.id for x in b] == ["heavy-000", "heavy-001"]
    assert b[0].ids == ("HEAVY-0000", "HEAVY-0001")     # order is part of the contract


def test_drift_reports_a_done_batch_whose_ids_changed(tmp_path):
    root = tmp_path / "v3"
    plan = tmp_path / "plan.json"
    batches = fp.load_or_freeze(rows("medic", 40), plan, size=32)
    done = root / "batches" / batches[0].id
    done.mkdir(parents=True)
    (done / "ready.done").write_text("")
    (done / "ids.txt").write_text("\n".join(batches[0].ids) + "\n")
    assert fp.drift(batches, root) == []
    (done / "ids.txt").write_text("MEDIC-9999\n")
    problems = fp.drift(batches, root)
    assert len(problems) == 1 and "medic-000" in problems[0]


def test_drift_ignores_unfinished_batches(tmp_path):
    root = tmp_path / "v3"
    batches = fp.load_or_freeze(rows("medic", 40), tmp_path / "plan.json", size=32)
    (root / "batches" / batches[0].id).mkdir(parents=True)      # no ready.done, no ids.txt
    assert fp.drift(batches, root) == []


def test_missing_plan_file_is_reported_not_invented(tmp_path):
    with pytest.raises(FileNotFoundError):
        fp.load(tmp_path / "nope.json")
