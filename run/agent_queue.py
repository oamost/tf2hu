"""Strict flat WORK parsing and the deterministic persisted development-queue core.

D0.1 scope only: parse the strict flat ``WORK.md`` table, select ready tasks
deterministically in file order, and persist atomic claim/progress state in
the single ``state/tf2hu.db`` SQLite ledger (dev_* tables only).  LLM
processes, Git mutations and the controller CLI are later cards.

State is progress, never acceptance: ``DONE.md`` remains the only proof via
``completed_ids``; claims survive crashes (an unresolved active phase refuses
every re-claim), provider cooldowns are explicit, and no queue state is ever
cleared by this module.

D0.7.packet adds the bounded exact-ID dispatch packet: one What/Why/Needs/
Scope/Verify with per-dependency proven/pending states, never whole trackers,
other cards or DONE proof, with a ``PACKET_BUDGET`` byte ceiling and fail-closed
unknown IDs/needs (aggregation cards must be decomposed, not dispatched).
"""

from __future__ import annotations

import hashlib
import json
import re
import sqlite3
from dataclasses import dataclass
from pathlib import Path

__all__ = ["KINDS", "PACKET_BUDGET", "PHASES", "PacketError", "QueueError", "QueueStore",
           "Task", "build_task_packet", "completed_ids", "load_tasks", "ready_tasks",
           "render_task_packet", "task_hash"]

WORK_HEADER = "| ID | What | Why | Needs | Scope | Kind | Command | Verify | Blocker |"
KINDS = ("CPU", "GPU", "HUMAN")
PACKET_BUDGET = 6 * 1024
PHASES = ("claimed", "working", "verifying", "reviewing", "committing", "tracking", "complete", "blocked")
_RESOLVED_PHASES = ("complete", "blocked")
_UPDATABLE = ("phase", "base_commit", "session_id", "commit_id", "attempts", "detail")
_DEV_COLUMN_ORDER = ("task_id", "task_hash", "phase", "base_commit", "session_id", "commit_id", "attempts", "detail")
_SCHEMA_MARKER = "-- DEVELOPMENT_QUEUE_BEGIN"
_HASH_FIELDS = ("id", "what", "why", "command", "verify", "blocker")
_CELL_SPLIT = re.compile(r"(?<!\\)\|")
_SEPARATION_CELL = re.compile(r":?-{1,}:?")
_WINDOWS_ABSOLUTE = re.compile(r"^[A-Za-z]:[\\/]")
_ID_CELL = re.compile(r"^[A-Za-z][A-Za-z0-9._\-]*[0-9][A-Za-z0-9._\-]*$")


class QueueError(ValueError):
    """Raised when a tracker or queue-state mutation violates the queue contract."""


class PacketError(QueueError):
    """Raised when a dispatch packet violates the bounded exact-ID contract."""


@dataclass(frozen=True)
class Task:
    """One strict flat WORK row in file order; ``raw_row`` is the source line."""

    id: str
    what: str
    why: str
    needs: tuple[str, ...]
    scope: tuple[str, ...]
    kind: str
    command: str
    verify: str
    blocker: str
    raw_row: str


def _canonical(text: str) -> str:
    return " ".join(text.split())


def task_hash(task: Task) -> str:
    """Canonical SHA-256 over every contract field; ``raw_row`` never counts."""
    payload = {field: _canonical(getattr(task, field)) for field in _HASH_FIELDS}
    payload["kind"] = task.kind
    payload.update(needs=[_canonical(item) for item in task.needs], scope=[_canonical(item) for item in task.scope])
    blob = json.dumps(payload, sort_keys=True, ensure_ascii=True, separators=(",", ":"))
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()


def _split_row(line: str, where: str) -> list[str]:
    stripped = line.strip()
    if len(stripped) < 2 or not (stripped.startswith("|") and stripped.endswith("|")):
        raise QueueError(f"{where}: not a closed markdown row: {stripped!r}")
    cells = [cell.strip() for cell in _CELL_SPLIT.split(stripped[1:-1])]
    return [cell.replace("\\|", "|") for cell in cells]


def _is_separation(cells: list[str]) -> bool:
    return bool(cells) and all(cell and _SEPARATION_CELL.fullmatch(cell) for cell in cells)


