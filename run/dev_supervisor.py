"""Deterministic development supervisor: claim, implement, prove, review, commit, track.

The supervisor owns the queue loop that a controller or a human starts.  It has
no judgement of its own: every transition is driven by recorded ledger state, an
independently executed verification command and an exact WORK/DONE row match.
Model output is never acceptance evidence.

Crash recovery is the point of the module.  Each phase is durable in
``state/tf2hu.db``; a restarted supervisor reconciles the phase against the
working tree, the base commit and the recorded session before it may dispatch
anything, so an interrupted task is continued or explicitly blocked instead of
being repeated by a second writer.

Scope discipline: a task may only create or change files listed in its own
``Scope`` cells.  Dirty files that already existed before the task was claimed
(other workers, owner edits) are recorded, ignored and never staged.

Session context (D0.7.session.context): every dispatch builds minimal session
instructions from the bounded exact-ID packet plus targeted Serena symbols and
relevant Agent Memory notes, with each tool's excerpt capped independently
(``SERENA_CAP`` / ``MEMORY_CAP``).  Complete trackers, AGENTS and logs are
never concatenated into a prompt, so a fresh 64K worker keeps its context for
code reasoning rather than repeated project history.

Session checkpoint (D0.7.session.checkpoint): before the supervisor attempts
the next task, a finished task leaves a recoverable checkpoint in its ledger
row: the exact task ID, the run/session ID, the verification result and the
commit.  The checkpoint is durable in ``state/tf2hu.db`` and readable through
``Supervisor.checkpoint`` by a restarted supervisor, so completed work is
never lost between cards.

Session resume (D0.7.session.resume): a restarted supervisor reopens the
persisted ledger state after a clean exit or a crash.  A task in an active
phase is reconciled against its recorded baseline and session, never
double-dispatched, and a task is only recoverable as complete through its
ledger checkpoint and its DONE row, never from an unverified phase.  Every
tool excerpt forwarded into a repair or review prompt is capped
(``FORWARD_CAP``), so a forwarded dump can never dominate a worker context.
"""

from __future__ import annotations

import argparse
import fcntl
import json
import os
import shlex
import signal
import sqlite3
import subprocess
import sys
import time
from pathlib import Path
from typing import Any, Callable

from run import agent_queue as queue
from run import agent_runtime as runtime

MAX_SESSIONS = 3          # one implementation plus two repairs, per card
MAX_STEPS = 12            # bounded phase transitions inside one run_once
COOLDOWN_SECONDS = 300.0
PROOF_SECTION = "## Proven atomic tasks"
PROOF_HEADER = ("| ID | What | Why | Needs | Scope | Kind | Command | Verify | "
                "Blocker | Proof |")
PROOF_RULE = "|---|---|---|---|---|---|---|---|---|---|"
# Per-tool excerpt caps for session instructions: no single source may
# dominate a 64K worker context, so each tool's contribution is bounded.
SERENA_CAP = 4000
MEMORY_CAP = 4000
# Cap for tool excerpts forwarded into repair/review prompts (verification
# output, review findings, the scope diff): a forwarded dump is evidence for
# one bounded repair, never a second copy of the project history.
FORWARD_CAP = 1200


class SupervisorError(RuntimeError):
    """A state or environment problem that must stop the current task."""


def _git(root: Path, args: list[str]) -> subprocess.CompletedProcess:
    return subprocess.run(["git", *args], cwd=root, text=True,
                          capture_output=True, check=False)


def _dispatch(root: Path, model: str, prompt: str, agent: str,
              on_session: Callable[[str], None] | None) -> runtime.AgentResult:
    return runtime.run_agent(root, model, prompt, agent=agent,
                             on_session=on_session)


def _run_command(root: Path, command: str) -> dict[str, Any]:
    """Execute one verification command in the repository environment."""

    tmp = root / "thirdparty/tmp"
    tmp.mkdir(parents=True, exist_ok=True)
    env = os.environ.copy()
    env.update(PYTHONDONTWRITEBYTECODE="1", PYTHONPATH=str(root),
               TMPDIR=str(tmp))
    try:
        argv = shlex.split(command)
    except ValueError as exc:
        return {"command": command, "exit_code": None, "output": str(exc),
                "ok": False}
    if not argv:
        return {"command": command, "exit_code": None,
                "output": "empty verification command", "ok": False}
    try:
        result = subprocess.run(argv, cwd=root, env=env, text=True,
                                capture_output=True, check=False)
    except OSError as exc:
        return {"command": command, "exit_code": None, "output": str(exc),
                "ok": False}
    output = (result.stdout + result.stderr)[-4000:]
    return {"command": command, "exit_code": result.returncode,
            "output": output, "ok": result.returncode == 0}


