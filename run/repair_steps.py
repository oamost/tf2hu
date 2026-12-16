"""Repair round batch steps: the v3 steps (tts -> gate -> rvc -> iso -> master -> measure -> ready) with 22 takes per line (A-V).

Everything label-agnostic is reused from run.v3_steps (gate, RVC, isolator, mastering); what differs:
  * tts: the 22 take texts come from the authored file (run.repair_plan.merge_rows; U/V = the old text re-rendered two ways), no swap table;
  * gate: a take in which the same sentence/phrase is spoken twice (run.repair_dupcheck) gets the verdict ``dup``: no RVC, never shown;
  * measure: the entries carry ``repair`` = the round id and list the takes in label order;
  * ready: the batch's old dashboard entries / rejects / verdicts are recorded (run.repair_rollback), then the new entries replace the old
    ones in candidates.json, the clips lose their rejection (grey, "not heard") and are registered as repaired (run.repair_roots).
The v3 chain (run.v3_chain.run_all) drives it unchanged, with ``root`` = the round's own data root (e.g. $DATA/v3r1).
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from run import repair_dupcheck, repair_plan, repair_roots, repair_rollback, v3_steps
from run.v3_plan import Batch

TAKES = [(lab, f"text_{lab}") for lab in repair_plan.LABELS]


@dataclass
class RepairCtx:
    ctx: v3_steps.Ctx                 # root = the round's data root; rows = merged rows (text_A..text_T)
    round_id: str = "r1"
    state_dir: Path = Path(".")       # $STATE/repair (active.json)
    store: Path = Path(".")           # rollback.json of the round
    staged: Path | None = None        # staged round (U1): the new takes go to this candidates file ONLY; finals, verdicts, rejects and candidates.json stay untouched


def step_tts(rc: RepairCtx):
    def run(batch: Batch, wd: Path) -> None:
        v3_steps._synthesize(rc.ctx, batch, wd, TAKES, list(batch.ids))
        done = v3_steps._wd_json(wd, "tts.json")
        v3_steps._require(sum(1 for v in done.values() if v.get("ok")) / max(1, len(done)), "audio from Drama 3")
    return run


def step_gate(rc: RepairCtx):
    inner = v3_steps.step_gate(rc.ctx)

    def run(batch: Batch, wd: Path) -> None:
        inner(batch, wd)
        scored, texts = v3_steps._wd_json(wd, "gate.json"), v3_steps._wd_json(wd, "texts.json")
        changed = 0
        for key, v in scored.items():
            if v.get("verdict") not in ("ok", "bad"):
                continue
            try:
                original = float(rc.ctx.rows[key.split("~", 1)[0]].get("original_duration_sec") or 0.0)
            except (KeyError, ValueError):
                original = 0.0
            why = repair_dupcheck.repeated(texts.get(key, ""), v.get("hyp", ""), float(v.get("duration_s") or 0.0), original)
            if why:
                scored[key] = {**v, "verdict": "dup", "dup": why}
                changed += 1
        if changed:
            v3_steps._write(wd, "gate.json", scored)
            print(f"{batch.id}: {changed} takes with a repeated sentence set aside")
    return run


def step_measure(rc: RepairCtx):
    inner = v3_steps.step_measure(rc.ctx)

    def run(batch: Batch, wd: Path) -> None:
        inner(batch, wd)
        entries = v3_steps._wd_json(wd, "entries.json")
        for e in entries.values():
            e["repair"] = rc.round_id
            e["takes"] = sorted(e["takes"], key=lambda t: t["label"])
        v3_steps._write(wd, "entries.json", entries)
    return run


def step_ready(rc: RepairCtx):
    ctx = rc.ctx

    def run(batch: Batch, wd: Path) -> None:
        entries = v3_steps._wd_json(wd, "entries.json")
        ids = sorted(entries)
        if rc.staged is not None:
            data = json.loads(rc.staged.read_text(encoding="utf-8")) if rc.staged.is_file() else {}
            data.update({i: {**e, "staged": True} for i, e in entries.items()})
            rc.staged.parent.mkdir(parents=True, exist_ok=True)
            tmp = rc.staged.with_name(rc.staged.name + ".tmp")
            tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
            os.replace(tmp, rc.staged)
            repair_roots.mark_ready(rc.state_dir, rc.round_id, ctx.root, ids, active=False)
            print(f"{batch.id}: {len(ids)} clips staged (nothing replaced)")
            return
        target = ctx.candidates_json
        if target is not None and ctx.review_db is not None and ctx.review_db.is_file():
            repair_rollback.remember(rc.store, ctx.review_db, target, ids)         # the previous state, once per clip, BEFORE any change
        data = json.loads(target.read_text(encoding="utf-8")) if target and target.is_file() else {}
        data.update(entries)
        if target:
            target.parent.mkdir(parents=True, exist_ok=True)
            tmp = target.with_name(target.name + ".tmp")
            tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
            os.replace(tmp, target)
        n = repair_rollback.apply(ctx.review_db, ids) if ctx.review_db is not None and ctx.review_db.is_file() else {}
        repair_roots.mark_ready(rc.state_dir, rc.round_id, ctx.root, ids)
        print(f"{batch.id}: {len(ids)} clips replaced, review state cleared {n}")
    return run


def make_steps(rc: RepairCtx) -> dict[str, Callable[[Batch, Path], None]]:
    c = rc.ctx
    from run import repair_two_voice

    normal = {"tts": step_tts(rc), "gate": step_gate(rc), "rvc": v3_steps.step_rvc(c), "iso": v3_steps.step_iso(c)}

    def dispatch(name: str):
        plain = normal[name]
        split = getattr(repair_two_voice, f"step_{name}")(c)

        def run(batch: Batch, wd: Path) -> None:
            if repair_two_voice.is_two_voice(c, batch):
                split(batch, wd)
            else:
                plain(batch, wd)
        return run

    return {**{name: dispatch(name) for name in normal},
            "master": v3_steps.step_master(c), "measure": step_measure(rc), "ready": step_ready(rc)}