def _read_lines(path: Path, label: str) -> list[str]:
    try:
        return path.read_text(encoding="utf-8").splitlines()
    except (OSError, UnicodeDecodeError) as exc:
        raise QueueError(f"{label} unreadable: {path}") from exc


def _parse_list(value: str) -> tuple[str, ...]:
    if value in ("", "-"):
        return ()
    return tuple(part.strip() for part in value.split(",") if part.strip())


def _validate_scope_path(value: str, where: str) -> None:
    if not value:
        raise QueueError(f"{where}: empty scope path")
    if value.startswith(("/", "~", "\\")) or _WINDOWS_ABSOLUTE.match(value):
        raise QueueError(f"{where}: unsafe absolute scope path: {value!r}")
    if ".." in value.replace("\\", "/").split("/"):
        raise QueueError(f"{where}: unsafe parent-relative scope path: {value!r}")


def _parse_work(work_path: Path, done_ids: set[str] | None = None) -> tuple[Task, ...]:
    lines = _read_lines(work_path, "WORK table")
    headers = [index for index, line in enumerate(lines) if line.strip() == WORK_HEADER]
    if len(headers) != 1:
        raise QueueError("WORK table must contain exactly one strict flat header line: " + WORK_HEADER)
    head = headers[0]
    if head + 1 >= len(lines) or not _is_separation(_split_row(lines[head + 1], "WORK table")):
        raise QueueError("WORK table header must be followed by a separation row")
    tasks: list[Task] = []
    index = head + 2
    while index < len(lines) and lines[index].strip() and lines[index].lstrip().startswith("|"):
        line = lines[index]
        index += 1
        where = f"WORK table line {line.strip()!r}"
        cells = _split_row(line, where)
        if len(cells) != 9:
            raise QueueError(f"{where}: expected 9 cells, got {len(cells)}")
        task_id, what, why, needs_raw, scope_raw, kind, command, verify, blocker = (
            cell.strip() for cell in cells
        )
        if not task_id:
            raise QueueError(f"{where}: empty ID")
        if kind not in KINDS:
            raise QueueError(f"{where}: unsupported kind: {kind!r}")
        if not what.strip() or not why.strip():
            raise QueueError(f"{where}: empty required field What or Why")
        needs = _parse_list(needs_raw)
        scope = _parse_list(scope_raw)
        for item in scope:
            _validate_scope_path(item, where)
        command, verify, blocker = ["" if part in ("", "-") else part for part in (command, verify, blocker)]
        if kind == "CPU" and not blocker and (not scope or not verify):
            raise QueueError(f"{where}: executable CPU card needs nonempty Scope and Verify")
        tasks.append(Task(task_id, what.strip(), why.strip(), needs, scope, kind, command, verify, blocker,
                          line.rstrip()))
    trailing = [line for line in lines[index:] if line.strip()]
    if trailing:
        raise QueueError("unexpected content after the WORK table: " + repr(trailing[0][:80]))
    _validate_graph(tuple(tasks), done_ids or set())
    return tuple(tasks)


def _validate_graph(tasks: tuple[Task, ...], done_ids: set[str]) -> None:
    ids = [task.id for task in tasks]
    duplicates = sorted({name for name in ids if ids.count(name) > 1})
    if duplicates:
        raise QueueError(f"duplicate WORK IDs: {', '.join(duplicates)}")
    known = set(ids) | set(done_ids)
    unknown = sorted({dep for task in tasks for dep in task.needs if dep not in known})
    if unknown:
        raise QueueError(f"unknown WORK dependencies: {', '.join(unknown)}")
    remaining = {name: {dep for dep in task.needs if dep in ids} for name, task in zip(ids, tasks)}
    progressed = True
    while remaining and progressed:
        progressed = False
        for name in list(remaining):
            if not (remaining[name] & set(remaining)):
                del remaining[name]
                progressed = True
    if remaining:
        raise QueueError(f"WORK dependency cycle among: {', '.join(sorted(remaining))}")


def completed_ids(done_path: Path) -> set[str]:
    """Task IDs from the first cell of DONE table data rows; prose never counts."""
    ids: set[str] = set()
    block: list[str] = []
    for line in _read_lines(done_path, "DONE file") + [""]:
        if not line.lstrip().startswith("|"):
            if block:
                ids.update(_block_ids(block))
                block = []
            continue
        block.append(line)
    return ids


