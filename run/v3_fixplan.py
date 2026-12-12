"""The frozen batch plan of pipeline v3, plus the fix batches that run before it.

``run.v3_plan.batches(rows)`` derives the batches from ``state/lines.tsv`` every time.  That
is wrong once audio exists: the owner review reassigns rows (the Bombinomicon fix, the
two-voice Mann Brothers fix) and a re-derivation would silently reshuffle the ids of
already-finished batches, whose ``ready.done`` marker would then cover different lines.

So the plan is frozen: ``load_or_freeze`` writes ``state/v3/plan.json`` once (the same
``v3_plan.batches`` output the finished batches were planned with), ``add_fix_batches``
prepends extra batches (the 72+28 fixes) and ``drift`` refuses to continue when a
finished batch's ``ids.txt`` no longer matches the frozen plan.
"""

from __future__ import annotations

import json
from pathlib import Path

from run.v3_chain import batch_dir
from run.v3_plan import Batch, batches as derive

SCHEMA = "v3-plan-1"


def _to_batch(entry: dict) -> Batch:
    return Batch(id=entry["id"], speaker=entry["speaker"], ids=tuple(entry["ids"]))


def load(path: Path) -> list[Batch]:
    """The frozen plan; a missing file is an error (freeze it first, never invent a plan)."""
    path = Path(path)
    if not path.is_file():
        raise FileNotFoundError(f"the frozen plan does not exist: {path}")
    data = json.loads(path.read_text(encoding="utf-8"))
    if data.get("schema") != SCHEMA:
        raise ValueError(f"{path}: unknown plan schema {data.get('schema')!r}")
    return [_to_batch(e) for e in data["batches"]]


def save(path: Path, plan: list[Batch]) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    data = {"schema": SCHEMA,
            "batches": [{"id": b.id, "speaker": b.speaker, "ids": list(b.ids)} for b in plan]}
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(data, indent=1) + "\n", encoding="utf-8")
    tmp.replace(path)


def load_or_freeze(rows: list[dict], path: Path, size: int = 32) -> list[Batch]:
    """The frozen plan; derived from ``rows`` and written only when the file does not exist yet."""
    path = Path(path)
    if path.is_file():
        return load(path)
    plan = derive(rows, size=size)
    save(path, plan)
    return plan


def add_fix_batches(path: Path, fixes: list[Batch]) -> list[Batch]:
    """Prepend the fix batches to the frozen plan; an id that already exists is an error."""
    path = Path(path)
    plan = load(path)
    known = {b.id for b in plan}
    for batch in fixes:
        if batch.id in known:
            raise ValueError(f"the plan already has the batch {batch.id}")
        known.add(batch.id)
    merged = list(fixes) + plan
    save(path, merged)
    return merged


def drift(plan: list[Batch], root: Path) -> list[str]:
    """Problems where a finished batch no longer covers the ids the frozen plan assigned to it."""
    out: list[str] = []
    for batch in plan:
        wd = batch_dir(batch, Path(root))
        if not (wd / "ready.done").is_file():
            continue
        ids_file = wd / "ids.txt"
        if not ids_file.is_file():
            continue                      # batches older than the ids.txt guard cannot be verified
        on_disk = [line.strip() for line in ids_file.read_text(encoding="utf-8").splitlines() if line.strip()]
        if on_disk != list(batch.ids):
            out.append(f"{batch.id}: the frozen ids differ from the finished batch's ids.txt "
                       f"({len(on_disk)} on disk, {len(batch.ids)} planned)")
    return out
