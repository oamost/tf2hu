"""Repair rounds: which clips were regenerated in a repair round and where their takes live.

``active.json`` (``$STATE/repair/active.json``): {"rounds": {"r1": {"root": ".../v3r1", "ids": [...], "active": true, "updated": "..."}}}.
A clip whose id is in an ACTIVE round has its takes (labels A-T) under that round's root; every other clip (and every clip of a
deactivated, i.e. rolled-back, round) keeps the v3 root.  The dashboard, finalize, preview and derive resolve takes through here.
New module on purpose: the running v3 chain re-reads the old ones.
"""

from __future__ import annotations

import json
import os
import time
from pathlib import Path


def _file(state_dir: Path) -> Path:
    return Path(state_dir) / "active.json"


def load(state_dir: Path) -> dict:
    f = _file(state_dir)
    if f.is_file():
        try:
            data = json.loads(f.read_text(encoding="utf-8"))
            if isinstance(data.get("rounds"), dict):
                return data
        except (OSError, ValueError):
            pass
    return {"rounds": {}}


def _save(state_dir: Path, data: dict) -> None:
    f = _file(state_dir)
    f.parent.mkdir(parents=True, exist_ok=True)
    tmp = f.with_name(f.name + ".tmp")
    tmp.write_text(json.dumps(data, indent=1, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, f)


def mark_ready(state_dir: Path, round_id: str, root: Path, ids, active: bool = True) -> None:
    """Register finished clips of a round (idempotent; the ids merge).  ``active=False`` = staged: the takes exist but nothing resolves to them yet."""
    data = load(state_dir)
    r = data["rounds"].setdefault(round_id, {"root": str(root), "ids": [], "active": active})
    r["root"] = str(root)
    if active:                                       # a staged call never deactivates an active round
        r["active"] = True
    r["ids"] = sorted(set(r["ids"]) | set(ids))
    r["updated"] = time.strftime("%Y-%m-%dT%H:%M:%S%z")
    _save(state_dir, data)


def deactivate(state_dir: Path, round_id: str) -> None:
    data = load(state_dir)
    if round_id in data["rounds"]:
        data["rounds"][round_id]["active"] = False
        data["rounds"][round_id]["updated"] = time.strftime("%Y-%m-%dT%H:%M:%S%z")
        _save(state_dir, data)


def ids_of(state_dir: Path, round_id: str) -> list[str]:
    return list(load(state_dir)["rounds"].get(round_id, {}).get("ids", []))


def root_for(clip_id: str, state_dir: Path, default: Path) -> Path:
    """The root that holds the takes of ``clip_id``: the latest ACTIVE round that contains it, else ``default``."""
    hit = None
    for _name, r in sorted(load(state_dir)["rounds"].items()):
        if r.get("active") and clip_id in r.get("ids", []):
            hit = Path(r["root"])
    return hit if hit is not None else Path(default)
