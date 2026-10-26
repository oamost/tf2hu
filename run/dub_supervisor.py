#!/usr/bin/env python3
"""Observe an unattended dub run and, only when explicitly enabled, resume it."""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import fcntl
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
LOG_PATH = ROOT / "log.txt"
LOCK_PATH = ROOT / "bin/staging/dub_supervisor.lock"
LEDGER_PATH = ROOT / "state/dub_ledger.json"
COMPLETE = re.compile(r"batch-complete speaker=(\S+) completed=(\d+) offset=(\d+)")
FAILED = re.compile(r"batch-failed speaker=(\S+) offset=(\d+) lines=(\d+) error=(.*)")
STAMP = re.compile(r"^\[(?P<when>[^]]+)\].*?\[(?:DUB|DUBRUN)\] \[(?:INFO|WARN|ERROR)\]")


def _timestamp(value: str) -> float | None:
    try:
        parsed = datetime.fromisoformat(value)
        if parsed.tzinfo is None:
            return None
        return parsed.timestamp()
    except ValueError:
        return None


def _production_speakers() -> frozenset[str]:
    """Speaker ids a real dub batch can carry; unit tests use a fake 'unit' id."""
    from mapping.reference_set import PRODUCTION_SPEAKERS
    return frozenset(PRODUCTION_SPEAKERS)


def parse_progress(log_path: str | Path = LOG_PATH, tail_bytes: int = 2_000_000) -> dict:
    """Read only the final byte window; an unterminated tail record is ignored."""
    try:
        with Path(log_path).open("rb") as stream:
            stream.seek(0, os.SEEK_END)
            end = stream.tell()
            start = max(0, end - max(0, int(tail_bytes)))
            stream.seek(start)
            data = stream.read(end - start)
    except OSError:
        data = b""
    if data and not data.endswith(b"\n"):
        data = data[:data.rfind(b"\n") + 1] if b"\n" in data else b""
    lines = data.decode("utf-8", "replace").splitlines()
    valid = _production_speakers()
    completed = failed_lines = 0
    failed_batches = []
    speakers = set()
    ignored = set()
    last_event = None
    for line in lines:
        stamp = STAMP.match(line)
        if not stamp:
            continue
        event_at = _timestamp(stamp.group("when"))
        if event_at is not None:
            last_event = event_at
        if "[DUB] [INFO]" in line:
            match = COMPLETE.search(line)
            if match:
                speaker, count, _ = match.groups()
                if speaker not in valid:
                    ignored.add(speaker)
                    continue
                completed += int(count)
                speakers.add(speaker)
                continue
            match = FAILED.search(line)
            if match:
                speaker, offset, count, error = match.groups()
                if speaker not in valid:
                    ignored.add(speaker)
                    continue
                failed_lines += int(count)
                speakers.add(speaker)
                failed_batches.append({"speaker": speaker, "offset": int(offset),
                                       "lines": int(count), "error": error})
            else:
                speaker = re.search(r"\bspeaker=(\S+)", line)
                if speaker:
                    (speakers if speaker.group(1) in valid else ignored).add(speaker.group(1))
    now = datetime.now(timezone.utc).timestamp()
    age = max(0.0, now - last_event) if last_event is not None else None
    return {"last_event_at": last_event, "last_event_age_s": age,
            "completed_lines": completed, "failed_lines": failed_lines,
            "failed_batches": failed_batches, "speakers_seen": sorted(speakers),
            "ignored_speakers": sorted(ignored)}


def _process_alive() -> bool | None:
    """Find generate_dub.py by proc cmdline, never counting this process."""
    proc_root = Path("/proc")
    if not proc_root.is_dir():
        return None
    indeterminate = False
    own_pid, own_argv = os.getpid(), " ".join(sys.argv).encode()
    try:
        entries = list(proc_root.iterdir())
    except OSError:
        return None
    for entry in entries:
        if not entry.name.isdigit() or int(entry.name) == own_pid:
            continue
        try:
            cmdline = (entry / "cmdline").read_bytes()
        except (OSError, PermissionError):
            indeterminate = True
            continue
        if not cmdline or cmdline == own_argv:
            continue
        args = [part.decode("utf-8", "replace") for part in cmdline.split(b"\0") if part]
        if any(arg.endswith("generate_dub.py") or arg == "run/generate_dub.py" for arg in args):
            return True
    return None if indeterminate else False


