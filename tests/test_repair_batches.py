"""run.repair_batches: the authoring batches (a duplicate group is always authored together)."""

from __future__ import annotations

import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

from run import repair_batches as rb  # noqa: E402


def rec(i, hu, dups=""):
    return {"id": i, "speaker": "engineer", "hu": hu, "dups": dups}


def test_groups_stay_together_and_come_first():
    recs = [rec("E-1", "a"), rec("E-2", "b", "E-4:rejected"), rec("E-3", "c"), rec("E-4", "b", "E-2:rejected"), rec("E-5", "d")]
    batches = rb.make_batches(recs, size=3)
    assert batches[0] == ["E-2", "E-4", "E-1"]          # the group first, then singles by id
    assert batches[1] == ["E-3", "E-5"]


def test_a_group_larger_than_the_batch_is_kept_whole():
    recs = [rec(f"E-{i}", "x", ";".join(f"E-{j}:rejected" for j in range(1, 6) if j != i)) for i in range(1, 6)]
    assert rb.make_batches(recs, size=3) == [["E-1", "E-2", "E-3", "E-4", "E-5"]]


def test_status_counts_authored_ids(tmp_path):
    d = tmp_path / "r1"
    d.mkdir()
    (d / "engineer.00.tsv").write_text("E-1\ta || b\t[x]\t[y]\tdup\tn\n", encoding="utf-8")
    assert rb.authored_ids(d) == {"E-1"}
