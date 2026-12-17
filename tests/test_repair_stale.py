"""run.repair_plan stale-text detection / rebatch and repair_main pending/prepare (hermetic)."""

from __future__ import annotations

import json
import sqlite3
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

from run import repair_main as rm  # noqa: E402
from run import repair_plan as rp  # noqa: E402
from run.v3_plan import Batch  # noqa: E402

TEN = [f"Szöveg {n}." for n in "abcdefghij"]


def authored(cid="E-1", variant0="Szöveg a.", tags1=("[happy]",), tags2=("[excited]",)):
    return {"id": cid, "variants": [variant0] + TEN[1:], "tags1": list(tags1), "tags2": list(tags2), "kind": "dup", "note": "x"}


def env_for(tmp_path) -> rm.Env:
    db = tmp_path / "review.db"
    with sqlite3.connect(db) as c:
        c.execute("CREATE TABLE verdicts(clip_id TEXT PRIMARY KEY)")
    cand = tmp_path / "candidates.json"
    cand.write_text("{}", encoding="utf-8")
    (tmp_path / "v3" / "eq").mkdir(parents=True)
    return rm.Env(rstate=tmp_path / "r1", active_dir=tmp_path, root=tmp_path / "v3r1", v3_root=tmp_path / "v3", v3_mk=tmp_path / "mk",
                  db=db, candidates=cand, authored_dir=tmp_path / "auth")


LINES = {f"E-{n}": {"id": f"E-{n}", "speaker": "engineer", "path": "sound/vo/e.mp3"} for n in range(1, 5)}
LINES["S-1"] = {"id": "S-1", "speaker": "scout", "path": "sound/vo/s.mp3"}
LINES["E-9"] = {"id": "E-9", "speaker": "engineer", "path": "sound/vo/mvm/e.mp3"}


def ready_batch(root: Path, batch: Batch, rows: dict[str, dict] | None, overrides: dict[str, str] | None = None, ready: bool = True) -> Path:
    d = root / "batches" / batch.id
    d.mkdir(parents=True, exist_ok=True)
    if ready:
        (d / "ready.done").write_text("")
    if rows is not None:
        texts = {f"{cid}~{lab}": t for cid, row in rows.items() for lab, t in rp.take_texts(row).items()}
        texts.update(overrides or {})
        (d / "texts.json").write_text(json.dumps(texts, ensure_ascii=False), encoding="utf-8")
    return d


def test_stale_clips_flags_a_changed_variant_in_a_ready_batch(tmp_path):
    root = tmp_path / "root"
    batch = Batch("r1-engineer-000", "engineer", ("E-1", "E-2"))
    ready_batch(root, batch, {"E-1": authored("E-1"), "E-2": authored("E-2")})
    current = {"E-1": authored("E-1"), "E-2": authored("E-2", variant0="Új szöveg a.")}
    assert rp.stale_clips([batch], root, current) == {"E-2": "r1-engineer-000"}
    assert rp.stale_clips([batch], root, current) == {"E-2": "r1-engineer-000"}      # pure


def test_stale_clips_ignores_tags_old_labels_and_non_authored_clips(tmp_path):
    root = tmp_path / "root"
    batch = Batch("r1-engineer-000", "engineer", ("E-1", "E-2"))
    ready_batch(root, batch, {"E-1": authored("E-1"), "E-2": authored("E-2")},
                {"E-1~U": "[sad] Régi szöveg.", "E-1~K": "[sad] Valami más."})
    # tags1 changed: norm() ignores tags, and only A-J are compared (K-T and U/V are not)
    assert rp.stale_clips([batch], root, {"E-1": authored("E-1", tags1=("[sad]",))}) == {}

    d = root / "batches" / batch.id
    texts = json.loads((d / "texts.json").read_text(encoding="utf-8"))
    del texts["E-1~A"]                                                              # a missing variant key disagrees
    (d / "texts.json").write_text(json.dumps(texts, ensure_ascii=False), encoding="utf-8")
    assert rp.stale_clips([batch], root, {"E-1": authored("E-1")}) == {"E-1": "r1-engineer-000"}


def test_stale_clips_skips_missing_texts_and_non_ready_batches(tmp_path):
    root = tmp_path / "root"
    no_ready = Batch("r1-engineer-000", "engineer", ("E-1",))
    ready_batch(root, no_ready, {"E-1": authored("E-1")}, ready=False)
    assert rp.stale_clips([no_ready], root, {"E-1": authored("E-1", variant0="Módosított szöveg.")}) == {}
    no_texts = Batch("r1-engineer-001", "engineer", ("E-2",))
    ready_batch(root, no_texts, None)
    assert rp.stale_clips([no_ready, no_texts], root, {"E-1": authored("E-1", variant0="Módosított szöveg."),
                                                       "E-2": authored("E-2", variant0="Módosított szöveg.")}) == {}
    other = Batch("r1-scout-000", "scout", ("S-1",))
    ready_batch(root, other, {"S-1": authored("S-1")})
    assert rp.stale_clips([other], root, {}) == {}                                  # only authored clips are checked


