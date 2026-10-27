#!/usr/bin/env python3
"""Detached run lifecycle and attachable plain-terminal viewer."""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import importlib
import json
import os
from pathlib import Path
import signal
import sqlite3
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_PID_FILE = ROOT / "state/runner_pid.json"
DEFAULT_LOG_PATH = ROOT / "log.txt"
_CHILD_PROCESSES: dict[int, subprocess.Popen] = {}


def _log(path: str | Path, event: str, pid: int) -> None:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).isoformat(timespec="seconds")
    with target.open("a", encoding="utf-8") as output:
        output.write(f"[{stamp}] [runner] [RUNNER] [INFO] event={event} pid={pid}\n")


def _pid_alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except (ProcessLookupError, PermissionError):
        return False
    stat = Path(f"/proc/{pid}/stat")
    if stat.exists():
        try:
            if stat.read_text(encoding="utf-8").split(") ", 1)[1][0] == "Z":
                return False
        except (OSError, IndexError):
            pass
    return True


def live_run_status(*, pid_file: str | Path = DEFAULT_PID_FILE) -> dict:
    try:
        record = json.loads(Path(pid_file).read_text(encoding="utf-8"))
        pid = int(record["pid"])
    except (OSError, ValueError, KeyError, TypeError, json.JSONDecodeError):
        return {"running": False, "pid": None, "command": None, "started_utc": None}
    child = _CHILD_PROCESSES.get(pid)
    if child is not None and child.poll() is not None:
        child.wait()
        _CHILD_PROCESSES.pop(pid, None)
    return {
        "running": _pid_alive(pid), "pid": pid,
        "command": record.get("command"), "started_utc": record.get("started_utc"),
    }


