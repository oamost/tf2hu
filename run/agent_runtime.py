"""Fresh-session OpenCode execution, structured outcome classification and role routing.

The runtime owns no queue state.  It starts exactly one documented
``opencode run`` process per task with a fresh session, parses the CLI's
newline-delimited JSON events, and reports a classified :class:`AgentResult`.

The OpenCode CLI talks to a shared background service.  Killing the CLI process
group therefore does not stop server-owned work: on timeout this module
interrupts the reported session through ``opencode api post
/api/session/{id}/interrupt`` and confirms through ``opencode api get
/api/session/{id}`` that the session reached a terminal outcome before it
reports a reusable result.  Uncertainty is never reported as safety.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import signal
import subprocess
import threading
import time
from typing import Any, Callable, Protocol
from urllib.parse import quote

QWEN = "ollama/qwen3.8:27b-64k-mtp3"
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


@dataclass(frozen=True)
class AgentResult:
    """Outcome of one fresh-session agent run.

    ``cancel`` is ``not_required`` for a completed run, ``confirmed`` when a
    timed-out server session was interrupted and verified inactive, and
    ``unconfirmed``/``unsafe`` when the controller must retain the lease.
    """

    session_id: str
    status: str  # ok | quota | error | timeout
    text: str
    error: str
    cancel: str = "not_required"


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
              cancel_session: _CancelSession | None = None) -> AgentResult:
    """Run one fresh OpenCode session rooted at *root* and classify its outcome.

    ``runner`` is an optional subprocess boundary with the signature
    ``runner(cmd, *, cwd, env, timeout)`` returning ``returncode/stdout/stderr``.
    The default boundary starts the CLI in its own process group, streams stdout
    so ``on_session`` can persist the session ID before work starts, and kills
    that whole group on timeout.

    ``on_session`` is called exactly once with the first live session ID; it is
    best-effort (an exception is logged).  ``cancel_session`` is an optional
    ``cancel_session(root, session_id) -> CancelResult`` seam used after timeout;
    the default interrupts and verifies through the documented ``opencode api``
    endpoints.  A timed-out run is only reported with ``cancel="confirmed"``.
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
    notified: set[str] = set()
    observed = {"session": ""}

    def notify(session_id: str) -> None:
        if not session_id or session_id in notified:
            return
        notified.add(session_id)
        if on_session is None:
            return
        try:
            on_session(session_id)
        except Exception as exc:  # Persistence must not break process cleanup.
            _log(root, "ERROR", "session-callback", session=session_id,
                 error=str(exc))

    def observe(line: str) -> None:
        session_id = _session_from_line(line)
        if session_id and not observed["session"]:
            observed["session"] = session_id
        notify(session_id)

    _log(root, "INFO", "start", model=model, agent=agent, timeout=int(timeout))
    try:
        if runner is None:
            completed = _run_group(cmd, cwd=root, env=env, timeout=timeout,
                                   on_line=observe)
        else:
            completed = runner(cmd, cwd=root, env=env, timeout=timeout)
    except subprocess.TimeoutExpired as exc:
        stdout = _as_text(exc.output)
        stderr = _as_text(exc.stderr)
        _log_streams(root, stdout, stderr)
        parsed = _parse(stdout)
        session_id = parsed.session_id or observed["session"]
        notify(session_id)
        _log(root, "WARN", "timeout", session=session_id, timeout=int(timeout))
        return _timeout_result(root, session_id, parsed, timeout, cancel_session)
    except OSError as exc:
        _log(root, "ERROR", "launch-failed", error=str(exc))
        return AgentResult("", "error", "", f"could not start opencode run: {exc}")

    stdout = _as_text(completed.stdout)
    stderr = _as_text(completed.stderr)
    _log_streams(root, stdout, stderr)
    result = _classify(stdout, stderr, completed.returncode)
    notify(result.session_id)
    _log(root, "INFO" if result.status == "ok" else "WARN", "finish",
         session=result.session_id, status=result.status,
         returncode=completed.returncode, cancel=result.cancel)
    return result


def _timeout_result(root: Path, session_id: str, parsed: "_Parsed", timeout: float,
                    cancel_session: _CancelSession | None) -> AgentResult:
    if parsed.mixed:
        _log(root, "ERROR", "cancel-unsafe", session=session_id,
             reason="mixed-session-ids")
        return AgentResult(session_id, "error", parsed.text,
                           "UNSAFE: timed-out output mixed multiple sessionIDs; "
                           "no single service session could be cancelled. "
                           "Retain the lease; replacement is not allowed.",
                           cancel="unsafe")
    if not session_id:
        _log(root, "ERROR", "cancel-unsafe", reason="no-session-id")
        return AgentResult("", "error", parsed.text,
                           "UNSAFE: the CLI timed out before reporting a sessionID, "
                           "so the shared service may still be running this work. "
                           "Retain the lease; replacement is not allowed.",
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
            session_id, "timeout", parsed.text,
            f"opencode run exceeded {timeout:g}s; session {session_id} was "
            f"interrupted and confirmed inactive ({outcome.detail})",
            cancel="confirmed")
    prefix = "UNSAFE" if outcome.state == "unsafe" else "UNCONFIRMED"
    _log(root, "ERROR", "cancel-failed", session=session_id,
         detail=outcome.detail, state=outcome.state)
    return AgentResult(
        session_id, "error", parsed.text,
        f"{prefix}: could not confirm that timed-out session {session_id} is "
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


def _classify(stdout: str, stderr: str, returncode: int | None) -> AgentResult:
    parsed = _parse(stdout)
    if parsed.events == 0:
        return AgentResult("", "error", "", "opencode produced no structured output")
    if parsed.mixed:
        return AgentResult(parsed.session_id, "error", parsed.text,
                           "mixed sessionIDs in structured agent output: "
                           + ", ".join(sorted(parsed.session_ids)))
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
        return AgentResult(parsed.session_id, "error", parsed.text,
                           "no final terminal step_finish in agent output")
    if not parsed.session_id:
        return AgentResult("", "error", parsed.text,
                           "no sessionID in structured agent output")
    if not parsed.text:
        return AgentResult(parsed.session_id, "error", "",
                           "agent output contained no assistant text")
    return AgentResult(parsed.session_id, "ok", parsed.text, "")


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
               timeout: float, on_line: Callable[[str], None] | None = None) -> _Completed:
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
    try:
        process.wait(timeout=timeout)
    except subprocess.TimeoutExpired:
        # The CLI is gone, but the shared service session is not: the caller
        # must interrupt/verify it separately.
        _terminate_group(process)
        for reader in readers:
            reader.join(_TIMEOUT_GRACE)
        raise subprocess.TimeoutExpired(
            cmd, timeout, output="".join(stdout), stderr="".join(stderr))
    for reader in readers:
        reader.join(_TIMEOUT_GRACE)
    return _CompletedResult(process.returncode, "".join(stdout), "".join(stderr))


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