def test_stale_clips_clears_when_another_ready_batch_matches(tmp_path):
    root = tmp_path / "root"
    old = Batch("r1-engineer-000", "engineer", ("E-1",))
    new = Batch("r1-engineer-001", "engineer", ("E-1",))
    ready_batch(root, old, {"E-1": authored("E-1")})
    current = {"E-1": authored("E-1", variant0="Új szöveg a.")}
    assert rp.stale_clips([old], root, current) == {"E-1": "r1-engineer-000"}
    ready_batch(root, new, {"E-1": current["E-1"]})
    assert rp.stale_clips([old, new], root, current) == {}                          # the re-rendered batch matched
    assert rp.stale_clips([old, new], root, {"E-1": authored("E-1", variant0="Harmadik szöveg a.")}) == {"E-1": "r1-engineer-000"}


def test_rebatch_numbers_after_the_existing_plan_and_keeps_old_batches(tmp_path):
    plan = [Batch("r1-engineer-000", "engineer", ("E-1", "E-2")),
            Batch("r1-engineer-001", "engineer", ("E-3", "E-4")),
            Batch("r1-scout-000", "scout", ("S-1",)),
            Batch("r1-engineer-mvm-000", "engineer", ("E-9",))]
    fresh = rp.rebatch(plan, LINES, {"E-1", "E-3", "E-4", "S-1", "E-9"}, size=2)
    assert [(b.id, b.ids) for b in fresh] == [
        ("r1-engineer-002", ("E-1", "E-3")),
        ("r1-engineer-003", ("E-4",)),
        ("r1-scout-001", ("S-1",)),
        ("r1-engineer-mvm-001", ("E-9",)),
    ]
    assert plan[0].ids == ("E-1", "E-2")                                            # same clip id may stay in the old ready batch
    assert rp.rebatch(plan, LINES, set()) == []
    assert rp.rebatch(plan, LINES, {"UNKNOWN"}) == []


def test_prepare_rebatches_stale_ready_clips_idempotently(tmp_path):
    env = env_for(tmp_path)
    authored_e1 = authored("E-1")
    first = {"E-1": authored_e1, "E-2": authored("E-2")}
    assert rm.prepare(env, LINES, first)["batches"] == 1
    old = Batch("r1-engineer-000", "engineer", ("E-1", "E-2"))
    ready_batch(env.root, old, first)
    changed = {"E-1": authored_e1, "E-2": authored("E-2", variant0="Új szöveg a.")}

    out = rm.prepare(env, LINES, changed)
    assert out["batches"] == 2 and out["clips"] == 3
    plan = [b for b in _load_plan(env)]
    assert [(b.id, b.ids) for b in plan] == [("r1-engineer-000", ("E-1", "E-2")), ("r1-engineer-001", ("E-2",))]

    assert rm.prepare(env, LINES, changed)["batches"] == 2                          # new batch not ready: no duplicate added
    assert [b.id for b in _load_plan(env)] == ["r1-engineer-000", "r1-engineer-001"]

    new = Batch("r1-engineer-001", "engineer", ("E-2",))
    ready_batch(env.root, new, {"E-2": changed["E-2"]})
    assert rm.prepare(env, LINES, changed)["batches"] == 2                          # its texts match now: not stale
    assert [b.id for b in _load_plan(env)] == ["r1-engineer-000", "r1-engineer-001"]

    again = {"E-1": authored_e1, "E-2": authored("E-2", variant0="Harmadik szöveg a.")}
    assert rm.prepare(env, LINES, again)["batches"] == 3                            # edited again: a fresh batch
    assert [b.id for b in _load_plan(env)] == ["r1-engineer-000", "r1-engineer-001", "r1-engineer-002"]


def _load_plan(env: rm.Env):
    from run import v3_fixplan
    return v3_fixplan.load(env.rstate / "plan.json")


def test_pending_excludes_stale_clips_until_the_rebatch_is_ready(tmp_path):
    env = env_for(tmp_path)
    old = Batch("r1-engineer-000", "engineer", ("E-1", "E-2"))
    ready_batch(env.root, old, {"E-1": authored("E-1"), "E-2": authored("E-2")})
    current = {"E-1": authored("E-1"), "E-2": authored("E-2", variant0="Új szöveg a.")}
    plan = [old]
    assert rm.pending(env, plan, current, ["E-1", "E-9"]) == (1, 1)                 # E-2 is stale, E-9 has no authored text

    new = Batch("r1-engineer-001", "engineer", ("E-2",))
    plan = [old, new]
    assert rm.pending(env, plan, current, ["E-1", "E-9"]) == (1, 1)
    ready_batch(env.root, new, {"E-2": current["E-2"]})
    assert rm.pending(env, plan, current, ["E-1", "E-9"]) == (0, 1)
