"""Persist and read typed take lineage in the shared SQLite database.

``pipeline/take_lineage.py`` owns the *contract*: frozen records that refuse to
claim a measurement they do not have.  This adapter owns the *durable
relationships*: one row per batch, stage, attempt and ordered reference, with
foreign keys, append-only inserts and an additive migration that never rewrites
existing production history.

Two properties are deliberate:

* Nothing is inferred.  A historical stage whose seed, options or bytes were
  never measured stays ``unknown`` with NULL columns; loading it back yields an
  ``unknown`` record, never a plausible-looking reconstruction.
* Parentage is an edge, not a naming convention.  A retry that split a failed
  parent into parts references ``parent_batch_id``, so a reopen can list a
  failed parent, its children and the selected complete take without scanning
  filenames or trusting timestamps.

Rows hold identities, hashes and byte counts only - never audio bytes, model
weights or log lines.
"""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

from pipeline import take_lineage as lineage

ROOT = Path(__file__).resolve().parents[1]
SCHEMA_PATH = ROOT / "run/schema.sql"
LINEAGE_MARKER = "-- TAKE_LINEAGE_BEGIN"

BATCH_COLUMNS = "batch_id, take_id, parent_batch_id, part, part_count, status, request_sha256, detail_json"
STAGE_COLUMNS = ("stage_id, take_id, stage, component, component_version, status, options_json, "
                 "seed, input_sha256, input_bytes, output_sha256, output_bytes, artifact, "
                 "request_sha256, detail_json")
ATTEMPT_COLUMNS = ("attempt_id, batch_id, attempt, component, component_version, stage, status, "
                   "outcome, seed, part, part_count, request_task, request_text, "
                   "request_options_json, request_identity_sha256, request_serialized_sha256, "
                   "options_json, output_sha256, output_bytes, artifact, selected, failure, "
                   "detail_json")


def lineage_schema_section(schema_path: str | Path = SCHEMA_PATH) -> str:
    """Return exactly the additive lineage section of the committed schema."""
    lines = Path(schema_path).read_text(encoding="utf-8").splitlines()
    markers = [index for index, line in enumerate(lines)
               if line.strip() == LINEAGE_MARKER]
    if len(markers) != 1:
        raise ValueError(f"{schema_path} must define exactly one {LINEAGE_MARKER!r} section")
    section = "\n".join(lines[markers[0]:]).strip()
    if not section:
        raise ValueError("the take-lineage schema section is empty")
    return section + "\n"


def ensure_schema(conn: sqlite3.Connection,
                  schema_path: str | Path = SCHEMA_PATH) -> None:
    """Apply the idempotent lineage section to an existing database."""
    conn.execute("PRAGMA foreign_keys = ON;")
    conn.executescript(lineage_schema_section(schema_path))


def _json(value) -> str | None:
    if value is None:
        return None
    return json.dumps(value, sort_keys=True, ensure_ascii=False, allow_nan=False)


def _unjson(text: str | None):
    return None if text is None else json.loads(text)


def _require_text(name: str, value) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{name} must be a non-empty string")
    return value


def save_batch(conn: sqlite3.Connection, record: lineage.BatchRecord) -> None:
    """Insert one batch; an existing batch id is never overwritten."""
    if not isinstance(record, lineage.BatchRecord):
        raise ValueError("record must be a lineage BatchRecord")
    issues = record.problems()
    if issues:
        raise ValueError("; ".join(issues))
    conn.execute(
        f"INSERT INTO lineage_batch ({BATCH_COLUMNS}) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        (record.batch_id, record.take_id, record.parent_batch_id, record.part,
         record.part_count, record.status, record.request_sha256, _json(record.detail)))


def save_stage(conn: sqlite3.Connection, stage_id: str, take_id: str,
               record: lineage.StageRecord) -> None:
    """Insert one stage under a take; history is append-only."""
    _require_text("stage_id", stage_id)
    _require_text("take_id", take_id)
    if not isinstance(record, lineage.StageRecord):
        raise ValueError("record must be a lineage StageRecord")
    issues = record.problems()
    if issues:
        raise ValueError("; ".join(issues))
    conn.execute(
        f"INSERT INTO lineage_stage ({STAGE_COLUMNS}) VALUES "
        "(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (stage_id, take_id, record.stage, record.component, record.component_version,
         record.status, _json(record.options), record.seed, record.input_sha256,
         record.input_bytes, record.output_sha256, record.output_bytes, record.artifact,
         record.request_sha256, _json(record.detail)))


