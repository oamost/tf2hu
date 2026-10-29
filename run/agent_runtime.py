"""Fresh-session OpenCode execution, structured outcome classification and role routing.

The runtime owns no queue state.  It starts exactly one documented
``opencode run`` process per task with a fresh session, parses the CLI's
newline-delimited JSON events, and reports a classified :class:`AgentResult`.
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
from typing import Any, Callable, Protocol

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

_LOG_LIMIT = 64_000
_TIMEOUT_GRACE = 5.0


@dataclass(frozen=True)
class AgentResult:
    """Outcome of one fresh-session agent run."""

    session_id: str
    status: str  # ok | quota | error | timeout
    text: str
    error: str


class _Completed(Protocol):
    returncode: int
    stdout: str
    stderr: str


class _ProcessRunner(Protocol):
    def __call__(self, cmd: list[str], *, cwd: Path, env: dict[str, str],
                 timeout: float) -> _Completed: ...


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


def run_agent(root: Path, model: str, prompt: str, *, agent: str = "tf2hu-worker",
              timeout: float = 1800, runner: _ProcessRunner | None = None) -> AgentResult:
    """Run one fresh OpenCode session rooted at *root* and classify its outcome.

    ``runner`` is an optional subprocess boundary with the signature
    ``runner(cmd, *, cwd, env, timeout)`` returning ``returncode/stdout/stderr``.
    The default boundary starts the CLI in its own process group and kills that
    whole group on timeout, so no child (including a future GPU job) can escape.
    """

    root = Path(root)
    tmpdir = root / "thirdparty/tmp"
    tmpdir.mkdir(parents=True, exist_ok=True)
    env = os.environ.copy()
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    env["PYTHONPATH"] = str(root)
    env["TMPDIR"] = str(tmpdir)
    cmd = [
        "opencode", "run",
        "--model", model,
        "--agent", agent,
        "--format", "json",
        prompt,
    ]
    _log(root, "INFO", "start", model=model, agent=agent, timeout=int(timeout))
    execute = runner or _run_group
    try:
        completed = execute(cmd, cwd=root, env=env, timeout=timeout)
    except subprocess.TimeoutExpired as exc:
        stdout = _as_text(exc.output)
        stderr = _as_text(exc.stderr)
        _log_streams(root, stdout, stderr)
        parsed = _parse(stdout)
        _log(root, "WARN", "timeout", session=parsed.session_id, timeout=int(timeout))
        return AgentResult(parsed.session_id, "timeout", parsed.text,
                           f"opencode run exceeded {timeout:g}s and was terminated")
    except OSError as exc:
        _log(root, "ERROR", "launch-failed", error=str(exc))
        return AgentResult("", "error", "", f"could not start opencode run: {exc}")

    stdout = _as_text(completed.stdout)
    stderr = _as_text(completed.stderr)
    _log_streams(root, stdout, stderr)
    result = _classify(stdout, stderr, completed.returncode)
    _log(root, "INFO" if result.status == "ok" else "WARN", "finish",
         session=result.session_id, status=result.status,
         returncode=completed.returncode)
    return result


class _Parsed:
    __slots__ = ("session_id", "texts", "events", "errors", "terminal", "truncated")

    def __init__(self) -> None:
        self.session_id = ""
        self.texts: list[str] = []
        self.events = 0
        self.errors: list[dict[str, Any]] = []
        self.terminal = False
        self.truncated = False

    @property
    def text(self) -> str:
        return "\n".join(self.texts)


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
        if isinstance(session, str) and session and not parsed.session_id:
            parsed.session_id = session
        kind = event.get("type")
        part = event.get("part") if isinstance(event.get("part"), dict) else {}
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
                parsed.truncated = True
            elif reason in _FAILED_REASONS:
                parsed.errors.append({
                    "type": "step.failed",
                    "message": f"agent step finished with reason={reason}",
                })
    return parsed


def _classify(stdout: str, stderr: str, returncode: int | None) -> AgentResult:
    parsed = _parse(stdout)
    if parsed.events == 0:
        return AgentResult("", "error", "", "opencode produced no structured output")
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
                           "no terminal step_finish event in agent output")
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


def _run_group(cmd: list[str], *, cwd: Path, env: dict[str, str],
               timeout: float) -> _Completed:
    process = subprocess.Popen(
        cmd, cwd=str(cwd), env=env, stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
        start_new_session=True,
    )
    try:
        stdout, stderr = process.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        _terminate_group(process)
        try:
            stdout, stderr = process.communicate(timeout=_TIMEOUT_GRACE)
        except subprocess.TimeoutExpired:
            # A descendant that survived SIGKILL is holding the pipe open.
            for pipe in (process.stdout, process.stderr):
                try:
                    pipe.close()
                except OSError:
                    pass
            stdout, stderr = "", ""
        raise subprocess.TimeoutExpired(cmd, timeout, output=stdout, stderr=stderr)
    return _CompletedResult(process.returncode, stdout or "", stderr or "")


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