def check_health(*, max_idle_seconds: float = 1800.0, progress=None,
                 process_alive=None, now: float | None = None) -> dict:
    progress = parse_progress() if progress is None else progress
    alive = (_process_alive if process_alive is None else process_alive)()
    event_at = progress.get("last_event_at")
    age = progress.get("last_event_age_s")
    if age is None and event_at is not None:
        age = max(0.0, (time.time() if now is None else now) - event_at)
    if alive is False:
        verdict, detail = "dead", "generate_dub.py process is not present"
    elif alive is None:
        verdict, detail = "unknown", "process liveness could not be determined"
    elif age is None:
        verdict, detail = "unknown", "process is alive but no timestamped progress evidence exists"
    elif age > max_idle_seconds:
        verdict, detail = "stalled", f"no progress event for {age:.1f}s"
    else:
        verdict, detail = "running", f"last progress event {age:.1f}s ago"
    remaining = remaining_work()
    pending = remaining["total"]
    return {"verdict": verdict, "detail": detail,
            "should_resume": verdict == "dead" and pending > 0,
            "should_alert": verdict in ("dead", "stalled", "unknown"),
            "last_event_at": event_at, "last_event_age_s": age,
            "completed_lines": progress.get("completed_lines", 0),
            "failed_lines": progress.get("failed_lines", 0),
            "remaining_lines": pending}


def remaining_work(path_map=None, ledger_path: str | Path = LEDGER_PATH) -> dict:
    if path_map is None:
        from mapping.path_map import build_path_map
        path_map = build_path_map()
    ledger = {}
    path = Path(ledger_path)
    for attempt in range(2):
        try:
            ledger = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
            break
        except json.JSONDecodeError:
            if attempt:
                ledger = {}
    counts: dict[str, int] = {}
    total = 0
    entries = path_map.values() if isinstance(path_map, dict) else path_map
    for entry in entries:
        get = entry.get if isinstance(entry, dict) else lambda key, default=None: getattr(entry, key, default)
        speaker, line_id = get("speaker"), get("line_id", "")
        target = Path(get("output_path"))
        exists = target.is_file() and target.stat().st_size > 0
        record = ledger.get(speaker, {}).get(line_id, {}) if speaker and line_id else {}
        finished = exists and (not line_id or bool(record))
        if not finished:
            counts[speaker or "unknown"] = counts.get(speaker or "unknown", 0) + 1
            total += 1
    return {"total": total, "per_speaker": dict(sorted(counts.items()))}