def _block_ids(block: list[str]) -> set[str]:
    ids: set[str] = set()
    for line in block:
        cells = _split_row(line, f"DONE table row {line.strip()!r}")
        if _is_separation(cells):
            continue
        if cells and _ID_CELL.match(cells[0]):
            ids.add(cells[0])
    return ids


def load_tasks(work_path: Path, done_path: Path) -> tuple[Task, ...]:
    """Parse the strict flat WORK table and validate it against DONE."""
    proven = completed_ids(done_path)
    tasks = _parse_work(work_path, proven)
    overlap = sorted({task.id for task in tasks} & proven)
    if overlap:
        raise QueueError(f"WORK/DONE overlap: {', '.join(overlap)}")
    return tasks


def ready_tasks(tasks: tuple[Task, ...], completed: set[str], *, allow_gpu: bool = False) -> tuple[Task, ...]:
    """File-order ready selection.

    Excludes HUMAN and blocked cards, cards with unmet needs, and GPU cards
    unless ``allow_gpu`` is set and the card carries a real command.
    """
    ready = [task for task in tasks
             if task.kind != "HUMAN" and not task.blocker
             and not any(dep not in completed for dep in task.needs)
             and (task.kind != "GPU" or (allow_gpu and task.command))]
    return tuple(ready)


def render_task_packet(task: Task, proven: set[str]) -> str:
    """Deterministic briefing of exactly one card, in declared field order.

    Carries only the card's What/Why/Needs/Scope/Verify and each declared
    dependency's proven/pending state.  ``raw_row``, command, blocker,
    other cards, and DONE proof never enter the packet.
    """
    if task.needs:
        needs = ", ".join(f"{dep} {'proven' if dep in proven else 'pending'}" for dep in task.needs)
    else:
        needs = "none"
    scope = ", ".join(task.scope) if task.scope else "none"
    return (
        f"task: {task.id}\n"
        f"what: {task.what}\n"
        f"why: {task.why}\n"
        f"needs: {needs}\n"
        f"scope: {scope}\n"
        f"verify: {task.verify}\n"
    )


def build_task_packet(work_path: Path, done_path: Path, task_id: str,
                      *, budget: int = PACKET_BUDGET) -> str:
    """Build the bounded exact-ID packet for ``task_id`` from the live queue.

    Parsing goes through ``load_tasks``, so unknown Needs fail closed at load
    time.  The budget is the UTF-8 byte ceiling of the base packet, before any
    user-specific extras the dispatcher appends.  Unknown IDs (aggregation or
    parent ids included) and oversize packets are rejected: decompose the card
    into exact queue ids instead of enlarging the packet.
    """
    tasks = load_tasks(work_path, done_path)
    proven = completed_ids(done_path)
    for task in tasks:
        if task.id == task_id:
            packet = render_task_packet(task, proven)
            size = len(packet.encode("utf-8"))
            if size > budget:
                raise PacketError(
                    f"oversize packet for {task_id!r}: {size} UTF-8 bytes exceeds "
                    f"budget {budget}; decompose the card rather than enlarging the budget"
                )
            return packet
    raise PacketError(
        f"unknown task id {task_id!r}: not in WORK; if it is an aggregation or "
        "parent id, decompose it into exact queue ids before dispatch"
    )


