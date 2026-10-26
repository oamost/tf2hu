"""Isolate pretrained candidates from canonical models until validation passes.

Training and validation are separate operations so an interrupted ASR gate never
requires repeating expensive, already-completed training. Provenance and the
gate are bound to the candidate's content hash and training identity.
"""

from __future__ import annotations

import json
from pathlib import Path
import re
import shutil

from run.rvc_train import file_hash


def write_record(path: Path, record: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    partial = path.with_name(path.name + ".partial")
    partial.write_text(json.dumps(record, sort_keys=True, allow_nan=False) + "\n")
    partial.replace(path)


def checked_record(directory: Path) -> dict:
    record = json.loads((directory / "provenance.txt").read_text())
    if record.get("model_hash") != file_hash(directory / "model.pth"):
        raise ValueError(f"model hash differs from provenance: {directory}")
    if not record.get("dataset_hash"):
        raise ValueError(f"dataset hash missing: {directory}")
    return record


def recover_promotion(root: Path, speaker: str) -> None:
    active = root / speaker
    journal = root / "_promotions" / f"{speaker}.json"
    if journal.exists():
        record = json.loads(journal.read_text())
        backup = root / record["backup"]
        if not active.exists() and backup.is_dir():
            shutil.copytree(backup, active)
        if not active.is_dir():
            raise ValueError(f"cannot recover model promotion: {speaker}")
        journal.unlink()
    # Also recover the interrupted predecessor's backup-and-replace protocol.
    scratch = root / "_retired_scratch" / speaker
    if not active.exists() and scratch.is_dir():
        shutil.copytree(scratch, active)


def promote(root: Path, speaker: str, candidate: Path) -> None:
    active = root / speaker
    journal = root / "_promotions" / f"{speaker}.json"
    if active.exists():
        scratch = root / "_retired_scratch" / speaker
        backup = scratch if not scratch.exists() else (
            root / "_retired_models" / speaker / file_hash(active / "model.pth"))
        if backup.exists():
            raise ValueError(f"promotion backup already exists: {backup}")
        backup.parent.mkdir(parents=True, exist_ok=True)
        write_record(journal, {"backup": backup.relative_to(root).as_posix()})
        active.rename(backup)
    try:
        candidate.rename(active)
    except BaseException:
        recover_promotion(root, speaker)
        raise
    journal.unlink(missing_ok=True)


def process_candidate(speaker: str, root: Path, identity: str, train, validate,
                      *, adopt: Path | None = None) -> dict:
    """Train once, revalidate safely, then replace the complete model bundle.

    ``train(candidate_dir)`` must emit a hashed model and provenance;
    ``validate(candidate_dir)`` returns hash-bound evidence with ``passed``.
    Only an explicit pass for the exact weight may promote. Callers must bind
    identity to dataset, pretrained pair, parameters, code and evaluation rules.
    """
    if not re.fullmatch(r"[a-z][a-z0-9_-]*", speaker):
        raise ValueError("invalid speaker slug")
    if not re.fullmatch(r"[A-Za-z0-9_-]+", identity):
        raise ValueError("invalid candidate identity")
    root = Path(root).resolve()
    recover_promotion(root, speaker)
    active = root / speaker
    if (active / "provenance.txt").is_file():
        current = checked_record(active)
        verdict = current.get("validation", {})
        if (current.get("training_identity") == identity
                and verdict.get("passed") is True
                and verdict.get("model_hash") == current["model_hash"]):
            return verdict
    candidate = root / "_candidates" / speaker / identity
    ready = False
    if (candidate / "provenance.txt").is_file():
        record = checked_record(candidate)
        ready = record.get("training_identity") == identity
    if not ready:
        if adopt is not None:
            checked_record(Path(adopt))
            if candidate.exists():
                raise ValueError("cannot adopt over an unfinished candidate")
            candidate.parent.mkdir(parents=True, exist_ok=True)
            shutil.copytree(adopt, candidate)
        else:
            train(candidate)
        record = checked_record(candidate)
        record["training_identity"] = identity
        write_record(candidate / "provenance.txt", record)
    before = checked_record(candidate)
    verdict = validate(candidate)
    after = checked_record(candidate)
    if after["model_hash"] != before["model_hash"]:
        raise ValueError("model hash changed during validation")
    if verdict.get("passed") is True:
        if verdict.get("model_hash") != after["model_hash"]:
            raise ValueError("gate hash differs from candidate model hash")
        after["validation"] = verdict
        write_record(candidate / "provenance.txt", after)
        promote(root, speaker, candidate)
    return verdict