def acquire_lock(lock_path: str | Path = LOCK_PATH):
    path = Path(lock_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    handle = path.open("a+")
    try:
        fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError as exc:
        handle.close()
        raise RuntimeError(f"another dub supervisor holds lock {path}") from exc
    return handle


def release_lock(handle) -> None:
    if handle is not None and not handle.closed:
        fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
        handle.close()


def resume_command(*, batch_size: int = 50, speakers=None) -> list[str]:
    command = [str((ROOT / "thirdparty/venv/bin/python").absolute()),
               str(ROOT / "run/generate_dub.py"), "--allow-shared-gpu",
               "--batch-size", str(batch_size)]
    if speakers:
        command += ["--speakers", *speakers]
    return command


def _log(event: str, **fields) -> None:
    stamp = datetime.now(timezone.utc).isoformat(timespec="seconds")
    detail = " ".join(f"{key}={str(value).replace(' ', '_')}" for key, value in fields.items())
    with LOG_PATH.open("a", encoding="utf-8") as stream:
        stream.write(f"[{stamp}] [dub-supervisor] [DUBSV] [INFO] {event} {detail}\n")


def _launch(command: list[str]):
    stream = LOG_PATH.open("ab")
    try:
        wrapper = ('set -o pipefail; "$@" 2>&1 | while IFS= read -r line; do '
                   'stamp=$(date -u +%Y-%m-%dT%H:%M:%S+00:00); '
                   'printf "[%s] [dub-supervisor] [DUBSV] [INFO] child=%s\\n" "$stamp" "$line"; '
                   'done')
        return subprocess.Popen(["setsid", "nohup", "bash", "-c", wrapper, "dub-supervisor", *command], cwd=ROOT,
                                stdin=subprocess.DEVNULL, stdout=stream,
                                stderr=subprocess.STDOUT,
                                close_fds=True)
    finally:
        stream.close()


def supervise(*, execute: bool = False, max_idle_seconds: float = 1800.0,
              poll_seconds: float = 60.0, iterations: int | None = None,
              progress_provider=None, health_checker=None, launcher=None,
              sleep=None, path_map=None, ledger_path: str | Path = LEDGER_PATH,
              lock_path: str | Path = LOCK_PATH, batch_size: int = 50) -> dict:
    if execute and iterations is None:
        handle = acquire_lock(lock_path)
    elif execute:
        handle = acquire_lock(lock_path)
    else:
        handle = None
    health_checker = check_health if health_checker is None else health_checker
    launcher = _launch if launcher is None else launcher
    sleep = time.sleep if sleep is None else sleep
    count = 0
    launched = False
    statuses = []
    try:
        while iterations is None or count < iterations:
            progress = progress_provider() if progress_provider else None
            health = health_checker(max_idle_seconds=max_idle_seconds, progress=progress)
            if execute and health["verdict"] == "running":
                status = {**health, "launch": "refused_running"}
            elif execute and health.get("should_resume"):
                pending = remaining_work(path_map, ledger_path)
                speakers = [speaker for speaker, amount in pending["per_speaker"].items() if amount]
                command = resume_command(batch_size=batch_size, speakers=speakers or None)
                _log("resume-launch", argv=json.dumps(command))
                launcher(command)
                launched = True
                status = {**health, "launch": "started"}
            else:
                status = health
            statuses.append(status)
            _log("status", iteration=count + 1, verdict=status["verdict"],
                 remaining=status.get("remaining_lines", "unknown"),
                 launch=status.get("launch", "none"))
            print(f"[DUBSV] [INFO] iteration={count + 1} verdict={status['verdict']} "
                  f"remaining={status.get('remaining_lines', 'unknown')} "
                  f"launch={status.get('launch', 'none')}", flush=True)
            count += 1
            if iterations is None or count < iterations:
                sleep(poll_seconds)
    finally:
        release_lock(handle)
    return {"iterations": count, "launched": launched, "statuses": statuses}


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--execute", action="store_true")
    parser.add_argument("--max-idle-seconds", type=float, default=1800.0)
    parser.add_argument("--poll-seconds", type=float, default=60.0)
    parser.add_argument("--iterations", type=int)
    parser.add_argument("--status", action="store_true")
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--resume-command", action="store_true")
    args = parser.parse_args(argv)
    if args.resume_command:
        print(json.dumps(resume_command(), ensure_ascii=False) if args.json else " ".join(resume_command()))
        return 0
    if args.status:
        result = check_health(max_idle_seconds=args.max_idle_seconds)
        print(json.dumps(result, sort_keys=True) if args.json else
              f"{result['verdict']}: {result['detail']} (remaining={result['remaining_lines']})")
        return 1 if result["verdict"] in ("dead", "stalled") else 0
    result = supervise(execute=args.execute, max_idle_seconds=args.max_idle_seconds,
                       poll_seconds=args.poll_seconds, iterations=args.iterations)
    if args.json:
        print(json.dumps(result, sort_keys=True))
    return 1 if any(item["verdict"] in ("dead", "stalled") for item in result["statuses"]) else 0


if __name__ == "__main__":
    raise SystemExit(main())
