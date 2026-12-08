"""Pipeline v3 autopilot core: waits for the text phase, frees the GPU, runs the pilot, resets, runs the chain.

Stage machine with a persisted state file; every external effect is an injected action (tests run without GPU).
Stages: wait_text -> stop_qwen -> preflight -> clinic (measure every word swap on Drama 3) -> pilot -> gate_pilot -> reset -> run -> verify -> done.
A failed gate or preflight HALTS (state["halted"] = reason, nothing is deleted); three consecutive errors in a stage halt too.
"""
from __future__ import annotations

import json
import os
import time
from pathlib import Path
from typing import Callable

STAGES = ("wait_text", "stop_qwen", "preflight", "clinic", "pilot", "gate_pilot", "reset", "run", "verify", "done")
VRAM_FREE_MIB = 2000
MAX_ERRORS = 3
MAX_STOP_ATTEMPTS = 10      # llm-control stop calls before an unfreed GPU halts the autopilot
# pilot gate (plan task 7): seconds per take (all-in), OOMs, silent takes, lines with at least one ok take
PILOT_LIMITS = {"take_s": 12.0, "oom": 0, "silent_share": 0.08, "lines_ok_share": 0.85}


def pilot_ok(m: dict) -> tuple[bool, list[str]]:
    why = []
    if m["take_s"] >= PILOT_LIMITS["take_s"]:
        why.append(f"take_s {m['take_s']} >= {PILOT_LIMITS['take_s']}")
    if m["oom"] > PILOT_LIMITS["oom"]:
        why.append(f"oom {m['oom']}")
    if m["silent_share"] >= PILOT_LIMITS["silent_share"]:
        why.append(f"silent_share {m['silent_share']}")
    if m["lines_ok_share"] < PILOT_LIMITS["lines_ok_share"]:
        why.append(f"lines_ok_share {m['lines_ok_share']}")
    return not why, why


class Autopilot:
    def __init__(self, state_path: Path, actions: dict[str, Callable], now: Callable[[], float] = time.time):
        self.path, self.act, self.now = Path(state_path), actions, now
        self.state: dict = json.loads(self.path.read_text(encoding="utf-8")) if self.path.is_file() else {"stage": "wait_text", "errors": 0}

    def save(self) -> None:
        self.state["updated"] = self.now()
        tmp = self.path.with_name(self.path.name + ".tmp")
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp.write_text(json.dumps(self.state, indent=1, default=str), encoding="utf-8")
        os.replace(tmp, self.path)

    def _go(self, stage: str) -> str:
        self.state["stage"], self.state["errors"] = stage, 0
        self.state.pop("stop_attempts", None)
        self.save()
        return "done" if stage == "done" else "advanced"

    def _halt(self, reason: str) -> str:
        self.state["halted"] = reason
        self.save()
        return "halted"

    def step(self) -> str:
        if self.state.get("halted"):
            return "halted"
        if self.act["paused"]():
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
    def _wait_text(self) -> str:
        return self._go("stop_qwen") if self.act["text_ready"]() else "waiting"

    def _stop_qwen(self) -> str:
        if self.act["qwen_busy"]():
            return "waiting"                                         # never kill a running Qwen subagent
        if self.act["vram_used_mib"]() > VRAM_FREE_MIB:
            if not self.act.get("qwen_running", lambda: True)():
                self.state["waiting_for"] = "GPU is used by another program (game?), not by Qwen"
                return "waiting"                                     # the owner plays: never halt, never touch the GPU
            self.state["stop_attempts"] = self.state.get("stop_attempts", 0) + 1
            if self.state["stop_attempts"] > MAX_STOP_ATTEMPTS:
                return self._halt(f"stop_qwen: GPU memory still used after {MAX_STOP_ATTEMPTS} stop attempts")
            self.save()
            self.act["stop_qwen"]()
            return "waiting"                                         # re-checked on the next step
        self.state.pop("waiting_for", None)
        return self._go("preflight")

    def _preflight(self) -> str:
        problems = self.act["preflight"]()
        return self._halt("preflight: " + "; ".join(problems)) if problems else self._go("clinic")

    def _clinic(self) -> str:
        self.state["clinic"] = self.act["run_clinic"]()
        return self._go("pilot")

    def _pilot(self) -> str:
        self.state["pilot"] = self.act["run_pilot"]()
        return self._go("gate_pilot")

    def _gate_pilot(self) -> str:
        ok, why = pilot_ok(self.state["pilot"])
        return self._go("reset") if ok else self._halt("pilot gate: " + "; ".join(why))

    def _reset(self) -> str:
        self.state["reset"] = self.act["reset"]()
        return self._go("run")

    def _run(self) -> str:
        summary = self.act["run_chain"]()
        self.state["run"] = summary
        if summary.get("stopped") == "disk":
            return self._halt("run: disk low")
        if summary.get("stopped") != "stop" and summary.get("failed"):
            return self._halt(f"run: {len(summary['failed'])} batches failed (see state/v3/batches/*/*.failed)")
        if summary.get("stopped") == "stop":
            return "paused"
        return self._go("verify")

    def _verify(self) -> str:
        self.state["verify"] = self.act["verify"]()
        return self._go("done")
