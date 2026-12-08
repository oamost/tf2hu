"""Pipeline v3 entry point: ``./v3.sh start|status|pause|resume|stop`` (the autopilot runs detached, state in $STATE/v3).

Real actions behind run.v3_autopilot: text markers, Qwen stop, preflight, pilot (4 speakers x 25 lines), clean-slate reset, batch chain.
"""
from __future__ import annotations

import collections
import json
import time
from pathlib import Path

from run.v3_plan import Batch, select_rows

PILOT_SPEAKERS = ("heavy", "scout", "medic", "mann_brothers")


def pilot_batches(rows: list[dict], per_speaker: int = 25) -> list[Batch]:
    """Four pilot speakers (heavy, scout, medic, mann_brothers when present, else the busiest) with evenly spaced lines each."""
    by: dict[str, list[str]] = collections.defaultdict(list)
    for r in select_rows(rows):
        by[r["speaker"]].append(r["id"])
    chosen = [s for s in PILOT_SPEAKERS if s in by]
    for s in sorted(by, key=lambda x: (-len(by[x]), x)):
        if len(chosen) >= 4:
            break
        if s not in chosen:
            chosen.append(s)
    out = []
    for s in chosen[:4]:
        ids = sorted(by[s])
        n = min(per_speaker, len(ids))
        picked = sorted({ids[int(i * len(ids) / n)] for i in range(n)})
        out.append(Batch(f"pilot-{s}", s, tuple(picked)))
    return out


def pilot_metrics(root: Path, batch_ids: list[str], elapsed_s: float) -> dict:
    """take_s (all-in seconds per take), oom count, silent share and the share of lines with at least one passing take."""
    takes = silent = oom = lines = solved = 0
    for b in batch_ids:
        wd = Path(root) / "batches" / b
        gate = json.loads((wd / "gate.json").read_text(encoding="utf-8")) if (wd / "gate.json").is_file() else {}
        tts = json.loads((wd / "tts.json").read_text(encoding="utf-8")) if (wd / "tts.json").is_file() else {}
        takes += len(gate)
        silent += sum(1 for v in gate.values() if v.get("verdict") == "silent")
        oom += sum(1 for v in tts.values() if "memory" in str(v.get("error", "")).lower())
        per_line: dict[str, bool] = {}
        for k, v in gate.items():
            per_line[k.split("~", 1)[0]] = per_line.get(k.split("~", 1)[0], False) or v.get("verdict") == "ok"
        lines += len(per_line)
        solved += sum(per_line.values())
    return {"takes": takes, "take_s": round(elapsed_s / takes, 2) if takes else 999.0, "oom": oom,
            "silent_share": round(silent / takes, 4) if takes else 1.0, "lines_ok_share": round(solved / lines, 4) if lines else 0.0}
