"""Repair round: what a finished repair batch changes in the owner's review state, and how to undo all of it (hermetic, no GPU).

A repair batch replaces, for each of its clips, (1) the dashboard entry in ``candidates.json`` (the new takes A-T instead of the old
takes), (2) the owner's rejection (``rejects`` row and ``verdicts`` row), so the clip is grey ("not heard") in the normal speaker list and
gone from the rejected list.  Nothing else is touched: the old takes stay on disk in the v3 root, locked finals are never changed.

``remember`` records the previous state of every clip ONCE (first batch that touches it) in ``rollback.json``; ``apply`` performs the change;
``rollback`` restores the recorded state of the clips that are not final, and ``repair_roots.deactivate`` turns the round off.
A full copy of review.db and candidates.json is taken by ``backup`` before the round's first change (a second safety net).
"""

from __future__ import annotations

import json
import os
import shutil
import sqlite3
from pathlib import Path

TABLES = ("rejects", "verdicts")


def _atomic_json(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, path)


def _load(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}


def backup(db: Path, candidates: Path, dest: Path) -> list[str]:
    """Copy review.db (sqlite online backup: safe while the dashboard runs) and candidates.json into ``dest`` once; returns the files made."""
    dest = Path(dest)
    dest.mkdir(parents=True, exist_ok=True)
    made = []
    if Path(db).is_file() and not (dest / "review.db").exists():
        with sqlite3.connect(db, timeout=30) as src, sqlite3.connect(dest / "review.db") as dst:
            src.backup(dst)
        made.append("review.db")
    if Path(candidates).is_file() and not (dest / "candidates.json").exists():
        shutil.copy2(candidates, dest / "candidates.json")
        made.append("candidates.json")
    return made


def _rows(con: sqlite3.Connection, table: str, ids: list[str]) -> list[dict]:
    if not ids:
        return []
    q = ",".join("?" * len(ids))
    cur = con.execute(f"SELECT * FROM {table} WHERE clip_id IN ({q})", ids)
    cols = [d[0] for d in cur.description]
    return [dict(zip(cols, r)) for r in cur.fetchall()]


def _final_ids(con: sqlite3.Connection, ids: list[str]) -> set[str]:
    if not ids:
        return set()
    q = ",".join("?" * len(ids))
    return {r[0] for r in con.execute(f"SELECT clip_id FROM finals WHERE clip_id IN ({q})", ids)}


def remember(store: Path, db: Path, candidates: Path, ids: list[str]) -> int:
    """Record the previous dashboard entry / rejects row / verdicts row of every id that is not recorded yet; returns the number of new ids."""
    data = _load(store)
    cands = _load(candidates)
    new = [i for i in ids if i not in data]
    if not new:
        return 0
    with sqlite3.connect(db, timeout=30) as con:
        rej, ver = {r["clip_id"]: r for r in _rows(con, "rejects", new)}, {r["clip_id"]: r for r in _rows(con, "verdicts", new)}
    for i in new:
        data[i] = {"entry": cands.get(i), "rejects": rej.get(i), "verdicts": ver.get(i)}
    _atomic_json(store, data)
    return len(new)


def apply(db: Path, ids: list[str]) -> dict:
    """Make the clips grey and remove them from the rejected list (finals untouched); returns the counts."""
    ids = list(ids)
    if not ids or not Path(db).is_file():
        return {"rejects": 0, "verdicts": 0}
    out = {}
    with sqlite3.connect(db, timeout=30) as con:
        todo = [i for i in ids if i not in _final_ids(con, ids)]
        q = ",".join("?" * len(todo))
        for table in TABLES:
            out[table] = con.execute(f"DELETE FROM {table} WHERE clip_id IN ({q})", todo).rowcount if todo else 0
        con.commit()
    return out


def rollback(store: Path, db: Path, candidates: Path, only: set[str] | None = None) -> dict:
    """Restore the recorded state of every recorded clip (or of ``only``) that is not final; clips with a locked final are skipped."""
    data = _load(store)
    ids = [i for i in data if only is None or i in only]
    cands = _load(candidates)
    with sqlite3.connect(db, timeout=30) as con:
        locked = _final_ids(con, ids)
        restored = []
        for i in ids:
            if i in locked:
                continue
            rec = data[i]
            if rec["entry"] is None:
                cands.pop(i, None)
            else:
                cands[i] = rec["entry"]
            for table in TABLES:
                con.execute(f"DELETE FROM {table} WHERE clip_id=?", (i,))
                if rec[table]:
                    cols = list(rec[table])
                    con.execute(f"INSERT INTO {table}({','.join(cols)}) VALUES({','.join('?' * len(cols))})", [rec[table][c] for c in cols])
            restored.append(i)
        con.commit()
    if restored:
        _atomic_json(candidates, cands)
    return {"restored": restored, "locked": sorted(locked)}
