"""Repair round R1: the authoring batches and their status.

    python -m run.repair_batches plan            # writes agent/repair/r1/batches/<speaker>.<NN>.txt (the ids of a batch)
    python -m run.repair_batches status          # authored / validated / left per speaker

Lines of one duplicate group are authored in the SAME batch (their texts must be distinct from each other); groups first, then the rest by id.
"""

from __future__ import annotations

import argparse
import collections
import csv
from pathlib import Path

from run import repair_format as rf

SIZE = 25
REPO = Path(__file__).resolve().parents[1]
AUTHORED = REPO / "translation" / "repair_r1"
BATCHES = REPO / "agent" / "repair" / "r1" / "batches"


def make_batches(records: list[dict], size: int = SIZE) -> list[list[str]]:
    """Ids of one speaker in batches: duplicate groups (kept whole, in id order) first, then the singles by id."""
    by_id = {r["id"]: r for r in records}
    parent = {i: i for i in by_id}

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    for r in records:
        for part in (r.get("dups") or "").split(";"):
            other = part.split(":")[0]
            if other in by_id:
                parent[find(other)] = find(r["id"])
    comps: dict[str, list[str]] = collections.defaultdict(list)
    for i in by_id:
        comps[find(i)].append(i)
    groups = sorted((sorted(c) for c in comps.values() if len(c) > 1), key=lambda c: c[0])
    singles = sorted(c[0] for c in comps.values() if len(c) == 1)
    units = groups + [[s] for s in singles]
    batches: list[list[str]] = []
    cur: list[str] = []
    for u in units:
        if cur and len(cur) + len(u) > size:
            batches.append(cur)
            cur = []
        cur += u
    if cur:
        batches.append(cur)
    return batches


def authored_ids(directory: Path = AUTHORED) -> set[str]:
    out: set[str] = set()
    for f in sorted(Path(directory).glob("*.tsv")):
        out |= {r["id"] for r in rf.read(f)}
    return out


def _dossier(directory: Path) -> dict[str, list[dict]]:
    out: dict[str, list[dict]] = {}
    for f in sorted(Path(directory).glob("*.tsv")):
        out[f.stem] = list(csv.DictReader(f.open(encoding="utf-8"), delimiter="\t"))
    return out


def main(argv=None) -> int:
    from common import paths
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("cmd", choices=("plan", "status"))
    ap.add_argument("--dossier", type=Path, default=paths.STATE / "repair" / "r1" / "dossier")
    args = ap.parse_args(argv)
    dossier = _dossier(args.dossier)
    done = authored_ids()
    if args.cmd == "plan":
        BATCHES.mkdir(parents=True, exist_ok=True)
        n = 0
        for speaker, recs in dossier.items():
            for k, ids in enumerate(make_batches(recs)):
                (BATCHES / f"{speaker}.{k:02d}.txt").write_text("\n".join(ids) + "\n", encoding="utf-8")
                n += 1
        print(f"{n} batches -> {BATCHES}")
    else:
        total = left = 0
        for speaker, recs in dossier.items():
            ids = {r["id"] for r in recs}
            d = len(ids & done)
            total += len(ids)
            left += len(ids) - d
            print(f"{speaker:14s} authored {d:4d} / {len(ids):4d}")
        print(f"TOTAL authored {total - left} / {total}, left {left}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
