"""Repair round R1: the batch plan and the 20 take texts per line (pure functions, no GPU).

Every authored line (``translation/repair_r1/*.tsv``, see run.repair_format) is rendered as 20 takes:

    A-J : variants 1-10 with the first tag set        K-T : variants 1-10 with the second tag set

so the take label tells variant and tag set (``label_spec``).  Batches are per speaker and per phase (normal speech / MvM robot lines, the
RVC model differs), at most ``CLIPS_PER_BATCH`` clips (24 x 20 = 480 takes: the size of a v3 batch), ids sorted, batch id
``r1-<speaker>-NNN`` / ``r1-<speaker>-mvm-NNN``: stable, so a restart rebuilds the same batches.
"""

from __future__ import annotations

import collections

from run import repair_format as rf
from run.v3_plan import Batch

LABELS = "ABCDEFGHIJKLMNOPQRST"
CLIPS_PER_BATCH = 24


def label_spec(label: str) -> tuple[int, int]:
    """(variant index 0-9, tag set 1|2) of a take label."""
    i = LABELS.index(label)
    return i % rf.VARIANTS, 1 if i < rf.VARIANTS else 2


def take_texts(row: dict) -> dict[str, str]:
    """{label: the Drama 3 input of that take} for one authored row."""
    out = {}
    for label in LABELS:
        v, ts = label_spec(label)
        out[label] = rf.compose(row["variants"][v], row["tags1"] if ts == 1 else row["tags2"])
    return out


def merge_rows(lines: dict[str, dict], authored: dict[str, dict]) -> dict[str, dict]:
    """The lines-table rows of the authored ids plus ``text_<label>`` for the 20 takes (the fields the v3 steps read)."""
    merged = {}
    for cid, row in authored.items():
        if cid not in lines:
            continue
        merged[cid] = {**lines[cid], "id": cid, **{f"text_{lab}": text for lab, text in take_texts(row).items()}}
    return merged


def is_mvm(row: dict) -> bool:
    return "/mvm/" in (row.get("path") or "")


def build_plan(lines: dict[str, dict], authored_ids: set[str], size: int = CLIPS_PER_BATCH) -> list[Batch]:
    """Batches of the authored ids: normal speech first (speakers alphabetical), then the MvM robot lines."""
    by: dict[tuple[bool, str], list[str]] = collections.defaultdict(list)
    for cid in authored_ids:
        row = lines.get(cid)
        if row:
            by[(is_mvm(row), row["speaker"])].append(cid)
    out = []
    for mvm in (False, True):
        for speaker in sorted(s for m, s in by if m == mvm):
            ids = sorted(by[(mvm, speaker)])
            for n, start in enumerate(range(0, len(ids), size)):
                out.append(Batch(f"r1-{speaker}-{'mvm-' if mvm else ''}{n:03d}", speaker, tuple(ids[start:start + size])))
    return out


def load_authored(directory) -> dict[str, dict]:
    """{clip id: authored row} of every ``*.tsv`` in the authoring directory; an id authored twice is an error (no silent overwrite)."""
    from pathlib import Path
    out: dict[str, dict] = {}
    for f in sorted(Path(directory).glob("*.tsv")):
        for row in rf.read(f):
            if row["id"] in out:
                raise ValueError(f"{row['id']}: authored twice (second time in {f.name})")
            out[row["id"]] = row
    return out


def new_batches(plan: list[Batch], lines: dict[str, dict], authored_ids: set[str], size: int = CLIPS_PER_BATCH) -> list[Batch]:
    """Batches for authored ids that the frozen ``plan`` does not cover yet (later rounds of authoring), numbered after the existing ones."""
    planned = {i for b in plan for i in b.ids}
    fresh = build_plan(lines, authored_ids - planned, size)
    taken = {b.id for b in plan}
    out = []
    for b in fresh:
        stem, _, _n = b.id.rpartition("-")
        n = sum(1 for t in taken if t.rpartition("-")[0] == stem)
        nb = Batch(f"{stem}-{n:03d}", b.speaker, b.ids)
        taken.add(nb.id)
        out.append(nb)
    return out