class QueueStore:
    """Atomic dev-queue state on one existing ``state/tf2hu.db`` connection.

    Executes only the ``run/schema.sql`` section after the
    ``-- DEVELOPMENT_QUEUE_BEGIN`` marker so non-idempotent production CREATEs
    are never re-run.  No clear/reset operations exist; state is progress,
    never DONE proof.
    """

    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn
        conn.isolation_level = None  # autocommit; writes run in explicit BEGIN IMMEDIATE blocks
        conn.execute("PRAGMA foreign_keys = ON").fetchone()
        conn.execute("PRAGMA journal_mode = WAL").fetchone()
        conn.executescript(self._dev_schema_section())

    @staticmethod
    def _dev_schema_section() -> str:
        lines = (Path(__file__).resolve().parent / "schema.sql").read_text(encoding="utf-8").splitlines()
        markers = [index for index, line in enumerate(lines) if line.strip() == _SCHEMA_MARKER]
        if len(markers) != 1:
            raise QueueError("run/schema.sql must define exactly one '-- DEVELOPMENT_QUEUE_BEGIN' section")
        section = "\n".join(lines[markers[0]:])
        if not section:
            raise QueueError("run/schema.sql dev section is empty")
        return section

    def _atomic(self, work) -> object:
        cursor = self._conn.cursor()
        cursor.execute("BEGIN IMMEDIATE")
        try:
            outcome = work(cursor)
        except BaseException:
            self._conn.rollback()
            raise
        self._conn.commit()
        return outcome

    def claim(self, task: Task, base_commit: str) -> bool:
        """Claim a task; atomically refuses a changed hash or an unresolved claim.

        Terminal phases (``complete``, ``blocked``) release the claim and bump
        ``attempts``; every active phase from a crashed or live session holds it.
        """
        expected = task_hash(task)

        def work(cursor):
            row = cursor.execute(
                "SELECT task_hash, phase, attempts FROM dev_task WHERE task_id = ?", (task.id,)
            ).fetchone()
            if row is None:
                cursor.execute(
                    "INSERT INTO dev_task (task_id, task_hash, phase, base_commit, attempts) "
                    "VALUES (?, ?, 'claimed', ?, 1)",
                    (task.id, expected, base_commit),
                )
                return True
            stored_hash, phase, attempts = row
            if stored_hash != expected or phase not in _RESOLVED_PHASES:
                return False
            cursor.execute(
                "UPDATE dev_task SET phase = 'claimed', base_commit = ?, attempts = ? WHERE task_id = ?",
                (base_commit, attempts + 1, task.id),
            )
            return True

        return bool(self._atomic(work))

    def get(self, task_id: str) -> dict | None:
        row = self._conn.execute(
            f"SELECT {', '.join(_DEV_COLUMN_ORDER)} FROM dev_task WHERE task_id = ?", (task_id,)
        ).fetchone()
        return dict(zip(_DEV_COLUMN_ORDER, row)) if row is not None else None

    def update(self, task_id: str, **fields: object) -> None:
        """Update allowlisted dev-queue fields of an existing task."""
        if not fields:
            raise QueueError("update() needs at least one field")
        for name in fields:
            if name not in _UPDATABLE:
                raise QueueError(f"not an updatable dev-queue field: {name!r}")
        phase = fields.get("phase")
        if phase is not None and phase not in PHASES:
            raise QueueError(f"not a valid dev-queue phase: {phase!r}")
        if "attempts" in fields:
            attempts = fields["attempts"]
            if isinstance(attempts, bool) or not isinstance(attempts, int) or attempts < 0:
                raise QueueError("attempts must be a non-negative integer")
        assignments = ", ".join(f"{name} = ?" for name in fields)
        values = list(fields.values())

        def work(cursor):
            cursor.execute(
                f"UPDATE dev_task SET {assignments} WHERE task_id = ?", values + [task_id]
            )
            return cursor.rowcount

        if self._atomic(work) != 1:
            raise QueueError(f"unknown dev-queue task: {task_id}")

    def provider_failure(self, provider: str, retry_after: float, error: str) -> None:
        def work(cursor):
            cursor.execute(
                "INSERT INTO dev_provider (provider, retry_after, error) VALUES (?, ?, ?) "
                "ON CONFLICT (provider) DO UPDATE SET "
                "retry_after = excluded.retry_after, error = excluded.error",
                (provider, float(retry_after), str(error)),
            )
        self._atomic(work)

    def provider_available(self, provider: str, now: float) -> bool:
        row = self._conn.execute("SELECT retry_after FROM dev_provider WHERE provider = ?", (provider,)).fetchone()
        limit = row[0] if row is not None else None
        return limit is None or float(limit) <= float(now)

    def provider_recovered(self, provider: str) -> None:
        def work(cursor):
            cursor.execute(
                "UPDATE dev_provider SET retry_after = 0, error = NULL WHERE provider = ?",
                (provider,),
            )
        self._atomic(work)