def _cap_excerpt(text: str, cap: int) -> str:
    """Cap one tool's excerpt; a marker records the truncation honestly."""

    text = text.strip()
    if len(text) <= cap:
        return text
    return text[:cap].rstrip() + f"\n...[excerpt capped at {cap} chars]"


def build_session_instructions(task: queue.Task, root: Path, *,
                               serena: str = "", memory: str = "",
                               extra: str = "") -> str:
    """Build minimal session instructions for one fresh worker session.

    Combines the bounded exact-ID task packet with targeted Serena symbols and
    relevant Agent Memory notes.  Each tool's excerpt is capped independently
    (``SERENA_CAP`` / ``MEMORY_CAP``) so no single source can dominate a 64K
    worker context, and complete trackers, AGENTS and logs are never
    concatenated into the prompt.
    """

    parts = [
        f"Implement exactly task {task.id} in {root}.\n",
        f"What: {task.what}\n",
        f"Why: {task.why}\n",
        f"Writable paths (never touch anything else): {', '.join(task.scope)}\n",
        f"Independent verification the controller will run: {task.verify}\n",
    ]
    if serena.strip():
        parts.append("Targeted Serena symbols (bounded excerpt):\n")
        parts.append(_cap_excerpt(serena, SERENA_CAP))
        parts.append("\n")
    if memory.strip():
        parts.append("Relevant Agent Memory (bounded excerpt):\n")
        parts.append(_cap_excerpt(memory, MEMORY_CAP))
        parts.append("\n")
    parts.append("Work from this bounded packet and the targeted excerpts only; "
                 "do not read complete trackers, AGENTS or logs into context.\n")
    parts.append("Do not run qa/preflight.py, do not commit, do not edit WORK.md "
                 f"or DONE.md, do not delegate.{extra}")
    return "".join(parts)