def start_detached_run(command: list[str], *, pid_file: str | Path = DEFAULT_PID_FILE,
                       log_path: str | Path = DEFAULT_LOG_PATH,
                       cwd: str | Path = ROOT, env: dict | None = None,
                       popen=subprocess.Popen) -> dict:
    current = live_run_status(pid_file=pid_file)
    if current["running"]:
        raise RuntimeError(f"detached run already active with PID {current['pid']}")
    log = Path(log_path)
    log.parent.mkdir(parents=True, exist_ok=True)
    stream = log.open("ab")
    try:
        proc = popen(command, cwd=str(cwd), env=env, stdin=subprocess.DEVNULL,
                     stdout=stream, stderr=subprocess.STDOUT, start_new_session=True,
                     close_fds=True)
    finally:
        stream.close()
    if isinstance(proc, subprocess.Popen):
        _CHILD_PROCESSES[proc.pid] = proc
    record = {"pid": proc.pid, "command": list(command),
              "started_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
              "log_path": str(log_path)}
    target = Path(pid_file)
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, temp_name = tempfile.mkstemp(prefix="runner_pid-", dir=target.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as output:
            json.dump(record, output, sort_keys=True)
            output.write("\n")
            output.flush()
            os.fsync(output.fileno())
        os.replace(temp_name, target)
    finally:
        if os.path.exists(temp_name):
            os.unlink(temp_name)
    _log(log_path, "start", proc.pid)
    return record


def stop_detached_run(*, pid_file: str | Path = DEFAULT_PID_FILE,
                      log_path: str | Path = DEFAULT_LOG_PATH,
                      sig: int = signal.SIGTERM) -> dict:
    status = live_run_status(pid_file=pid_file)
    if not status["running"]:
        return {"stopped": False, "pid": status["pid"]}
    pid = status["pid"]
    try:
        os.killpg(pid, sig)
    except (ProcessLookupError, PermissionError):
        os.kill(pid, sig)
    _log(log_path, "stop", pid)
    return {"stopped": True, "pid": pid}


def tail_log_lines(log_path: str | Path = DEFAULT_LOG_PATH, limit: int = 15) -> list[str]:
    if limit <= 0:
        return []
    try:
        with Path(log_path).open("rb") as source:
            source.seek(0, os.SEEK_END)
            position = source.tell()
            chunks = bytearray()
            lines = []
            while position > 0 and len(lines) <= limit:
                size = min(8192, position)
                position -= size
                source.seek(position)
                chunks[:0] = source.read(size)
                lines = [line for line in chunks.decode("utf-8", "replace").splitlines() if line.strip()]
            return lines[-limit:]
    except OSError:
        return []


_PLAN_CACHE: dict[str, object] = {"at": 0.0, "text": ""}
# Deriving the plan now hashes every staged dataset and every promoted model
# (~4 s for 18 speakers), which is far too much to repeat on a one-second frame
# loop. The plan is therefore recomputed at most every PLAN_CACHE_SECONDS; a
# step cannot change state faster than the evidence it is keyed on can change.
PLAN_CACHE_SECONDS = 30.0


def _workflow_plan() -> str:
    now = time.monotonic()
    if _PLAN_CACHE["text"] and now - float(_PLAN_CACHE["at"]) < PLAN_CACHE_SECONDS:
        return str(_PLAN_CACHE["text"])
    text = _render_workflow_plan()
    _PLAN_CACHE["at"], _PLAN_CACHE["text"] = now, text
    return text


def _render_workflow_plan() -> str:
    try:
        catalog = importlib.import_module("run.catalog_db")
        db_path = ROOT / "state/tf2hu.db"
        if not db_path.is_file():
            return f"Workflow plan unavailable: ledger missing: {db_path}"
        conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
        try:
            return catalog.render_ascii_workflow(catalog.derive_workflow_plan(conn))
        finally:
            conn.close()
    except (ImportError, OSError, ValueError, sqlite3.DatabaseError) as error:
        return f"Workflow plan unavailable: {error}"


def render_viewer_frame(*, pid_file: str | Path = DEFAULT_PID_FILE,
                        log_path: str | Path = DEFAULT_LOG_PATH,
                        is_tty: bool | None = None, tail_lines: int = 12,
                        include_plan: bool = True) -> str:
    status = live_run_status(pid_file=pid_file)
    tty = bool(sys.stdout.isatty()) if is_tty is None else is_tty
    try:
        rvc = importlib.import_module("run.rvc_status").snapshot(log_path)
    except (ImportError, OSError, ValueError):
        rvc = "RVC status unavailable."
    plan = _workflow_plan() if include_plan else ""
    logs = tail_log_lines(log_path, limit=tail_lines)
    status_line = f"Runner: {'RUNNING' if status['running'] else 'IDLE'}" + (f" (PID {status['pid']})" if status["pid"] else "")
    if not tty:
        parts = [status_line, rvc]
        if plan:
            parts.append(plan)
        parts.append("Log:")
        parts.extend(logs or ["(no log lines)"])
        return "\n".join(parts)

    def pane(title: str, body: str) -> str:
        lines = body.splitlines() or [""]
        width = max(len(title), *(len(line) for line in lines))
        return "\n".join([f"+{'-' * (width + 2)}+", f"| {title:<{width}} |",
                           f"+{'-' * (width + 2)}+",
                           *(f"| {line:<{width}} |" for line in lines),
                           f"+{'-' * (width + 2)}+"])
    panes = [pane("Status", status_line + "\n" + rvc)]
    if plan:
        panes.append(pane("Workflow plan", plan))
    panes.append(pane("Live log", "\n".join(logs or ["(no log lines)"])))
    return "\n\n".join(panes)


def attach_viewer(*, pid_file: str | Path = DEFAULT_PID_FILE,
                  log_path: str | Path = DEFAULT_LOG_PATH, follow: bool = False,
                  max_frames: int = 1, interval: float = 1.0,
                  is_tty: bool | None = None, out=sys.stdout) -> int:
    frames = 0
    try:
        while True:
            out.write(render_viewer_frame(pid_file=pid_file, log_path=log_path, is_tty=is_tty))
            out.write("\n")
            out.flush()
            frames += 1
            if not follow or (max_frames and frames >= max_frames):
                break
            if max_frames == 0 and not live_run_status(pid_file=pid_file)["running"]:
                break
            time.sleep(interval)
    except (BrokenPipeError, OSError):
        return 0
    except KeyboardInterrupt:
        return 0
    return 0


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--status", action="store_true")
    mode.add_argument("--view", action="store_true")
    mode.add_argument("--detach", action="store_true")
    mode.add_argument("--stop", action="store_true")
    parser.add_argument("--plain", action="store_true")
    parser.add_argument("--follow", action="store_true")
    parser.add_argument("--max-frames", type=int, default=1)
    parser.add_argument("command", nargs=argparse.REMAINDER)
    args = parser.parse_args(argv)
    if args.detach:
        command = args.command[1:] if args.command[:1] == ["--"] else args.command
        if not command:
            parser.error("--detach requires -- <command>")
        print(json.dumps(start_detached_run(command), sort_keys=True))
        return 0
    if args.stop:
        print(json.dumps(stop_detached_run(), sort_keys=True))
        return 0
    if args.status:
        print(json.dumps(live_run_status(), sort_keys=True))
        return 0
    return attach_viewer(follow=args.follow, max_frames=args.max_frames,
                         is_tty=False if args.plain else None)


if __name__ == "__main__":
    raise SystemExit(main())
