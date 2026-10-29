"""Fresh-session OpenCode execution, structured outcome classification and role routing.

The runtime owns no queue state.  It starts exactly one documented
``opencode run`` process per task with a fresh session, parses the CLI's
newline-delimited JSON events, and reports a classified :class:`AgentResult`.

The OpenCode CLI talks to a shared background service.  Killing the CLI process
group therefore does not stop server-owned work: on timeout this module
interrupts the reported session through ``opencode api post
/api/session/{id}/interrupt`` and confirms through ``opencode api get
/api/session/{id}`` that the session reached a terminal outcome before it
reports a reusable result.  Uncertainty is never reported as safety.  The same
cancel-and-verify path is used for KeyboardInterrupt and SIGTERM.

When the CLI stream exits cleanly but lacks a terminal ``step_finish`` (measured
on OpenCode v2.1.4), completion is confirmed through the server's ``GET
/api/session/{id}`` outcome: only ``succeeded`` becomes ``ok``,
``failed``/``interrupted`` keep their mapped status, and anything unconfirmed
or unreadable stays an error.  A stream that does carry a terminal
``step_finish`` is decided authoritatively by that event without any API call.

The stdout reader never calls user code: ``on_session`` is delivered on the
calling thread, because persistence objects (SQLite connections) belong to that
thread.  A checkpoint failure aborts the run and cancels the service session,
since an unpersisted session is untracked work.

``run_gpu_job`` executes one pre-scoped, shell-free GPU command under an
advisory lease, after unloading exactly the Qwen tag through Ollama's native
localhost API and refusing unaccounted compute processes.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import fcntl
import json
import os
from pathlib import Path
import queue
import re
import shlex
import signal
import subprocess
import threading
import time
from typing import Any, Callable, Protocol
import urllib.error
import urllib.request
from urllib.parse import quote

QWEN = os.environ.get("TF2HU_LOCAL_MODEL", "ollama/qwen3.8:27b-64k-mtp3")
DEEPSEEK = "opencode/deepseek-v4.1-flash-free#high"
DEFAULT_GPT = "openai/gpt-6-luna#medium"

# OpenAI orchestrator IDs observed in the live catalog: gpt-6, gpt-6.1, ...
# with the Astra/Sol/Luna codenames and only medium/high reasoning effort.
_ORCHESTRATOR = re.compile(r"openai/gpt-6(?:\.\d+)?-(?:astra|sol|luna)#(?:medium|high)")

# Types emitted by core/src/session/to-session-error.ts for a structured
# provider error.  These are authoritative; assistant prose is never inspected.
_QUOTA_TYPES = frozenset({
    "provider.quota",
    "provider.rate-limit",
    "provider.budget-limit",
    "provider.model-budget-limit",
    "provider.free-limit",
})
# Never treat a transient transport or timeout failure as quota exhaustion,
# even if its structured message happens to mention a quota code.
_NON_QUOTA_TYPES = frozenset({"provider.transport", "provider.timeout"})
# Conservative connectivity-failure detection: a structured provider.transport
# error, or an anchored "Transport: <code>" message.  Bare timeouts, 5xx,
# quota codes, truncated output and mixed sessionIDs never match and stay
# "error".
_TRANSPORT_RE = re.compile(
    r"^transport:\s*(?:ECONNREFUSED|ECONNRESET|ENOTFOUND|EAI_AGAIN|"
    r"ENETUNREACH|EHOSTUNREACH|ETIMEDOUT)(?=$|[\s:])",
    re.IGNORECASE)
_QUOTA_CODES = (
    "subscription_sharing_usage_limit_exceeded",
    "subscription_sharing_usage_unavailable",
    "usage_limit_exceeded",
    "rate_limit_exceeded",
    "rate_limit",
    "quota_exceeded",
    "insufficient_quota",
    "free_usage_limit",
    "budgetlimit",
)

_TERMINAL_REASONS = frozenset({"stop", "end-turn", "end_turn", "completed", "complete"})
_TRUNCATED_REASONS = frozenset({"length", "max-tokens", "max_tokens"})
_FAILED_REASONS = frozenset({"content-filter", "content_filter", "aborted", "error"})
# Events that start or continue work and therefore invalidate an earlier stop.
_ACTIVITY_EVENTS = frozenset({"step_start", "tool_use", "reasoning"})
# Session.Info records one of these at time.idle; absent means still running.
_TERMINAL_OUTCOMES = frozenset({"succeeded", "failed", "interrupted"})

_LOG_LIMIT = 64_000
_TIMEOUT_GRACE = 5.0
_API_TIMEOUT = 20.0
_CANCEL_POLLS = 5
_CANCEL_POLL_INTERVAL = 0.2
# Caller-thread polling interval for live checkpoint delivery.
_TICK_INTERVAL = 0.05
# Distinguishes "no handler installed" from a handler reported as None.
_UNSET = object()


@dataclass(frozen=True)
class AgentResult:
    """Outcome of one fresh-session agent run.

    ``cancel`` is ``not_required`` for a completed run, ``confirmed`` when a
    timed-out or aborted server session was interrupted and verified inactive,
    and ``unconfirmed``/``unsafe`` when the controller must retain the lease.
    ``status`` is ``ok``, ``quota``, ``unavailable``, ``timeout``,
    ``interrupted`` or ``error``.
    """

    session_id: str
    status: str
    text: str
    error: str
    cancel: str = "not_required"

    @property
    def retain_lease(self) -> bool:
        """True when cancellation is not verified, so the lease must be kept."""

        return self.cancel in {"unconfirmed", "unsafe"}


@dataclass(frozen=True)
class CancelResult:
    """Server-session cancellation state: confirmed | unconfirmed | unsafe."""

    state: str
    detail: str = ""


class _Completed(Protocol):
    returncode: int
    stdout: str
    stderr: str


class _ProcessRunner(Protocol):
    def __call__(self, cmd: list[str], *, cwd: Path, env: dict[str, str],
                 timeout: float) -> _Completed: ...


class _CancelSession(Protocol):
    def __call__(self, root: Path, session_id: str) -> CancelResult: ...


class _Api(Protocol):
    def __call__(self, root: Path, method: str,
                 path: str) -> tuple[str | None, str]: ...


class _RunInterrupted(Exception):
    """A CLI run aborted before exit; partial output is retained."""

    def __init__(self, cause: BaseException, stdout: str, stderr: str) -> None:
        super().__init__(f"{type(cause).__name__}: {cause}")
        self.cause = cause
        self.stdout = stdout
        self.stderr = stderr


class _CheckpointFailed(Exception):
    """The ``on_session`` callback failed, so the session is untracked."""

    def __init__(self, session_id: str, error: BaseException) -> None:
        super().__init__(str(error))
        self.session_id = session_id
        self.cause = error


class _Aborted(BaseException):
    """Raised from the SIGTERM handler to unwind an active run."""


def validate_orchestrator(model: str) -> str:
    """Return the model if it is an allowed orchestrator role, else raise."""

    if model == DEEPSEEK:
        return model
    if isinstance(model, str) and _ORCHESTRATOR.fullmatch(model):
        return model
    raise ValueError(f"unsupported orchestrator model: {model!r}")


def cloud_worker(orchestrator: str) -> str:
    """Return the cloud worker for the orchestrator, never the same provider."""

    validate_orchestrator(orchestrator)
    if orchestrator == DEEPSEEK:
        return DEFAULT_GPT
    return DEEPSEEK


def interrupt_session(root: Path, session_id: str, *, api: _Api | None = None) -> CancelResult:
    """Interrupt a persisted service session and verify it is no longer active.

    This is the public recovery entry point for a controller that persisted a
    session ID through ``on_session`` and later lost the CLI (or crashed).
    """

    return _interrupt_and_verify(root, session_id, api=api)


def run_agent(root: Path, model: str, prompt: str, *, agent: str = "tf2hu-worker",
              timeout: float = 1800, runner: _ProcessRunner | None = None,
              on_session: Callable[[str], None] | None = None,
              cancel_session: _CancelSession | None = None,
              session_outcome: Callable[[Path, str], str | None] | None = None
              ) -> AgentResult:
    """Run one fresh OpenCode session rooted at *root* and classify its outcome.

    ``runner`` is an optional subprocess boundary with the signature
    ``runner(cmd, *, cwd, env, timeout)`` returning ``returncode/stdout/stderr``.
    The default boundary starts the CLI in its own process group, streams stdout
    and kills that whole group when the run ends abnormally.

    ``on_session`` is delivered on the calling thread (never the stdout reader)
    once per live session, before the CLI exits when the stream reports it.  A
    callback failure aborts the run and cancels the service session, because an
    unpersisted session is untracked work.

    ``cancel_session`` is an optional ``cancel_session(root, session_id) ->
    CancelResult`` seam; the default interrupts and verifies through the
    documented ``opencode api`` endpoints.  Timeout, KeyboardInterrupt and
    SIGTERM all take that path, and ``AgentResult.retain_lease`` states whether
    the lease must be kept.  SIGTERM is intercepted when the call runs on the
    main thread; a non-main-thread caller keeps the process default.

    ``session_outcome`` is an optional ``(root, session_id) -> outcome | None``
    seam used only when the stream exits cleanly without a terminal
    ``step_finish``; the default resolves the server's terminal outcome through
    ``opencode api get /api/session/{id}``.  Injected ``runner`` boundaries
    suppress the default probe so injected runs stay hermetic; the seam still
    runs when provided explicitly.
    """

    root = Path(root)
    env = _environment(root)
    cmd = [
        "opencode", "run",
        "--model", model,
        "--agent", agent,
        "--format", "json",
        prompt,
    ]
    if os.environ.get("TF2HU_CPU_AUTOPILOT") == "1":
        cmd.insert(-1, "--auto")  # explicit owner-authorized unattended run
    notified: set[str] = set()
    observed = {"session": ""}
    pending: queue.SimpleQueue[str] = queue.SimpleQueue()

    def deliver(session_id: str) -> None:
        # Caller thread only: SQLite connections are thread-bound.
        if not session_id or session_id in notified:
            return
        notified.add(session_id)
        if on_session is None:
            return
        try:
            on_session(session_id)
        except Exception as exc:
            _log(root, "ERROR", "session-callback", session=session_id,
                 error=str(exc))
            raise _CheckpointFailed(session_id, exc) from exc

    def drain() -> None:
        while True:
            try:
                session_id = pending.get_nowait()
            except queue.Empty:
                return
            deliver(session_id)

    def record(line: str) -> None:
        session_id = _session_from_line(line)
        if not session_id:
            return
        if not observed["session"]:
            observed["session"] = session_id
        pending.put(session_id)

    def checkpoint(session_id: str) -> AgentResult | None:
        try:
            deliver(session_id)
        except _CheckpointFailed as exc:
            return AgentResult(
                exc.session_id, "error", "",
                f"session checkpoint callback failed: {exc.cause}; the run was "
                "not persisted and must not be tracked.",
                cancel="not_required")
        return None

    def checkpoint_quietly(session_id: str) -> None:
        try:
            deliver(session_id)
        except _CheckpointFailed:
            pass  # The session is cancelled below either way.

    previous_term = _install_sigterm()
    _log(root, "INFO", "start", model=model, agent=agent, timeout=int(timeout))
    try:
        try:
            if runner is None:
                completed = _run_group(cmd, cwd=root, env=env, timeout=timeout,
                                       on_line=record, on_tick=drain)
            else:
                completed = runner(cmd, cwd=root, env=env, timeout=timeout)
        except subprocess.TimeoutExpired as exc:
            stdout = _as_text(exc.output)
            stderr = _as_text(exc.stderr)
            _log_streams(root, stdout, stderr)
            parsed = _parse(stdout)
            session_id = parsed.session_id or observed["session"]
            checkpoint_quietly(session_id)
            _log(root, "WARN", "timeout", session=session_id,
                 timeout=int(timeout))
            return _abort_result(
                root, parsed, session_id,
                f"opencode run exceeded {timeout:g}s", "timeout",
                cancel_session)
        except _RunInterrupted as exc:
            _log_streams(root, exc.stdout, exc.stderr)
            parsed = _parse(exc.stdout)
            cause = exc.cause
            if isinstance(cause, _CheckpointFailed):
                session_id = cause.session_id
                reason = (f"session checkpoint callback failed: {cause.cause}; "
                          "the CLI group was terminated")
                status = "error"
            else:
                session_id = parsed.session_id or observed["session"]
                reason = (f"agent run aborted before the CLI exited "
                          f"({type(cause).__name__}: {cause}); the CLI group "
                          "was terminated")
                status = "interrupted"
            _log(root, "WARN", "aborted", session=session_id, reason=reason)
            return _abort_result(root, parsed, session_id, reason, status,
                                 cancel_session)
        except (KeyboardInterrupt, _Aborted) as exc:
            # Injected runner boundaries never stream, so no session may be known.
            reason = f"agent run aborted ({type(exc).__name__}: {exc})"
            _log(root, "WARN", "aborted", session=observed["session"],
                 reason=reason)
            return _abort_result(root, _Parsed(), observed["session"], reason,
                                 "interrupted", cancel_session)
        except OSError as exc:
            _log(root, "ERROR", "launch-failed", error=str(exc))
            return AgentResult("", "error", "",
                               f"could not start opencode run: {exc}")

        stdout = _as_text(completed.stdout)
        stderr = _as_text(completed.stderr)
        _log_streams(root, stdout, stderr)
        server_outcome = _resolve_server_outcome(
            root, stdout,
            probe=(session_outcome is not None) or (runner is None),
            resolver=session_outcome)
        result = _classify(stdout, stderr, completed.returncode,
                           server_outcome=server_outcome)
        failure = checkpoint(result.session_id)
        if failure is not None:
            return failure
        _log(root, "INFO" if result.status == "ok" else "WARN", "finish",
             session=result.session_id, status=result.status,
             returncode=completed.returncode, cancel=result.cancel)
        return result
    finally:
        _restore_sigterm(previous_term)


def _install_sigterm() -> object:
    """Route SIGTERM through abort and service-session cancellation."""

    if threading.current_thread() is not threading.main_thread():
        return _UNSET
    previous = signal.getsignal(signal.SIGTERM)
    if previous == signal.SIG_IGN:
        return _UNSET

    def handler(signum: int, frame: Any) -> None:
        raise _Aborted("SIGTERM")

    try:
        signal.signal(signal.SIGTERM, handler)
    except (ValueError, OSError):
        return _UNSET
    return previous


def _restore_sigterm(previous: object) -> None:
    if previous is _UNSET:
        return
    handler = signal.SIG_DFL if previous is None else previous
    try:
        signal.signal(signal.SIGTERM, handler)
    except (ValueError, OSError, TypeError):
        pass


def _abort_result(root: Path, parsed: "_Parsed", session_id: str, reason: str,
                  status: str,
                  cancel_session: _CancelSession | None) -> AgentResult:
    """Cancel a possibly-live service session and state the lease verdict."""

    if parsed.mixed:
        _log(root, "ERROR", "cancel-unsafe", session=session_id,
             reason="mixed-session-ids")
        return AgentResult(
            session_id, "error", parsed.text,
            f"{reason}; UNSAFE: the output mixed multiple sessionIDs, so no "
            "single service session could be cancelled. Retain the lease; "
            "replacement is not allowed.",
            cancel="unsafe")
    if not session_id:
        _log(root, "ERROR", "cancel-unsafe", reason="no-session-id")
        return AgentResult(
            "", "error", parsed.text,
            f"{reason}; UNSAFE: no sessionID was reported, so the shared "
            "service may still be running this work. Retain the lease; "
            "replacement is not allowed.",
            cancel="unsafe")
    cancel = cancel_session or _interrupt_and_verify
    try:
        outcome = cancel(root, session_id)
    except Exception as exc:
        outcome = CancelResult("unconfirmed", f"cancel call failed: {exc}")
    if not isinstance(outcome, CancelResult) or outcome.state not in {
            "confirmed", "unconfirmed", "unsafe"}:
        outcome = CancelResult("unconfirmed", f"invalid cancel outcome: {outcome!r}")
    if outcome.state == "confirmed":
        _log(root, "INFO", "cancel-confirmed", session=session_id,
             detail=outcome.detail)
        return AgentResult(
            session_id, status, parsed.text,
            f"{reason}; session {session_id} was interrupted and confirmed "
            f"inactive ({outcome.detail})",
            cancel="confirmed")
    prefix = "UNSAFE" if outcome.state == "unsafe" else "UNCONFIRMED"
    _log(root, "ERROR", "cancel-failed", session=session_id,
         detail=outcome.detail, state=outcome.state)
    return AgentResult(
        session_id, "error", parsed.text,
        f"{reason}; {prefix}: could not confirm that session {session_id} is "
        f"inactive ({outcome.detail or 'no confirmation'}). "
        f"Retain the lease; replacement is not allowed.",
        cancel=outcome.state)


def _interrupt_and_verify(root: Path, session_id: str,
                          api: _Api | None = None) -> CancelResult:
    """Interrupt a service session and verify it reached a terminal outcome."""

    quoted = quote(session_id, safe="")
    interrupt_path = f"/api/session/{quoted}/interrupt"
    session_path = f"/api/session/{quoted}"
    post_body, post_error = _api_request(root, "post", interrupt_path, api)
    details: list[str] = []
    if post_body is None:
        details.append(f"interrupt failed: {post_error}")
    else:
        try:
            payload = json.loads(post_body)
        except json.JSONDecodeError:
            payload = None
        if isinstance(payload, dict) and "interrupted" in payload:
            details.append(f"interrupt-response interrupted={payload['interrupted']}")
        else:
            details.append("interrupt response unreadable")
    # This runtime always starts a fresh session (never --session/--continue),
    # so there is no stale prior outcome: an absent outcome means the fresh
    # execution is still active, and a terminal outcome is real confirmation.
    for attempt in range(_CANCEL_POLLS):
        body, error = _api_request(root, "get", session_path, api)
        if body is None:
            details.append(f"status check failed: {error}")
        else:
            try:
                payload = json.loads(body)
            except json.JSONDecodeError:
                payload = None
            info = payload.get("data") if isinstance(payload, dict) else None
            if not isinstance(info, dict):
                info = payload if isinstance(payload, dict) else {}
            outcome = info.get("outcome")
            if outcome in _TERMINAL_OUTCOMES:
                return CancelResult(
                    "confirmed", f"session terminal outcome={outcome}")
            details.append("session still active (no terminal outcome)")
        if attempt + 1 < _CANCEL_POLLS:
            time.sleep(_CANCEL_POLL_INTERVAL)
    return CancelResult("unconfirmed", "; ".join(dict.fromkeys(details)))


def _api_request(root: Path, method: str, path: str,
                 api: _Api | None = None) -> tuple[str | None, str]:
    if api is not None:
        return api(root, method, path)
    try:
        completed = _run_group(
            ["opencode", "api", method, path],
            cwd=root, env=_environment(root), timeout=_API_TIMEOUT)
    except subprocess.TimeoutExpired:
        return None, f"API request timed out after {_API_TIMEOUT:g}s"
    except OSError as exc:
        return None, f"could not run opencode api: {exc}"
    if completed.returncode != 0:
        detail = (completed.stderr or completed.stdout or "").strip()
        return None, f"opencode api exited {completed.returncode}: {detail}"
    return completed.stdout, ""


class _Parsed:
    __slots__ = ("session_id", "session_ids", "texts", "events", "errors",
                 "terminal", "truncated")

    def __init__(self) -> None:
        self.session_id = ""
        self.session_ids: set[str] = set()
        self.texts: list[str] = []
        self.events = 0
        self.errors: list[dict[str, Any]] = []
        self.terminal = False
        self.truncated = False

    @property
    def text(self) -> str:
        return "\n".join(self.texts)

    @property
    def mixed(self) -> bool:
        return len(self.session_ids) > 1


def _parse(stdout: str) -> _Parsed:
    parsed = _Parsed()
    for line in stdout.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            event = json.loads(line)
        except json.JSONDecodeError:
            continue
        if not isinstance(event, dict):
            continue
        parsed.events += 1
        session = event.get("sessionID")
        if not session and isinstance(event.get("part"), dict):
            session = event["part"].get("sessionID")
        if isinstance(session, str) and session:
            parsed.session_ids.add(session)
            if not parsed.session_id:
                parsed.session_id = session
        kind = event.get("type")
        part = event.get("part") if isinstance(event.get("part"), dict) else {}
        if kind in _ACTIVITY_EVENTS:
            parsed.terminal = False
        if kind == "text":
            value = part.get("text")
            if isinstance(value, str) and value:
                parsed.texts.append(value)
        elif kind == "error":
            error = event.get("error")
            parsed.errors.append(error if isinstance(error, dict) else {"message": str(error)})
        elif kind == "step_finish":
            reason = str(part.get("reason") or "").lower()
            if reason in _TERMINAL_REASONS:
                parsed.terminal = True
            elif reason in _TRUNCATED_REASONS:
                parsed.terminal = False
                parsed.truncated = True
            elif reason in _FAILED_REASONS:
                parsed.terminal = False
                parsed.errors.append({
                    "type": "step.failed",
                    "message": f"agent step finished with reason={reason}",
                })
            else:
                parsed.terminal = False
    return parsed


def _default_session_outcome(root: Path, session_id: str) -> str | None:
    """Read the session outcome the server reports for *session_id*.

    Returns the raw outcome string (terminal or not) as reported by
    ``GET /api/session/{id}`` (inside ``data`` or at the top level); any
    probe failure or unreadable body resolves to ``None`` so the caller can
    state that completion was not confirmed.
    """

    quoted = quote(session_id, safe="")
    body, _error = _api_request(root, "get", f"/api/session/{quoted}")
    if body is None:
        return None
    try:
        payload = json.loads(body)
    except json.JSONDecodeError:
        return None
    info = payload.get("data") if isinstance(payload, dict) else None
    if not isinstance(info, dict):
        info = payload if isinstance(payload, dict) else {}
    outcome = info.get("outcome")
    return outcome if isinstance(outcome, str) else None


def _resolve_server_outcome(root: Path, stdout: str, *, probe: bool,
                            resolver: Callable[[Path, str], str | None] | None
                            ) -> str | None:
    """Resolve a server session outcome for a stream lacking a terminal event.

    The stream alone decides every run that carries a terminal
    ``step_finish``: the probe never fires for such output, so no API request
    is made.  When the probe does fire, any resolver failure resolves to
    ``None``; uncertainty is never reported as success.
    """

    parsed = _parse(stdout)
    if not (probe and not parsed.terminal and parsed.session_id):
        return None
    look_up = resolver or _default_session_outcome
    try:
        outcome = look_up(root, parsed.session_id)
    except Exception as exc:
        _log(root, "WARN", "server-outcome", detail=f"probe failed: {exc}")
        return None
    if outcome is None:
        _log(root, "WARN", "server-outcome",
             detail="no terminal outcome reported")
    else:
        _log(root, "INFO", "server-outcome", outcome=outcome)
    return outcome


def _classify(stdout: str, stderr: str, returncode: int | None,
              *, server_outcome: str | None = None) -> AgentResult:
    parsed = _parse(stdout)
    if parsed.events == 0:
        return AgentResult("", "error", "", "opencode produced no structured output")
    if parsed.mixed:
        return AgentResult(parsed.session_id, "error", parsed.text,
                           "mixed sessionIDs in structured agent output: "
                           + ", ".join(sorted(parsed.session_ids)))
    for error in parsed.errors:
        if _is_unavailable(error):
            return AgentResult(parsed.session_id, "unavailable", parsed.text,
                               _error_text(error))
    for error in parsed.errors:
        if _is_quota(error):
            return AgentResult(parsed.session_id, "quota", parsed.text,
                               _error_text(error))
    if parsed.errors:
        return AgentResult(parsed.session_id, "error", parsed.text,
                           _error_text(parsed.errors[0]))
    if parsed.truncated:
        return AgentResult(parsed.session_id, "error", parsed.text,
                           "truncated agent output (finish reason=length)")
    if returncode != 0:
        return AgentResult(parsed.session_id, "error", parsed.text,
                           f"opencode exited with status {returncode}")
    if not parsed.terminal:
        # The stream carries no terminal step_finish: the server's session
        # outcome is the completion evidence.  Every stream-level failure above
        # already returned, so only a clean-exit stream reaches this branch.
        if server_outcome == "succeeded":
            if not parsed.session_id:
                return AgentResult("", "error", parsed.text,
                                   "no sessionID in structured agent output")
            if not parsed.text:
                return AgentResult(parsed.session_id, "error", "",
                                   "agent output contained no assistant text")
            return AgentResult(parsed.session_id, "ok", parsed.text, "")
        if server_outcome == "failed":
            return AgentResult(parsed.session_id, "error", parsed.text,
                               "no final terminal step_finish in agent output "
                               "and the server reported outcome=failed")
        if server_outcome == "interrupted":
            return AgentResult(parsed.session_id, "interrupted", parsed.text,
                               "no final terminal step_finish in agent output "
                               "and the server reported outcome=interrupted")
        return AgentResult(parsed.session_id, "error", parsed.text,
                           "no final terminal step_finish in agent output and "
                           "the server could not confirm completion")
    if not parsed.session_id:
        return AgentResult("", "error", parsed.text,
                           "no sessionID in structured agent output")
    if not parsed.text:
        return AgentResult(parsed.session_id, "error", "",
                           "agent output contained no assistant text")
    return AgentResult(parsed.session_id, "ok", parsed.text, "")


def _is_unavailable(error: dict[str, Any]) -> bool:
    """True only for a provider connectivity failure, never quota or timeout."""
    kind = str(error.get("type") or "").strip().lower()
    if kind in _QUOTA_TYPES or kind == "provider.timeout":
        # A structured quota/timeout event keeps its own status whatever its
        # message claims.
        return False
    if kind == "provider.transport":
        return True
    return bool(_TRANSPORT_RE.search(str(error.get("message") or "").strip()))


def _is_quota(error: dict[str, Any]) -> bool:
    kind = str(error.get("type") or "").lower()
    if kind in _NON_QUOTA_TYPES:
        return False
    if kind in _QUOTA_TYPES:
        return True
    status = error.get("status")
    if status == 429:
        return True
    response = error.get("response")
    body = response.get("body") if isinstance(response, dict) else ""
    haystack = " ".join((
        kind,
        str(error.get("code") or ""),
        str(error.get("message") or ""),
        str(body or ""),
    )).lower()
    return any(code in haystack for code in _QUOTA_CODES)


def _error_text(error: dict[str, Any]) -> str:
    message = str(error.get("message") or "").strip()
    if message:
        return message
    kind = str(error.get("type") or "unknown")
    return f"agent failed with structured error type={kind}"


def _session_from_line(line: str) -> str:
    try:
        event = json.loads(line)
    except json.JSONDecodeError:
        return ""
    if not isinstance(event, dict):
        return ""
    session = event.get("sessionID")
    if not session and isinstance(event.get("part"), dict):
        session = event["part"].get("sessionID")
    return session if isinstance(session, str) and session else ""


def _run_group(cmd: list[str], *, cwd: Path, env: dict[str, str],
               timeout: float, on_line: Callable[[str], None] | None = None,
               on_tick: Callable[[], None] | None = None) -> _Completed:
    """Run *cmd* in its own process group with bounded, interruptible waiting.

    ``on_tick`` runs on the calling thread while the child is alive, which is
    where checkpoint delivery belongs; it may raise to abort the run.
    """

    process = subprocess.Popen(
        cmd, cwd=str(cwd), env=env, stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
        bufsize=1, start_new_session=True,
    )
    stdout: list[str] = []
    stderr: list[str] = []

    def pump(stream: Any, sink: list[str],
             callback: Callable[[str], None] | None = None) -> None:
        try:
            for line in stream:
                sink.append(line)
                if callback is not None:
                    try:
                        callback(line)
                    except Exception:
                        pass
        except (OSError, ValueError):
            pass
        finally:
            try:
                stream.close()
            except OSError:
                pass

    readers = [
        threading.Thread(target=pump, args=(process.stdout, stdout, on_line),
                         daemon=True),
        threading.Thread(target=pump, args=(process.stderr, stderr), daemon=True),
    ]
    for reader in readers:
        reader.start()

    def reap() -> None:
        for reader in readers:
            reader.join(_TIMEOUT_GRACE)

    try:
        _wait_bounded(process, timeout, on_tick)
    except subprocess.TimeoutExpired:
        # The CLI is gone, but the shared service session is not: the caller
        # must interrupt/verify it separately.
        _terminate_group(process)
        reap()
        raise subprocess.TimeoutExpired(
            cmd, timeout, output="".join(stdout), stderr="".join(stderr))
    except BaseException as exc:
        # KeyboardInterrupt, SIGTERM or a failing checkpoint callback: the
        # child group must not outlive this call.
        _terminate_group(process)
        reap()
        raise _RunInterrupted(exc, "".join(stdout), "".join(stderr)) from exc
    reap()
    return _CompletedResult(process.returncode, "".join(stdout), "".join(stderr))


def _wait_bounded(process: subprocess.Popen, timeout: float,
                  on_tick: Callable[[], None] | None) -> None:
    if on_tick is None:
        process.wait(timeout=timeout)
        return
    deadline = time.monotonic() + timeout
    while True:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise subprocess.TimeoutExpired(process.args, timeout)
        try:
            process.wait(timeout=min(remaining, _TICK_INTERVAL))
            return
        except subprocess.TimeoutExpired:
            on_tick()


class _CompletedResult:
    __slots__ = ("returncode", "stdout", "stderr")

    def __init__(self, returncode: int, stdout: str, stderr: str) -> None:
        self.returncode = returncode
        self.stdout = stdout
        self.stderr = stderr


def _terminate_group(process: subprocess.Popen) -> None:
    # Always escalate the whole group: descendants may outlive the CLI leader.
    _signal_group(process.pid, signal.SIGTERM)
    try:
        process.wait(timeout=_TIMEOUT_GRACE)
    except subprocess.TimeoutExpired:
        pass
    _signal_group(process.pid, signal.SIGKILL)
    try:
        process.wait(timeout=_TIMEOUT_GRACE)
    except subprocess.TimeoutExpired:
        try:
            process.kill()
        except OSError:
            pass


def _signal_group(pid: int, signum: int) -> None:
    try:
        os.killpg(pid, signum)
    except (ProcessLookupError, PermissionError):
        pass


def _environment(root: Path) -> dict[str, str]:
    tmpdir = root / "thirdparty/tmp"
    tmpdir.mkdir(parents=True, exist_ok=True)
    env = os.environ.copy()
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    env["PYTHONPATH"] = str(root)
    env["TMPDIR"] = str(tmpdir)
    return env


def _as_text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, bytes):
        return value.decode("utf-8", "replace")
    return str(value)


def _log_streams(root: Path, stdout: str, stderr: str) -> None:
    if stdout:
        _log(root, "INFO", "stdout", text=_clip(stdout))
    if stderr:
        _log(root, "INFO", "stderr", text=_clip(stderr))


def _clip(text: str) -> str:
    if len(text) <= _LOG_LIMIT:
        return text
    return text[:_LOG_LIMIT] + f"...[truncated {len(text) - _LOG_LIMIT} chars]"


def _log(root: Path, level: str, event: str, **fields: Any) -> None:
    stamp = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    parts = []
    for key, value in fields.items():
        text = str(value)
        if any(char.isspace() for char in text):
            text = json.dumps(text, ensure_ascii=False)
        parts.append(f"{key}={text}")
    line = f"[{stamp}] [agent_runtime] [RUN] [{level}] {event}"
    if parts:
        line += " " + " ".join(parts)
    try:
        with (root / "log.txt").open("a", encoding="utf-8") as handle:
            handle.write(line + "\n")
    except OSError:
        pass


# ---------------------------------------------------------------------------
# GPU lease and pre-scoped job execution
# ---------------------------------------------------------------------------

GPU_LOCK = "state/dev_gpu.lock"
_OLLAMA_HOST = "http://127.0.0.1:11434"
_OLLAMA_TIMEOUT = 30.0
_GPU_QUERY = ("nvidia-smi", "--query-compute-apps=pid,used_memory,process_name",
              "--format=csv,noheader,nounits")
_GPU_QUERY_TIMEOUT = 60.0
# If a shell were ever involved these would compose commands.  This runtime
# splits argv itself and never uses a shell, so they are rejected outright.
_SHELL_OPERATORS = frozenset({"|", "||", "&", "&&", ";", "<", ">", ">>",
                              "(", ")"})


@dataclass(frozen=True)
class JobResult:
    """Outcome of one pre-scoped GPU job.

    ``status`` is ``ok``, ``failed``, ``timeout``, ``busy`` (lease held
    elsewhere), ``contended`` (unaccounted GPU compute) or ``error`` (invalid
    command, failed/unknown unload response).  The lease is released once no job
    process remains and the model is never reloaded here: the next Qwen dispatch
    resumes it.  ``returncode`` is ``None`` when no job process produced one.
    """

    status: str
    returncode: int | None
    error: str = ""


class _OllamaApi(Protocol):
    def __call__(self, method: str, path: str,
                 payload: dict[str, Any] | None) -> tuple[int | None, str]: ...


class _LeaseBusy(Exception):
    """Another process holds the GPU lease."""


class _GpuLease:
    """Visible advisory lease over ``state/dev_gpu.lock``.

    The lock file is never deleted: its content is the owner record, and it is
    preserved untouched when acquisition is refused.
    """

    def __init__(self, path: Path) -> None:
        self.path = path
        self.handle: Any = None

    def acquire(self, command: list[str]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        handle = self.path.open("a+", encoding="utf-8")
        try:
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            handle.seek(0)
            owner = handle.read().strip()
            handle.close()
            raise _LeaseBusy(owner or "unknown owner") from None
        stamp = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        handle.seek(0)
        handle.truncate()
        handle.write(f"pid={os.getpid()} started={stamp} "
                     f"command={shlex.join(command)}\n")
        handle.flush()
        os.fsync(handle.fileno())
        self.handle = handle

    def release(self) -> None:
        handle, self.handle = self.handle, None
        if handle is None:
            return
        try:
            handle.seek(0)
            handle.truncate()
            handle.flush()
        except OSError:
            pass
        finally:
            try:
                fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
            finally:
                handle.close()


def _job_argv(command: str) -> list[str]:
    """Split *command* into argv without ever involving a shell."""

    if not isinstance(command, str) or not command.strip():
        raise ValueError("command must be a non-empty string")
    try:
        argv = shlex.split(command)
    except ValueError as exc:
        raise ValueError(f"could not split command: {exc}") from exc
    if not argv:
        raise ValueError("command must contain at least one argument")
    # Quote-aware operator detection: quoted metacharacters stay literal args.
    lexer = shlex.shlex(command, posix=True, punctuation_chars=";&|<>()")
    lexer.whitespace_split = True
    operators = sorted({token for token in lexer if token in _SHELL_OPERATORS})
    if operators:
        raise ValueError("command must not contain shell operators: "
                         + ", ".join(operators))
    for token in ("`", "$("):
        if token in command:
            raise ValueError(
                f"command must not contain shell substitution {token!r}")
    return argv


def _qwen_tag() -> str:
    provider, separator, tag = QWEN.partition("/")
    return tag if separator else provider


def _ollama_request(method: str, path: str,
                    payload: dict[str, Any] | None) -> tuple[int | None, str]:
    data = None if payload is None else json.dumps(payload).encode("utf-8")
    request = urllib.request.Request(
        _OLLAMA_HOST + path, data=data, method=method.upper(),
        headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=_OLLAMA_TIMEOUT) as response:
            return response.status, response.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as exc:
        try:
            body = exc.read().decode("utf-8", "replace")
        except OSError:
            body = ""
        return exc.code, body
    except (OSError, ValueError) as exc:
        return None, f"{type(exc).__name__}: {exc}"


def _ollama_call(api: _OllamaApi, method: str, path: str,
                 payload: dict[str, Any] | None) -> tuple[int | None, str]:
    try:
        result = api(method, path, payload)
    except Exception as exc:
        return None, f"API call failed: {exc}"
    if not isinstance(result, tuple) or len(result) != 2:
        return None, f"invalid API result: {result!r}"
    status, body = result
    if status is not None and not isinstance(status, int):
        return None, f"invalid API status: {status!r}"
    return status, _as_text(body)


def _json_object(text: str) -> dict[str, Any] | None:
    try:
        payload = json.loads(text)
    except (json.JSONDecodeError, TypeError):
        return None
    return payload if isinstance(payload, dict) else None


def _unload_qwen(root: Path, api: _OllamaApi) -> str:
    """Unload exactly the Qwen tag and verify it is absent from ``/api/ps``.

    Returns an empty string only when the unload response is known-good and no
    matching model remains loaded; any other outcome returns the reason.
    """

    tag = _qwen_tag()
    status, body = _ollama_call(api, "post", "/api/generate",
                                {"model": tag, "keep_alive": 0})
    if status is None:
        return f"could not unload {tag}: {body}"
    if status != 200:
        return f"unload of {tag} failed with HTTP {status}: {body[:200]}"
    payload = _json_object(body)
    if (payload is None or payload.get("done") is not True
            or "error" in payload):
        return (f"unrecognised /api/generate response for {tag}: "
                f"{body[:200] or '<empty>'}")
    status, body = _ollama_call(api, "get", "/api/ps", None)
    if status is None:
        return f"could not verify unload of {tag}: {body}"
    if status != 200:
        return f"/api/ps failed with HTTP {status}: {body[:200]}"
    payload = _json_object(body)
    models = payload.get("models") if payload is not None else None
    if not isinstance(models, list):
        return f"unrecognised /api/ps response: {body[:200] or '<empty>'}"
    for entry in models:
        if not isinstance(entry, dict):
            return f"unrecognised /api/ps model entry: {entry!r}"
        if tag in {entry.get("name"), entry.get("model")}:
            return (f"{tag} is still loaded after keep_alive=0; "
                    "refusing to start the job")
    _log(root, "INFO", "gpu-unloaded", model=tag)
    return ""


def _gpu_contenders(root: Path, runner: _ProcessRunner) -> tuple[list[str], str]:
    """Return rows of compute processes already owning the device, plus error."""

    try:
        completed = runner(list(_GPU_QUERY), cwd=root, env=_environment(root),
                           timeout=_GPU_QUERY_TIMEOUT)
    except subprocess.TimeoutExpired:
        return [], "nvidia-smi compute query timed out"
    except OSError as exc:
        return [], f"could not query GPU compute processes: {exc}"
    if completed.returncode != 0:
        detail = (completed.stderr or completed.stdout or "").strip()
        return [], (f"nvidia-smi compute query exited "
                    f"{completed.returncode}: {detail}")
    rows = [line.strip()
            for line in _as_text(completed.stdout).splitlines() if line.strip()]
    return rows, ""


def _execute_job(root: Path, argv: list[str], runner: _ProcessRunner,
                 timeout: float) -> JobResult:
    _log(root, "INFO", "gpu-job-exec", timeout=int(timeout))
    try:
        completed = runner(argv, cwd=root, env=_environment(root),
                           timeout=timeout)
    except subprocess.TimeoutExpired as exc:
        _log_streams(root, _as_text(exc.output), _as_text(exc.stderr))
        _log(root, "ERROR", "gpu-timeout", timeout=int(timeout))
        return JobResult(
            "timeout", None,
            f"GPU job exceeded {timeout:g}s; its process group was terminated.")
    except (OSError, ValueError) as exc:
        _log(root, "ERROR", "gpu-launch-failed", error=str(exc))
        return JobResult("error", None, f"could not start GPU job: {exc}")
    _log_streams(root, _as_text(completed.stdout), _as_text(completed.stderr))
    if completed.returncode == 0:
        _log(root, "INFO", "gpu-job-ok")
        return JobResult("ok", 0, "")
    _log(root, "WARN", "gpu-job-failed", returncode=completed.returncode)
    return JobResult("failed", completed.returncode,
                     f"GPU job exited with status {completed.returncode}")


def run_gpu_job(root: Path, command: str, *, timeout: float = 3600,
                runner: _ProcessRunner | None = None,
                ollama_api: _OllamaApi | None = None) -> JobResult:
    """Run one controller-scoped GPU job under the shared-device lease.

    The controller selects and materialises the job; this function only
    executes its argv (never a shell) in the repository with the repository
    environment.  Exactly the Qwen tag is unloaded and verified absent before
    any GPU work starts.  Unaccounted compute processes are refused, never
    killed, and other models are never stopped.  The lease is released once no
    job process remains; the model is not reloaded here.
    """

    root = Path(root)
    try:
        argv = _job_argv(command)
    except ValueError as exc:
        _log(root, "ERROR", "gpu-rejected", error=str(exc))
        return JobResult("error", None, f"invalid command: {exc}")
    api = ollama_api or _ollama_request
    run = runner or _run_group
    lease = _GpuLease(root / GPU_LOCK)
    try:
        lease.acquire(argv)
    except _LeaseBusy as exc:
        _log(root, "WARN", "gpu-busy", owner=exc)
        return JobResult(
            "busy", None,
            f"GPU lease is held by another job ({exc}); no job was started.")
    _log(root, "INFO", "gpu-start", command=shlex.join(argv))
    contenders: list[str] = []
    try:
        problem = _unload_qwen(root, api)
        if not problem:
            contenders, problem = _gpu_contenders(root, run)
            if contenders:
                problem = ("unaccounted GPU compute processes are still "
                           "running (not killed): " + " | ".join(contenders))
        if problem:
            _log(root, "ERROR", "gpu-refused", error=problem)
            status = "contended" if contenders else "error"
            return JobResult(status, None, problem)
        try:
            return _execute_job(root, argv, run, timeout)
        except _RunInterrupted as exc:
            if isinstance(exc.cause, KeyboardInterrupt):
                raise exc.cause from None
            _log(root, "ERROR", "gpu-aborted", error=str(exc))
            return JobResult("error", None, f"GPU job aborted: {exc}")
    finally:
        lease.release()
        _log(root, "INFO", "gpu-lease-released")