def save_attempt(conn: sqlite3.Connection, attempt_id: str, batch_id: str,
                 record: lineage.AttemptRecord) -> None:
    """Insert one attempt and its ordered reference evidence atomically."""
    _require_text("attempt_id", attempt_id)
    _require_text("batch_id", batch_id)
    if not isinstance(record, lineage.AttemptRecord):
        raise ValueError("record must be a lineage AttemptRecord")
    issues = record.problems()
    if issues:
        raise ValueError("; ".join(issues))
    request = record.request
    with conn:
        conn.execute(
            f"INSERT INTO lineage_attempt ({ATTEMPT_COLUMNS}) VALUES "
            "(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (attempt_id, batch_id, record.attempt, record.component,
             record.component_version, record.stage, record.status, record.outcome,
             record.seed, record.part, record.part_count,
             None if request is None else request.task,
             None if request is None else request.text,
             None if request is None else _json(request.options),
             None if request is None else request.identity_sha256,
             None if request is None else request.serialized_sha256,
             _json(record.options), record.output_sha256, record.output_bytes,
             record.artifact, int(record.selected), record.failure, _json(record.detail)))
        for reference in (() if request is None else request.references):
            conn.execute(
                "INSERT INTO lineage_attempt_reference "
                "(attempt_id, position, text_sha256, audio_sha256, audio_bytes) "
                "VALUES (?, ?, ?, ?, ?)",
                (attempt_id, reference.index, reference.text_sha256,
                 reference.audio_sha256, reference.audio_bytes))


def record_unknown_stage(conn: sqlite3.Connection, stage_id: str, take_id: str, *,
                         stage: str, component: str, component_version: str,
                         reason: str = "historical stage unavailable",
                         input_sha256: str | None = None,
                         request_sha256: str | None = None) -> lineage.StageRecord:
    """Persist an explicitly unknown historical stage without inventing data."""
    if not isinstance(reason, str) or not reason.strip():
        raise ValueError("reason must be a non-empty string")
    record = lineage.unknown_stage(
        stage=stage, component=component, component_version=component_version,
        input_sha256=input_sha256, request_sha256=request_sha256,
        detail={"reason": reason})
    save_stage(conn, stage_id, take_id, record)
    return record


def _row(conn: sqlite3.Connection, sql: str, values: tuple) -> sqlite3.Row | None:
    return conn.execute(sql, values).fetchone()


def load_batch(conn: sqlite3.Connection, batch_id: str) -> lineage.BatchRecord:
    row = _row(conn, f"SELECT {BATCH_COLUMNS} FROM lineage_batch WHERE batch_id = ?",
               (batch_id,))
    if row is None:
        raise KeyError(f"unknown lineage batch {batch_id!r}")
    return lineage.batch_from_dict({
        "batch_id": row["batch_id"], "take_id": row["take_id"],
        "parent_batch_id": row["parent_batch_id"], "part": row["part"],
        "part_count": row["part_count"], "status": row["status"],
        "request_sha256": row["request_sha256"], "detail": _unjson(row["detail_json"]),
        "schema": lineage.SCHEMA})


def load_stage(conn: sqlite3.Connection, stage_id: str) -> lineage.StageRecord:
    row = _row(conn, f"SELECT {STAGE_COLUMNS} FROM lineage_stage WHERE stage_id = ?",
               (stage_id,))
    if row is None:
        raise KeyError(f"unknown lineage stage {stage_id!r}")
    return lineage.stage_from_dict({
        "stage": row["stage"], "component": row["component"],
        "component_version": row["component_version"], "status": row["status"],
        "options": _unjson(row["options_json"]), "seed": row["seed"],
        "input_sha256": row["input_sha256"], "input_bytes": row["input_bytes"],
        "output_sha256": row["output_sha256"], "output_bytes": row["output_bytes"],
        "artifact": row["artifact"], "request_sha256": row["request_sha256"],
        "detail": _unjson(row["detail_json"]), "schema": lineage.SCHEMA})


