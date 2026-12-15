"""run.finalize_v3.resolve: clips of an active repair round are found in the round's root (hermetic)."""

from __future__ import annotations

import json
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

from run import finalize_v3, repair_roots  # noqa: E402


def _entries(root: Path, batch: str, data: dict) -> None:
    d = root / "batches" / batch
    d.mkdir(parents=True)
    (d / "entries.json").write_text(json.dumps(data), encoding="utf-8")


def test_repaired_clips_resolve_to_the_round_root_and_label(tmp_path):
    v3, r1, state = tmp_path / "v3", tmp_path / "v3r1", tmp_path / "repair"
    _entries(v3, "b0", {"E-1": {"installed": "C"}, "E-2": {"installed": "D"}})
    _entries(r1, "r1-0", {"E-1": {"installed": "Q"}})
    repair_roots.mark_ready(state, "r1", r1, ["E-1"])
    installed, root_of = finalize_v3.resolve(v3, state)
    assert installed == {"E-1": "Q", "E-2": "D"} and root_of("E-1") == r1 and root_of("E-2") == v3
    repair_roots.deactivate(state, "r1")
    installed, root_of = finalize_v3.resolve(v3, state)
    assert installed["E-1"] == "C" and root_of("E-1") == v3


def test_no_repair_dir_means_plain_v3(tmp_path):
    _entries(tmp_path / "v3", "b0", {"E-1": {"installed": "C"}})
    installed, root_of = finalize_v3.resolve(tmp_path / "v3")
    assert installed == {"E-1": "C"} and root_of("E-1") == tmp_path / "v3"
