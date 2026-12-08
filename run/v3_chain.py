"""Resumable batch state machine of the TF2 dub pipeline v3.

Every step of ``STEPS`` leaves a marker ``<step>.done`` inside the batch directory (written atomically
via a ``.tmp`` file + ``os.replace``), so a killed run simply resumes: finished steps are skipped and
the chain continues with the first step that has no marker.  A step that raises writes ``<step>.failed``
(with the traceback) instead, and a later successful run of that step removes the stale marker.
``run_all`` keeps going past a failing batch (it stays quarantined in ``failed``), retries failed
batches up to ``max_retries`` times, and stops between batches on a stop request or low free disk.
"""
from __future__ import annotations

import os
import shutil
import traceback
from collections.abc import Callable
from pathlib import Path

from run.v3_plan import Batch

STEPS = ("tts", "gate", "rvc", "iso", "master", "measure", "ready")

StepFn = Callable[[Batch, Path], None]


def batch_dir(batch: Batch, root: Path) -> Path:
    return root / "batches" / batch.id


def is_ready(batch: Batch, root: Path) -> bool:
    return (batch_dir(batch, root) / "ready.done").exists()


def _write_marker(path: Path, text: str) -> None:
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)


def run_batch(batch: Batch, root: Path, steps: dict[str, Callable[[Batch, Path], None]]) -> None:
    """Run every step of ``STEPS`` that has no ``<step>.done`` marker yet; raise on the first failure."""
    workdir = batch_dir(batch, root)
    workdir.mkdir(parents=True, exist_ok=True)
    for name in STEPS:
        if (workdir / f"{name}.done").exists():
            continue
        try:
            steps[name](batch, workdir)
        except Exception:
            _write_marker(workdir / f"{name}.failed", traceback.format_exc())
            raise
        _write_marker(workdir / f"{name}.done", "")
        failed = workdir / f"{name}.failed"
        if failed.exists():
            failed.unlink()


def run_all(
    batches: list[Batch],
    root: Path,
    steps: dict[str, Callable[[Batch, Path], None]],
    *,
    max_retries: int = 2,
    min_free_gib: float = 40.0,
    free_gib: Callable[[], float] | None = None,
    stop: Callable[[], bool] = lambda: False,
    max_consecutive_failures: int = 3,
) -> dict:
    """Run all batches in order, quarantining failures; returns ready/failed ids and the stop reason."""
    Path(root).mkdir(parents=True, exist_ok=True)       # the first run starts with no v3 root yet (disk_usage needs it)
    free = free_gib if free_gib is not None else (lambda: shutil.disk_usage(root).free / 2**30)
    order = {b.id: i for i, b in enumerate(batches)}
    ready_ids: set[str] = set()
    failed: list[Batch] = []
    stopped: str | None = None

    def guards_ok() -> bool:
        """False (and set ``stopped``) when a stop was requested or the disk is too full."""
        nonlocal stopped
        if stop():
            stopped = "stop"
            return False
        if free() < min_free_gib:
            stopped = "disk"
            return False
        return True

    streak = 0
    for batch in batches:
        if stopped is not None:
            break
        if not guards_ok():
            break
        if is_ready(batch, root):
            ready_ids.add(batch.id)
            continue
        try:
            run_batch(batch, root, steps)
            ready_ids.add(batch.id)
            streak = 0
        except Exception:
            failed.append(batch)
            streak += 1
            if streak >= max_consecutive_failures:      # a systematic fault (engine, model, disk): stop instead of burning days
                stopped = "failures"
                break

    attempt = 0
    retrying = failed
    while retrying and attempt < max_retries and stopped is None:
        attempt += 1
        nxt: list[Batch] = []
        for batch in retrying:
            if stopped is not None or not guards_ok():
                nxt.append(batch)
                continue
            try:
                run_batch(batch, root, steps)
                ready_ids.add(batch.id)
            except Exception:
                nxt.append(batch)
        retrying = nxt
    failed = retrying

    return {
        "ready": sorted(ready_ids, key=order.__getitem__),
        "failed": [b.id for b in failed],
        "stopped": stopped,
    }