def load_attempt(conn: sqlite3.Connection, attempt_id: str) -> lineage.AttemptRecord:
    row = _row(conn, f"SELECT {ATTEMPT_COLUMNS} FROM lineage_attempt WHERE attempt_id = ?",
               (attempt_id,))
    if row is None:
        raise KeyError(f"unknown lineage attempt {attempt_id!r}")
    references = tuple(
        lineage.ReferenceEvidence(index=reference["position"],
                                  text_sha256=reference["text_sha256"],
                                  audio_sha256=reference["audio_sha256"],
                                  audio_bytes=reference["audio_bytes"])
        for reference in conn.execute(
            "SELECT position, text_sha256, audio_sha256, audio_bytes "
            "FROM lineage_attempt_reference WHERE attempt_id = ? ORDER BY position",
            (attempt_id,)))
    identity = row["request_identity_sha256"]
    request = None
    if identity is not None:
        request = lineage.RequestEvidence(
            task=row["request_task"], text=row["request_text"],
            options=_unjson(row["request_options_json"]) or {},
            references=references, identity_sha256=identity,
            serialized_sha256=row["request_serialized_sha256"])
    return lineage.attempt_from_dict({
        "component": row["component"], "component_version": row["component_version"],
        "stage": row["stage"], "status": row["status"], "outcome": row["outcome"],
        "attempt": row["attempt"], "seed": row["seed"], "part": row["part"],
        "part_count": row["part_count"], "request": None if request is None else {
            "task": request.task, "text": request.text, "options": request.options,
            "references": [{"index": reference.index,
                            "text_sha256": reference.text_sha256,
                            "audio_sha256": reference.audio_sha256,
                            "audio_bytes": reference.audio_bytes}
                           for reference in request.references],
            "identity_sha256": request.identity_sha256,
            "serialized_sha256": request.serialized_sha256},
        "output_sha256": row["output_sha256"], "output_bytes": row["output_bytes"],
        "artifact": row["artifact"], "selected": bool(row["selected"]),
        "failure": row["failure"], "options": _unjson(row["options_json"]),
        "detail": _unjson(row["detail_json"]), "schema": lineage.SCHEMA})


def take_tree(conn: sqlite3.Connection, take_id: str) -> dict:
    """Return the deterministic batch/stage/attempt tree of one take.

    A failed parent lists its child batches, so an interrupted split is
    reopenable without reconstructing intent from filenames or timestamps.
    """
    _require_text("take_id", take_id)
    stages = [load_stage(conn, row["stage_id"]) for row in conn.execute(
        "SELECT stage_id FROM lineage_stage WHERE take_id = ? ORDER BY stage",
        (take_id,))]
    batches = []
    seen: set[str] = set()

    def node(batch_id: str, ancestors: tuple[str, ...]) -> dict:
        if batch_id in ancestors:
            raise ValueError(f"lineage batch cycle at {batch_id!r}")
        record = load_batch(conn, batch_id)
        seen.add(batch_id)
        attempts = [load_attempt(conn, row["attempt_id"]) for row in conn.execute(
            "SELECT attempt_id FROM lineage_attempt WHERE batch_id = ? "
            "ORDER BY attempt, part, attempt_id", (batch_id,))]
        children = [node(row["batch_id"], ancestors + (batch_id,)) for row in conn.execute(
            "SELECT batch_id FROM lineage_batch WHERE parent_batch_id = ? "
            "ORDER BY part, batch_id", (batch_id,))]
        return {"batch": record, "attempts": attempts, "children": children}

    for row in conn.execute(
            "SELECT batch_id FROM lineage_batch WHERE take_id = ? "
            "AND parent_batch_id IS NULL ORDER BY part, batch_id", (take_id,)):
        batches.append(node(row["batch_id"], ()))
    orphans = [row["batch_id"] for row in conn.execute(
        "SELECT batch_id FROM lineage_batch WHERE take_id = ? ORDER BY part, batch_id",
        (take_id,)) if row["batch_id"] not in seen]
    if orphans:
        raise ValueError(f"lineage batches without a reachable root: {orphans}")
    return {"take_id": take_id, "stages": stages, "batches": batches}
