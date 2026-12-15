"""run.repair_roots: which clips live in a repair round (active.json), and where their takes are (hermetic)."""

from __future__ import annotations

import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

from run import repair_roots as rr  # noqa: E402


def test_nothing_is_repaired_without_a_file(tmp_path):
    assert rr.load(tmp_path) == {"rounds": {}}
    assert rr.root_for("E-1", tmp_path, Path("/v3")) == Path("/v3")


def test_mark_ready_registers_ids_and_root_for_resolves_them(tmp_path):
    rr.mark_ready(tmp_path, "r1", Path("/data/v3r1"), ["E-1", "E-2"])
    rr.mark_ready(tmp_path, "r1", Path("/data/v3r1"), ["E-2", "E-3"])               # idempotent, ids merge
    st = rr.load(tmp_path)["rounds"]["r1"]
    assert st["ids"] == ["E-1", "E-2", "E-3"] and st["active"] is True and st["root"] == "/data/v3r1"
    assert rr.root_for("E-3", tmp_path, Path("/v3")) == Path("/data/v3r1")
    assert rr.root_for("E-9", tmp_path, Path("/v3")) == Path("/v3")


def test_a_deactivated_round_resolves_to_the_default_root(tmp_path):
    rr.mark_ready(tmp_path, "r1", Path("/data/v3r1"), ["E-1"])
    rr.deactivate(tmp_path, "r1")
    assert rr.root_for("E-1", tmp_path, Path("/v3")) == Path("/v3")
    assert rr.ids_of(tmp_path, "r1") == ["E-1"]                                  # the ids stay known (rollback list)


def test_the_latest_active_round_wins(tmp_path):
    rr.mark_ready(tmp_path, "r1", Path("/d/v3r1"), ["E-1"])
    rr.mark_ready(tmp_path, "r2", Path("/d/v3r2"), ["E-1"])
    assert rr.root_for("E-1", tmp_path, Path("/v3")) == Path("/d/v3r2")
