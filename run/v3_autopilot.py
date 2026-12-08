"""Pipeline v3 autopilot core: an explicitly started stage machine that never waits and never starts by itself.

Stages: check_text -> check_gpu -> preflight -> reset -> run -> verify -> done.  The loop (run.v3_main ``run``) only works while the
owner's start is in force (``armed``); a pause, a missing precondition or an error ends the loop instead of waiting, so nothing
happens until the owner (through the agent) runs ``./v3.sh start`` again.  A failed check HALTS (state["halted"] = reason, nothing
deleted); three consecutive errors in a stage halt too.  Every external effect is an injected action (tests run without GPU).
"""
from __future__ import annotations

import json
import os
import time
from pathlib import Path
from typing import Callable

STAGES = ("check_text", "check_gpu", "preflight", "reset", "run", "verify", "done")
MAX_ERRORS = 3


class Autopilot:
    def __init__(self, state_path: Path, actions: dict[str, Callable], now: Callable[[], float] = time.time):
        self.path, self.act, self.now = Path(state_path), actions, now
        self.state: dict = json.loads(self.path.read_text(encoding="utf-8")) if self.path.is_file() else {"stage": STAGES[0], "errors": 0}
        if self.state.get("stage") not in STAGES:          # a state file from the earlier (auto-waiting) design restarts the checks
            self.state["stage"] = STAGES[0]

    def save(self) -> None:
        self.state["updated"] = self.now()
        tmp = self.path.with_name(self.path.name + ".tmp")
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp.write_text(json.dumps(self.state, indent=1, default=str), encoding="utf-8")
        os.replace(tmp, self.path)

    def _go(self, stage: str) -> str:
        self.state["stage"], self.state["errors"] = stage, 0
        self.save()
        return "done" if stage == "done" else "advanced"

    def _halt(self, reason: str) -> str:
        self.state["halted"] = reason
        self.save()
        return "halted"

    def step(self) -> str:
        """One stage step: advanced | done | halted | paused | error."""
        if self.state.get("halted"):
            return "halted"
        if not self.act["armed"]():
            return "paused"
        stage = self.state["stage"]
        if stage == "done":
            return "done"
        try:
            return getattr(self, f"_{stage}")()
        except Exception as exc:                                     # noqa: BLE001 - every stage error is counted
            self.state["errors"] = self.state.get("errors", 0) + 1
            self.state["last_error"] = repr(exc)
            self.save()
            return self._halt(f"{stage}: {exc!r}") if self.state["errors"] >= MAX_ERRORS else "error"

    # ---- stages
    def _check_text(self) -> str:
        return self._go("check_gpu") if self.act["text_ready"]() else self._halt("check_text: the text phase is not complete")

    def _check_gpu(self) -> str:
        busy = self.act["gpu_busy"]()
        return self._halt(f"check_gpu: {busy}") if busy else self._go("preflight")

    def _preflight(self) -> str:
        problems = self.act["preflight"]()
        return self._halt("preflight: " + "; ".join(problems)) if problems else self._go("reset")

    def _reset(self) -> str:
        self.state["reset"] = self.act["reset"]()
        return self._go("run")

    def _run(self) -> str:
        busy = self.act["gpu_busy"]()                             # also checked on every continue: a game must never share the GPU
        if busy:
            return self._halt(f"run: {busy}")
        summary = self.act["run_chain"]()
        self.state["run"] = summary
        if summary.get("stopped") == "disk":
            return self._halt("run: disk low")
        if summary.get("stopped") == "failures":
            return self._halt(f"run: 3 batches failed in a row ({', '.join(summary['failed'][-3:])}): systematic fault")
        if summary.get("stopped") == "stop":
            return "paused"
        if summary.get("failed"):
            return self._halt(f"run: {len(summary['failed'])} batches failed (see state/v3/batches/*/*.failed)")
        return self._go("verify")

    def _verify(self) -> str:
        self.state["verify"] = self.act["verify"]()
        return self._go("done")
