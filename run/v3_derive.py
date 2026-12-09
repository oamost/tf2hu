"""Pipeline v3 phase 3: MvM robot lines derived from the owner's ACCEPTED normal takes (no Drama 3, no gate).

An MvM line whose words equal a normal line of the same speaker (``run.v3_plan.mvm_sources``: 73 % of the MvM lines) is not synthesised.
After the owner finished the review of the normal speech (``./v3.sh derive``, his order), the take he accepted on the normal line
(dashboard tag ``változat:X``) is linked as the raw take of the MvM line and goes through the usual RVC (the speaker's robot model, chosen by
the ``/mvm/`` path in pipeline.rvc_batch) -> isolator -> mastering (the MvM clip's own length and loudness) -> measure -> ready steps of the
batch chain.  The Whisper verdict is inherited from the normal take.  The derived lines appear on the dashboard as already approved
(tags ``változat:X`` + ``automatikus``); a line the owner already judged is never overwritten.  Batch ids: ``<speaker>-mvmdup-NNN``.
"""
from __future__ import annotations

import collections
import json
import os
from pathlib import Path

from run import v3_chain, v3_steps
from run.tts_batch import row_key
from run.v3_derive_db import accepted_choices, owner_decided, write_auto_approvals
from run.v3_plan import BATCH_SIZE, Batch, batches as planned_batches, mvm_sources, select_rows


def plan(rows: list[dict], choices: dict[str, str], decided: set[str], size: int = BATCH_SIZE) -> dict:
    """{"picks": {mvm_id: (normal_id, label)}, "skipped": {mvm_id: reason}, "batches": [Batch]} for the MvM lines with a normal twin."""
    speaker = {row_key(r): r["speaker"] for r in select_rows(rows)}
    picks: dict[str, tuple[str, str]] = {}
    skipped: dict[str, str] = {}
    for mvm_id, sources in sorted(mvm_sources(rows).items()):
        if mvm_id in decided:
            skipped[mvm_id] = "already judged by the owner"
            continue
        source = next((s for s in sources if s in choices), None)
        if source is None:
            skipped[mvm_id] = "no accepted normal source"
            continue
        picks[mvm_id] = (source, choices[source])
    by_speaker: dict[str, list[str]] = collections.defaultdict(list)
    for mvm_id in picks:
        by_speaker[speaker[mvm_id]].append(mvm_id)
    batches = []
    for sp in sorted(by_speaker):
        ids = sorted(by_speaker[sp])
        for n, start in enumerate(range(0, len(ids), size)):
            batches.append(Batch(f"{sp}-mvmdup-{n:03d}", sp, tuple(ids[start:start + size])))
    return {"picks": picks, "skipped": skipped, "batches": batches}


def _prepare(ctx: v3_steps.Ctx, picks: dict, source_batch: dict[str, str]):
    """Replaces the tts step: link the accepted raw take under the MvM line's name and inherit the gate verdict and text."""
    def run(batch: Batch, wd: Path) -> None:
        gates, texts, derived, missing, cache = {}, {}, {}, {}, {}
        for mid in batch.ids:
            if mid not in picks:
                continue
            nid, label = picks[mid]
            sb = source_batch.get(nid, "")
            if sb not in cache:
                swd = ctx.root / "batches" / sb
                cache[sb] = (v3_steps._wd_json(swd, "gate.json"), v3_steps._wd_json(swd, "texts.json"))
            entry = cache[sb][0].get(f"{nid}~{label}")
            src = ctx.dir("raw", label) / batch.speaker / v3_steps._rel(ctx, nid)
            if not entry or entry.get("verdict") not in ("ok", "bad") or not src.is_file():
                missing[mid] = f"source take {nid}~{label} missing"
                continue
            dst = ctx.dir("raw", label) / batch.speaker / v3_steps._rel(ctx, mid)
            dst.parent.mkdir(parents=True, exist_ok=True)
            if dst.is_symlink() or dst.exists():
                dst.unlink()
            os.symlink(src.resolve(), dst)
            gates[f"{mid}~{label}"] = dict(entry)
            texts[f"{mid}~{label}"] = cache[sb][1].get(f"{nid}~{label}", "")
            derived[mid] = {"source": nid, "label": label}
        v3_steps._write(wd, "gate.json", gates)
        v3_steps._write(wd, "texts.json", texts)
        v3_steps._write(wd, "derived.json", derived)
        v3_steps._write(wd, "missing.json", missing)
    return run


def _finish(ctx: v3_steps.Ctx, wd: Path, db_path: Path) -> int:
    """After the batch is ready: mark the derived entries (installed take, solved, auto) and approve the lines on the dashboard."""
    derived = v3_steps._wd_json(wd, "derived.json")
    entries = v3_steps._wd_json(wd, "entries.json")
    target = ctx.candidates_json
    items = []
    if target and target.is_file():
        data = json.loads(target.read_text(encoding="utf-8"))
        for mid, d in derived.items():
            if mid in data and mid in entries:
                data[mid].update(installed=d["label"], unsolved=False, auto=True)
                items.append({"clip_id": mid, "speaker": data[mid]["speaker"], "label": d["label"], "source_id": d["source"]})
        tmp = target.with_name(target.name + ".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
        os.replace(tmp, target)
    return write_auto_approvals(db_path, items)


def run_derive(ctx: v3_steps.Ctx, rows: list[dict], db_path: Path, size: int = BATCH_SIZE, stop=lambda: False) -> dict:
    """Plan from the owner's verdicts and run every derive batch (resumable; a finished batch is not redone)."""
    twins = mvm_sources(rows)
    pl = plan(rows, accepted_choices(db_path), owner_decided(db_path, set(twins)), size)
    source_batch = {i: b.id for b in planned_batches(rows, size) for i in b.ids}
    steps = dict(v3_steps.make_steps(ctx))
    steps["tts"] = _prepare(ctx, pl["picks"], source_batch)
    steps["gate"] = lambda batch, wd: None                       # the verdict is inherited from the normal take
    derived, failed, missing = 0, [], {}
    for batch in pl["batches"]:
        if stop():
            break
        wd = v3_chain.batch_dir(batch, ctx.root)
        try:
            if not v3_chain.is_ready(batch, ctx.root):
                v3_chain.run_batch(batch, ctx.root, steps)
            _finish(ctx, wd, db_path)               # idempotent: also after a crash between ready.done and the approvals
        except Exception:                           # one bad batch must not stop the phase (its marker keeps the traceback)
            failed.append(batch.id)
            continue
        derived += len(v3_steps._wd_json(wd, "derived.json"))
        missing.update(v3_steps._wd_json(wd, "missing.json"))
    return {"derived": derived, "skipped": pl["skipped"], "missing": missing, "failed": failed, "batches": [b.id for b in pl["batches"]]}