class Supervisor:
    """One task at a time, with durable phases and conflict-free Git commits."""

    def __init__(self, root: str | Path, *, orchestrator: str, store=None,
                 cpu_only: bool = False, approved: bool = False,
                 clock: Callable[[], float] | None = None,
                 dispatch: Callable[..., runtime.AgentResult] | None = None,
                 verify: Callable[[Path, str], dict] | None = None,
                 review: Callable[..., runtime.AgentResult] | None = None,
                 git: Callable[[Path, list[str]], subprocess.CompletedProcess] | None = None,
                 job: Callable[[Path, str], runtime.JobResult] | None = None,
                 cancel: Callable[[Path, str], runtime.CancelResult] | None = None,
                 serena: Callable[[queue.Task], str] | None = None,
                 memory: Callable[[queue.Task], str] | None = None):
        self.root = Path(root).resolve()
        self.cpu_only = cpu_only
        # Owner Qwen activation: local (Qwen-only) queue work is only
        # dispatched when the owner explicitly approved it.  A silent
        # activation is refused, matching the CLI's --approve-local gate.
        self.approved = bool(approved)
        if orchestrator == "local":
            # No cloud orchestrator is available: the deterministic controller
            # runs the queue and Qwen is the only worker.
            self.orchestrator = "local"
            self._cloud_model = runtime.QWEN
        else:
            self.orchestrator = runtime.validate_orchestrator(orchestrator)
            self._cloud_model = runtime.cloud_worker(self.orchestrator)
        self.clock = clock or time.time
        self.dispatch = dispatch or _dispatch
        self.verify = verify or _run_command
        self.review = review or (
            lambda root, model, prompt, on_session:
            _dispatch(root, model, prompt, "tf2hu-reviewer", on_session))
        self.git = git or _git
        self.job = job or (lambda root, command: runtime.run_gpu_job(root, command))
        self.cancel = cancel or (
            lambda root, session_id: runtime.interrupt_session(root, session_id))
        # Session-context providers: targeted Serena symbols and relevant
        # Agent Memory notes.  Both are capped per tool in
        # build_session_instructions; the defaults contribute nothing so a
        # session stays a minimal bounded packet.
        self.serena = serena or (lambda task: "")
        self.memory = memory or (lambda task: "")
        self.work_path = self.root / "WORK.md"
        self.done_path = self.root / "DONE.md"
        self._conn = None
        if store is None:
            db = self.root / "state/tf2hu.db"
            db.parent.mkdir(parents=True, exist_ok=True)
            self._conn = sqlite3.connect(db)
            store = queue.QueueStore(self._conn)
        self.store = store
        self.stopped = False

    # -- small primitives ---------------------------------------------------

    def _text(self, args: list[str]) -> str:
        result = self.git(self.root, args)
        if result.returncode:
            raise SupervisorError(f"git {' '.join(args)}: {result.stderr.strip()}")
        return result.stdout

    def _dirty(self) -> list[str]:
        raw = self._text(["status", "--porcelain", "-z"])
        records = raw.split("\0")
        paths, skip = [], False
        for record in records:
            if not record:
                continue
            if skip:
                skip = False
                continue
            paths.append(record[3:])
            if record[0] in "RC":
                skip = True
        return sorted(set(paths))

    def _snapshot(self) -> dict[str, Any]:
        return {"head": self._text(["rev-parse", "HEAD"]).strip(),
                "dirty": self._dirty()}

    def _changed_since(self, baseline: dict[str, Any]) -> list[str]:
        changed = set(self._dirty()) - set(baseline.get("dirty", []))
        base = baseline.get("head")
        if base:
            raw = self._text(["diff", "--name-only", "-z", base, "HEAD"])
            changed |= {path for path in raw.split("\0") if path}
        return sorted(changed)

    def _outside(self, task: queue.Task, changed: list[str]) -> list[str]:
        scope = set(task.scope)
        return [path for path in changed if path not in scope]

    def _update(self, task_id: str, **fields: Any) -> dict:
        self.store.update(task_id, **fields)
        return self.store.get(task_id) or {}

    def _detail(self, row: dict) -> dict:
        try:
            value = json.loads(row.get("detail") or "{}")
        except json.JSONDecodeError:
            return {}
        return value if isinstance(value, dict) else {}

    def _merge_detail(self, task_id: str, **payload: Any) -> None:
        """Update detail without ever dropping the claim baseline."""

        row = self.store.get(task_id) or {}
        detail = self._detail(row)
        detail.update(payload)
        self.store.update(task_id, detail=json.dumps(detail)[:3500])

    def _baseline(self, row: dict) -> dict[str, Any]:
        baseline = self._detail(row).get("baseline")
        if not isinstance(baseline, dict) or "head" not in baseline:
            raise SupervisorError("no recorded baseline; refusing to guess scope")
        return baseline

    def _block(self, task_id: str, reason: str, **fields: Any) -> dict:
        row = self.store.get(task_id) or {}
        detail = {"reason": reason[:1500], **fields}
        detail.update({key: value for key, value in self._detail(row).items()
                       if key in {"baseline"}})
        self.store.update(task_id, phase="blocked",
                          detail=json.dumps(detail)[:3500])
        return {"task_id": task_id, "outcome": "blocked", "detail": reason}

    def _checkpoint(self, task_id: str, commit: str) -> dict:
        """Build the recoverable checkpoint payload for one finished task.

        Records the exact task ID, the run/session ID, the verification
        result and the commit so a restarted supervisor can recover the
        finished work from the ledger before it attempts the next task.
        Unknown fields stay empty/None; nothing is invented.
        """
        row = self.store.get(task_id) or {}
        detail = self._detail(row)
        proof = detail.get("proof")
        if isinstance(proof, dict):
            verification = dict(proof)
            verification["output"] = str(verification.get("output", ""))[-500:]
        elif detail.get("verify") == "not applicable":
            verification = {"status": "not applicable"}
        else:
            verification = None
        baseline = detail.get("baseline")
        base = baseline.get("head") if isinstance(baseline, dict) else None
        return {
            "task_id": task_id,
            "session_id": row.get("session_id") or "",
            "verification": verification,
            "commit": commit or "",
            "base_commit": base or "",
        }

    # -- provider routing ---------------------------------------------------

    @staticmethod
    def _provider(model: str) -> str:
        if "deepseek" in model:
            return "deepseek"
        return model.split("/", 1)[0]

    @staticmethod
    def _token_usage(result: runtime.AgentResult) -> str:
        """Honest token usage for one session: the reported count when the
        result carries one, else ``"unknown"``.  An unreadable count is never
        recorded as ``0``, so a session with unknown usage is not mistaken
        for a free one.
        """
        value = getattr(result, "token_usage", None)
        if isinstance(value, int) and not isinstance(value, bool) and value >= 0:
            return str(value)
        if isinstance(value, str) and value.strip():
            return value.strip()
        return "unknown"

    def _worker_model(self) -> str:
        cloud = self._cloud_model
        provider = self._provider(cloud)
        if self.orchestrator == "local" or provider == self._provider(runtime.QWEN):
            return runtime.QWEN
        if self.store.provider_available(provider, self.clock()):
            return cloud
        return runtime.QWEN

    # -- selection ----------------------------------------------------------

    def _tasks(self) -> tuple[queue.Task, ...]:
        return queue.load_tasks(self.work_path, self.done_path)

    def _select(self, tasks, completed: set[str]):
        for task in tasks:
            if task.id in completed:
                continue
            row = self.store.get(task.id)
            if row and row["phase"] not in {"complete", "blocked"}:
                return task, row
        for task in queue.ready_tasks(tasks, completed, allow_gpu=not self.cpu_only):
            row = self.store.get(task.id)
            if row and row["phase"] == "blocked":
                continue
            return task, row
        if self.cpu_only:
            return None, None
        # A GPU card without a command is never "ready"; surface it explicitly
        # instead of silently idling so the missing job is visible.
        for task in tasks:
            if task.id in completed or task.kind != "GPU":
                continue
            row = self.store.get(task.id)
            if row is None and not (task.command or "").strip(" -"):
                return task, row
        return None, None

    # -- public surface -----------------------------------------------------

    def status(self) -> dict[str, Any]:
        tasks = self._tasks()
        completed = queue.completed_ids(self.done_path)
        active, blocked = [], []
        for task in tasks:
            row = self.store.get(task.id)
            if not row:
                continue
            if row["phase"] in {"complete", "blocked"}:
                if row["phase"] == "blocked":
                    blocked.append({"id": task.id, "detail": row.get("detail")})
                continue
            active.append({"id": task.id, "phase": row["phase"],
                           "attempts": row.get("attempts"),
                           "session_id": row.get("session_id")})
        return {"active": active, "blocked": blocked,
                "completed": len(completed), "ready": [
                    task.id for task in queue.ready_tasks(tasks, completed,
                                                          allow_gpu=not self.cpu_only)]}

    def checkpoint(self, task_id: str) -> dict | None:
        """Recover the persisted checkpoint of a finished task, if any.

        Reads the ledger row of a (re)started supervisor: the exact task ID,
        run/session ID, verification result and commit recorded before the
        next task was attempted.  Returns None when the task is unknown or
        has not reached a finished state.
        """
        row = self.store.get(task_id)
        if not row:
            return None
        value = self._detail(row).get("checkpoint")
        return value if isinstance(value, dict) else None

    def launch_qwen(self, task_id: str, *, approved: bool = False,
                    on_session: Callable[[str], None] | None = None
                    ) -> runtime.AgentResult:
        """Opt-in single-session launch; never invoked by the queue phase loop.

        The caller owns approval and the session callback.  Every dispatch keeps
        a pending claim until independent proof/recovery in later cards.
        """
        if approved is not True:
            raise SupervisorError("Qwen launch requires explicit approval")
        lock = self.root / "state/dev_qwen.lock"
        lock.parent.mkdir(parents=True, exist_ok=True)
        with lock.open("a+") as lease:
            try:
                fcntl.flock(lease.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError as exc:
                raise SupervisorError("concurrent Qwen launch refused") from exc
            try:
                tasks = self._tasks()
                completed = queue.completed_ids(self.done_path)
                rows = {task.id: self.store.get(task.id) for task in tasks}
                if any(row is not None and row["phase"] not in {"blocked", "complete"}
                       for row in rows.values()):
                    raise SupervisorError("active development job blocks Qwen launch")
                if task_id not in {task.id for task in queue.ready_tasks(tasks, completed)
                                   if task.kind == "CPU" and rows[task.id] is None}:
                    raise SupervisorError(f"task {task_id!r} is not an approved ready CPU card")
                packet = queue.build_task_packet(self.work_path, self.done_path, task_id)
                prompt = (packet + "\nImplement only this approved task. "
                          "Do not delegate, invoke subagents or use other models. "
                          "Do not edit WORK.md or DONE.md or commit.\n")
                baseline = self._snapshot()
                task = next(task for task in tasks if task.id == task_id)
                if not self.store.claim(task, baseline["head"]):
                    raise SupervisorError("cannot claim approved Qwen task")
                self._update(task_id, phase="working",
                             detail=json.dumps({"baseline": baseline,
                                                "qwen_launch_pending": True,
                                                "launch_status": "unknown"}))

                def record_session(session_id: str) -> None:
                    if session_id:
                        self._update(task_id, session_id=session_id)
                    if on_session is not None:
                        on_session(session_id)

                result = self.dispatch(self.root, runtime.QWEN, prompt,
                                       "tf2hu-worker", record_session)
                if result.session_id and not self.store.get(task_id)["session_id"]:
                    self._update(task_id, session_id=result.session_id)
                self._merge_detail(task_id, launch_status=result.status,
                                   cancel=result.cancel,
                                   token_usage=self._token_usage(result))
                return result
            finally:
                fcntl.flock(lease.fileno(), fcntl.LOCK_UN)

    def run_once(self) -> dict[str, Any]:
        if self.stopped:
            return {"task_id": None, "outcome": "stopped", "detail": "owner stop"}
        if self.orchestrator == "local" and not self.approved:
            # No silent Qwen activation: the Qwen-only queue loop dispatches
            # the local model, which the owner must have explicitly approved.
            return {"task_id": None, "outcome": "stopped",
                    "detail": "local Qwen work requires explicit owner approval"}
        lock = self.root / "state/dev_qwen.lock"
        lock.parent.mkdir(parents=True, exist_ok=True)
        with lock.open("a+") as lease:
            try:
                fcntl.flock(lease.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                return {"task_id": None, "outcome": "stopped",
                        "detail": "concurrent development launch holds the lease"}
            try:
                return self._run_once_locked()
            finally:
                fcntl.flock(lease.fileno(), fcntl.LOCK_UN)

    def _run_once_locked(self) -> dict[str, Any]:
        tasks = self._tasks()
        if any(self._detail(row).get("qwen_launch_pending")
               for task in tasks if (row := self.store.get(task.id))):
            return {"task_id": None, "outcome": "stopped",
                    "detail": "Qwen launch awaits independent verification"}
        completed = queue.completed_ids(self.done_path)
        task, row = self._select(tasks, completed)
        if task is None:
            return {"task_id": None, "outcome": "idle",
                    "detail": "no ready dependency-satisfied task"}
        if self.cpu_only and task.kind != "CPU":
            return {"task_id": task.id, "outcome": "stopped",
                    "detail": "unresolved non-CPU claim; inspect before starting CPU tasks"}
        if row is None:
            baseline = self._snapshot()
            if not self.store.claim(task, baseline["head"]):
                if self.store.get(task.id) is None:
                    return {"task_id": task.id, "outcome": "blocked",
                            "detail": "claim refused and no ledger row exists"}
                return self._block(task.id, "claim refused: changed hash or "
                                   "unresolved claim")
            self._update(task.id, phase="claimed",
                         detail=json.dumps({"baseline": baseline}))
            row = self.store.get(task.id) or {}
        return self._advance(task, row)

    def run_until_idle(self, max_tasks: int | None = None) -> list[dict]:
        results: list[dict] = []
        limit = max_tasks if max_tasks is not None else max(8, 4 * len(self._tasks()))
        for _ in range(limit):
            result = self.run_once()
            results.append(result)
            if self.cpu_only:
                print(f"[CPU] {result.get('task_id') or '-'}: "
                      f"{result['outcome']} {str(result.get('detail', ''))[:250]}",
                      file=sys.stderr, flush=True)
            if result["outcome"] in {"idle", "stopped"}:
                break
        return results

    # -- phase machine ------------------------------------------------------

    def _advance(self, task: queue.Task, row: dict) -> dict:
        for _ in range(MAX_STEPS):
            phase = row.get("phase")
            if phase == "claimed":
                next_row = self._implement(task, row)
            elif phase == "working":
                next_row = self._resume(task, row)
            elif phase == "verifying":
                next_row = self._prove(task, row)
            elif phase == "reviewing":
                next_row = self._review(task, row)
            elif phase == "committing":
                next_row = self._commit(task, row)
            elif phase == "tracking":
                return self._track(task, row)
            elif phase == "complete":
                if task.id in queue.completed_ids(self.done_path):
                    return {"task_id": task.id, "outcome": "recovered",
                            "detail": "already complete"}
                return self._block(task.id, "ledger says complete but DONE row is missing")
            else:
                return {"task_id": task.id, "outcome": "blocked",
                        "detail": row.get("detail") or "blocked"}
            if isinstance(next_row, dict):
                return next_row
            row = self.store.get(task.id) or {}
        return self._block(task.id, "phase machine exceeded its step budget")

    # -- implementation -----------------------------------------------------

    def _prompt(self, task: queue.Task, extra: str = "") -> str:
        return build_session_instructions(
            task, self.root,
            serena=self.serena(task), memory=self.memory(task), extra=extra)

    def _session_callback(self, task_id: str, attempt: int):
        def record(session_id: str) -> None:
            self._update(task_id, phase="working", session_id=session_id,
                         attempts=attempt)
        return record

    def _implement(self, task: queue.Task, row: dict, extra: str = "") -> dict | None:
        baseline = self._baseline(row)
        changed = self._changed_since(baseline)
        if changed:
            return self._block(task.id, "unexpected changes before dispatch: "
                               + ", ".join(changed))
        attempt = int(row.get("attempts") or 1)
        if attempt > MAX_SESSIONS:
            return self._block(task.id, "session budget exhausted")
        if task.kind == "GPU":
            return self._gpu(task, row)
        return self._dispatch_implementer(task, row, attempt, extra)

    def _dispatch_implementer(self, task: queue.Task, row: dict, attempt: int,
                              extra: str) -> dict | None:
        model = self._worker_model()
        provider = self._provider(model)
        self._update(task.id, phase="working", attempts=attempt)
        result = self.dispatch(self.root, model, self._prompt(task, extra),
                               "tf2hu-worker",
                               self._session_callback(task.id, attempt))
        self._merge_detail(task.id, token_usage=self._token_usage(result))
        if (result.status in {"quota", "unavailable"}
                and provider != self._provider(runtime.QWEN)):
            # A cloud provider outage is not a failed attempt: cool the
            # provider down and re-dispatch the same task on the same attempt,
            # falling back to Qwen.  Ollama never cools down (it is the
            # fallback, so cooling it would deadlock).
            self.store.provider_failure(provider,
                                        self.clock() + COOLDOWN_SECONDS,
                                        result.error or result.status)
            return self._dispatch_implementer(task, row, attempt, extra)
        if result.status != "ok":
            if attempt >= MAX_SESSIONS:
                return self._block(task.id, f"implementer failed: "
                                   f"{result.error or result.status}")
            return self._dispatch_implementer(task, row, attempt + 1,
                                              extra)
        baseline = self._baseline(self.store.get(task.id) or {})
        changed = self._changed_since(baseline)
        outside = self._outside(task, changed)
        if outside:
            return self._block(task.id, "scope violation: " + ", ".join(outside))
        if not changed:
            return self._block(task.id, "implementer reported success but changed nothing")
        self._update(task.id, phase="verifying")
        return None

    def _resume(self, task: queue.Task, row: dict) -> dict | None:
        """Reconcile an interrupted implementation without a duplicate writer."""

        try:
            baseline = self._baseline(row)
        except SupervisorError as exc:
            return self._block(task.id, str(exc))
        changed = self._changed_since(baseline)
        outside = self._outside(task, changed)
        if outside:
            return self._block(task.id, "scope violation after crash: "
                               + ", ".join(outside))
        session_id = row.get("session_id") or ""
        if session_id:
            verdict = self.cancel(self.root, session_id)
            if verdict.state != "confirmed":
                return self._block(
                    task.id, f"previous session is not confirmed stopped "
                    f"({verdict.state}); retain the lease and inspect manually")
            self._update(task.id, session_id="")
        if changed:
            self._update(task.id, phase="verifying")
            return None
        if task.kind == "GPU":
            return self._gpu(task, row)
        attempt = int(row.get("attempts") or 0)
        return self._dispatch_implementer(task, row, attempt + 1, "")

    # -- verification -------------------------------------------------------

    def _prove(self, task: queue.Task, row: dict) -> dict | None:
        command = task.verify
        if task.kind == "GPU" or not command or command == "-":
            self._merge_detail(task.id, verify="not applicable")
            self._update(task.id, phase="reviewing")
            return None
        proof = self.verify(self.root, command)
        proof = {**proof, "output": str(proof.get("output", ""))[-1500:]}
        self._merge_detail(task.id, proof=proof)
        if not proof.get("ok"):
            attempt = int(row.get("attempts") or 0)
            if attempt >= MAX_SESSIONS:
                return self._block(task.id, "verification failed after repairs",
                                   exit_code=proof.get("exit_code"))
            evidence = ("\nThe controller ran the verification command and it "
                        f"failed (exit {proof.get('exit_code')}):\n"
                        + str(proof.get("output", ""))[-FORWARD_CAP:])
            self._update(task.id, phase="working", session_id="")
            return self._dispatch_implementer(task, row, attempt + 1, evidence)
        self._update(task.id, phase="reviewing")
        return None

    def _diff(self, task: queue.Task, row: dict) -> str:
        diff = self._text(["diff", "--", *task.scope])
        untracked = self._text(["ls-files", "--others", "--exclude-standard",
                                "--", *task.scope])
        return diff + ("\nNew files: " + untracked.strip() if untracked.strip() else "")

    def _review(self, task: queue.Task, row: dict) -> dict | None:
        if task.kind == "GPU":
            self._update(task.id, phase="committing")
            return None
        model = self._worker_model()
        prompt = (
            f"Read-only review of task {task.id} in {self.root}.\n"
            f"What: {task.what}\nScope: {', '.join(task.scope)}\n"
            f"Verification evidence: {row.get('detail')}\n"
            f"Diff (bounded excerpt):\n"
            f"{_cap_excerpt(self._diff(task, row), FORWARD_CAP)}\n"
            "Report blocking correctness or scope findings. End with a final "
            "line that is exactly REVIEW_APPROVED or REVIEW_CHANGES_REQUIRED."
        )
        result = self.review(self.root, model, prompt, None)
        provider = self._provider(model)
        if (result.status in {"quota", "unavailable"}
                and provider != self._provider(runtime.QWEN)):
            # A cloud provider outage is not a review finding: cool the
            # provider down and re-review on Qwen instead of spending one of
            # the card's repair attempts.
            self.store.provider_failure(provider,
                                        self.clock() + COOLDOWN_SECONDS,
                                        result.error or result.status)
            return self._review(task, row)
        lines = [line.strip() for line in (result.text or "").splitlines()
                 if line.strip()]
        approved = (result.status == "ok" and bool(lines)
                    and lines[-1] == "REVIEW_APPROVED")
        if not approved:
            attempt = int(row.get("attempts") or 0)
            verdict = result.error or (lines[-1] if lines else result.status)
            if attempt >= MAX_SESSIONS:
                return self._block(task.id, f"review not approved: {verdict}")
            self._merge_detail(task.id, review=(result.text or "")[:1500])
            self._update(task.id, phase="working", session_id="")
            evidence = ("\nThe independent reviewer requested changes:\n"
                        + (result.text or "")[:FORWARD_CAP])
            return self._dispatch_implementer(task, row, attempt + 1, evidence)
        self._update(task.id, phase="committing")
        return None

    # -- git and trackers ---------------------------------------------------

    def _lease(self):
        path = self.root / "state/dev_git.lock"
        path.parent.mkdir(parents=True, exist_ok=True)
        handle = path.open("a+")
        try:
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            handle.close()
            return None
        return handle

    def _commit(self, task: queue.Task, row: dict) -> dict | None:
        baseline = self._baseline(row)
        changed = self._changed_since(baseline)
        outside = self._outside(task, changed)
        if outside:
            return self._block(task.id, "scope violation before commit: "
                               + ", ".join(outside))
        head = self._text(["rev-parse", "HEAD"]).strip()
        if not changed:
            if task.kind == "GPU" or head != baseline.get("head"):
                self._update(task.id, phase="tracking")
                return None
            return self._block(task.id, "nothing to commit for this task")
        lease = self._lease()
        if lease is None:
            return {"task_id": task.id, "outcome": "stopped",
                    "detail": "another commit holds the git lease"}
        try:
            added = self.git(self.root, ["add", "--", *changed])
            if added.returncode:
                return self._block(task.id, f"git add failed: {added.stderr.strip()}")
            committed = self.git(self.root, ["commit", "-m",
                                             f"{task.id}: {task.what}",
                                             "--", *changed])
            if committed.returncode:
                return self._block(task.id, f"git commit failed: "
                                   f"{committed.stderr.strip()}")
            commit = self._text(["rev-parse", "HEAD"]).strip()
            self._update(task.id, phase="tracking", commit_id=commit)
        finally:
            fcntl.flock(lease.fileno(), fcntl.LOCK_UN)
            lease.close()
        return None

    @staticmethod
    def _proof_cell(task: queue.Task, commit: str, row: dict) -> str:
        detail = {}
        try:
            detail = json.loads(row.get("detail") or "{}")
        except json.JSONDecodeError:
            pass
        proof = detail.get("proof")
        if isinstance(proof, dict):
            verdict = f"{proof.get('command')} -> exit {proof.get('exit_code')}"
        else:
            verdict = "GPU job: " + str(detail.get("job", {}).get("status"))
        cell = f"{commit}; {verdict}"
        return cell.replace("|", "\\|").replace("\n", " ")

    @classmethod
    def _done_text(cls, done: str, task: queue.Task, commit: str, row: dict) -> str:
        lines = done.splitlines()
        row_text = (task.raw_row[:-1].rstrip()
                    + f" {cls._proof_cell(task, commit, row)} |")
        if PROOF_SECTION not in lines:
            lines += ["", "---", "", PROOF_SECTION, "", PROOF_HEADER, PROOF_RULE]
        start = lines.index(PROOF_SECTION)
        header = next((i for i in range(start, len(lines))
                       if lines[i].startswith("| ID |")), None)
        if header is None:
            raise SupervisorError("DONE.md proven table header is missing")
        end = header + 1
        while end < len(lines) and lines[end].startswith("|"):
            end += 1
        lines.insert(end, row_text)
        return "\n".join(lines) + "\n"

    def _track(self, task: queue.Task, row: dict) -> dict:
        if task.id in queue.completed_ids(self.done_path):
            # The tracker commit already landed: persist the recoverable
            # checkpoint before the task is marked complete.
            checkpoint = self._checkpoint(task.id, row.get("commit_id") or "")
            self._merge_detail(task.id, checkpoint=checkpoint)
            self._update(task.id, phase="complete")
            return {"task_id": task.id, "outcome": "recovered",
                    "detail": "already in DONE"}
        work = self.work_path.read_text(encoding="utf-8")
        if task.raw_row not in work.splitlines():
            return self._block(task.id, "WORK row changed since the task was claimed")
        commit = row.get("commit_id") or self._text(["rev-parse", "HEAD"]).strip()
        done_original = self.done_path.read_text(encoding="utf-8")
        previous_head = self._text(["rev-parse", "HEAD"]).strip()
        done = self._done_text(done_original, task, commit, row)
        remaining = "\n".join(line for line in work.splitlines()
                              if line != task.raw_row) + "\n"
        lease = self._lease()
        if lease is None:
            return {"task_id": task.id, "outcome": "stopped",
                    "detail": "another commit holds the git lease"}
        try:
            self.work_path.write_text(remaining, encoding="utf-8")
            self.done_path.write_text(done, encoding="utf-8")
            added = self.git(self.root, ["add", "--", "WORK.md", "DONE.md"])
            if added.returncode:
                self.work_path.write_text(work, encoding="utf-8")
                self.done_path.write_text(done_original, encoding="utf-8")
                return self._block(task.id, f"git add failed: {added.stderr.strip()}")
            committed = self.git(self.root, ["commit", "-m",
                                             f"{task.id}: record verified completion",
                                             "--", "WORK.md", "DONE.md"])
            if committed.returncode:
                if self._text(["rev-parse", "HEAD"]).strip() != previous_head:
                    return self._block(task.id, "tracker commit outcome unknown; "
                                       "inspect the repository before retrying")
                self.work_path.write_text(work, encoding="utf-8")
                self.done_path.write_text(done_original, encoding="utf-8")
                return self._block(task.id, f"tracker commit failed: "
                                   f"{committed.stderr.strip()}")
            tracker = self._text(["rev-parse", "HEAD"]).strip()
            # Persist the recoverable checkpoint (task ID, session ID,
            # verification result, code commit) before the row is marked
            # complete, so it is durable before the next task is attempted.
            checkpoint = self._checkpoint(task.id, commit)
            self._merge_detail(task.id, checkpoint=checkpoint)
            self._update(task.id, phase="complete", commit_id=tracker)
        finally:
            fcntl.flock(lease.fileno(), fcntl.LOCK_UN)
            lease.close()
        return {"task_id": task.id, "outcome": "done",
                "detail": f"{commit}; {tracker}"}

    # -- GPU ----------------------------------------------------------------

    def _gpu(self, task: queue.Task, row: dict) -> dict | None:
        command = (task.command or "").strip()
        if not command or command == "-":
            return self._block(task.id, "GPU card has no executable command")
        job = self.job(self.root, command)
        record = {"status": job.status, "returncode": job.returncode,
                  "error": job.error}
        if job.status != "ok":
            return self._block(task.id, f"GPU job {job.status}: {job.error}",
                               job=record)
        self._merge_detail(task.id, job=record, verify="not applicable")
        self._update(task.id, phase="committing")
        return None


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    modes = parser.add_mutually_exclusive_group(required=True)
    modes.add_argument("--status", action="store_true")
    modes.add_argument("--once", action="store_true")
    modes.add_argument("--until-idle", action="store_true")
    parser.add_argument("--max-tasks", type=int, default=None)
    parser.add_argument("--cpu-only", action="store_true",
                        help="only dispatch ready CPU cards; never run GPU/HUMAN cards")
    parser.add_argument("--approve-local", action="store_true",
                        help="owner authorizes unattended local-model work for this invocation")
    parser.add_argument("--orchestrator", required=True,
                        help="exact orchestrator model ID, or 'local' for Qwen-only")
    parser.add_argument("--root", default=str(Path(__file__).resolve().parent.parent))
    args = parser.parse_args(argv)
    if args.orchestrator == "local" and not args.status and not args.approve_local:
        parser.error("local autonomous work requires --approve-local")
    if args.cpu_only and args.orchestrator != "local":
        parser.error("--cpu-only unattended mode currently requires --orchestrator local")
    supervisor = Supervisor(args.root, orchestrator=args.orchestrator,
                            cpu_only=args.cpu_only, approved=args.approve_local)

    def stop(signum, frame):  # owner stop wins; phases stay reconcilable
        supervisor.stopped = True

    previous = signal.signal(signal.SIGTERM, stop)
    try:
        if args.status:
            value: Any = supervisor.status()
        elif args.once:
            value = supervisor.run_once()
        else:
            value = supervisor.run_until_idle(args.max_tasks)
    finally:
        signal.signal(signal.SIGTERM, previous)
    print(json.dumps(value, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
