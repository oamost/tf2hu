"""Repair round R1: the batch plan and the 20 take texts per line (pure functions, no GPU).

Every authored line (``translation/repair_r1/*.tsv``, see run.repair_format) is rendered as 20 takes:

    A-J : variants 1-10 with the first tag set        K-T : variants 1-10 with the second tag set

so the take label tells variant and tag set (``label_spec``).  Batches are per speaker and per phase (normal speech / MvM robot lines, the
RVC model differs), at most ``CLIPS_PER_BATCH`` clips (24 x 20 = 480 takes: the size of a v3 batch), ids sorted, batch id
``r1-<speaker>-NNN`` / ``r1-<speaker>-mvm-NNN``: stable, so a restart rebuilds the same batches.
"""

from __future__ import annotations

import collections
import json
from pathlib import Path

from run import repair_format as rf
from run.v3_plan import Batch

LABELS = "ABCDEFGHIJKLMNOPQRSTUV"      # A-J: variants 1-10 with tag set 1, K-T: with tag set 2, U-V: the OLD (rejected) text re-rendered two ways
NEW_LABELS = LABELS[:20]
OLD_LABELS = "UV"
CLIPS_PER_BATCH = 24


def label_spec(label: str) -> tuple[int, int]:
    """(variant index 0-9, tag set 1|2) of a take label; the old-text takes U/V give (-1, 1|2)."""
    i = LABELS.index(label)
    if i >= rf.VARIANTS * 2:
        return -1, i - rf.VARIANTS * 2 + 1
    return i % rf.VARIANTS, 1 if i < rf.VARIANTS else 2


def take_texts(row: dict) -> dict[str, str]:
    """{label: the Drama 3 input of that take} for one authored row.  ``old_u`` / ``old_v`` (set by ``merge_rows``) are the two renderings of the
    old text; an empty one means "not rendered"."""
    out = {}
    for label in LABELS:
        v, ts = label_spec(label)
        if v < 0:
            out[label] = row.get("old_u" if ts == 1 else "old_v", "") or ""
        else:
            out[label] = rf.compose(row["variants"][v], row["tags1"] if ts == 1 else row["tags2"])
    return out


def old_texts(line: dict, alts: dict | None) -> tuple[str, str]:
    """(U, V): the clip's current Drama 3 text (rejected take: same words, same tags, new seed) and the same words with the first
    DIFFERENT alternative emotion tag set of run.emotion_alts (empty when none exists)."""
    base = (line.get("text_a") or "").strip()
    if not base:
        return "", ""
    for alt in (alts or {}).get(base, ("", "")):
        if alt and alt.strip() and alt.strip() != base:
            return base, alt.strip()
    return base, ""


def merge_rows(lines: dict[str, dict], authored: dict[str, dict], alts: dict | None = None, with_old: bool = True) -> dict[str, dict]:
    """The lines-table rows of the authored ids plus ``text_<label>`` for the 22 takes (the fields the v3 steps read)."""
    merged = {}
    for cid, row in authored.items():
        if cid not in lines:
            continue
        u, v = old_texts(lines[cid], alts) if with_old else ("", "")          # a staged round (U1) never re-renders the accepted old text
        merged[cid] = {**lines[cid], "id": cid, **{f"text_{lab}": text for lab, text in take_texts({**row, "old_u": u, "old_v": v}).items()}}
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


def load_authored(directory, files=None) -> dict[str, dict]:
    """{clip id: authored row} of every ``*.tsv`` in the authoring directory (or of ``files`` only); an id authored twice is an error."""
    out: dict[str, dict] = {}
    for f in sorted(Path(f) for f in files) if files is not None else sorted(Path(directory).glob("*.tsv")):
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


def stale_clips(batches, root, authored: dict[str, dict]) -> dict[str, str]:
    """{clip id: ready batch id} of authored clips whose ready ``texts.json`` no longer says the authored variants.

    Takes A-J are the ten authored variants with tag set 1 (texts.json key ``<id>~<label>``); tags are ignored by
    ``norm``.  A ready batch without texts.json is skipped, and a clip that another ready batch already renders
    with the current text is not stale.
    """
    from run import v3_chain
    root = Path(root)
    stale: dict[str, str] = {}
    fresh: set[str] = set()
    for batch in batches:
        if not v3_chain.is_ready(batch, root):
            continue
        f = v3_chain.batch_dir(batch, root) / "texts.json"
        if not f.is_file():
            continue
        texts = json.loads(f.read_text(encoding="utf-8"))
        for cid in batch.ids:
            if cid in fresh or cid not in authored:
                continue
            variants = authored[cid].get("variants") or []
            ok = len(variants) >= rf.VARIANTS
            for i, lab in enumerate(LABELS[:rf.VARIANTS]):
                key = f"{cid}~{lab}"
                if not ok or key not in texts or rf.norm(texts[key]) != rf.norm(variants[i]):
                    ok = False
                    break
            if ok:
                fresh.add(cid)
                stale.pop(cid, None)
            else:
                stale.setdefault(cid, batch.id)
    return stale


def rebatch(plan: list[Batch], lines: dict[str, dict], ids, size: int = CLIPS_PER_BATCH) -> list[Batch]:
    """Fresh batches for clips that need a re-render (``ids``), numbered after the existing batches like ``new_batches``."""
    taken = {b.id for b in plan}
    out = []
    for b in build_plan(lines, set(ids), size):
        stem, _, _n = b.id.rpartition("-")
        n = sum(1 for t in taken if t.rpartition("-")[0] == stem)
        nb = Batch(f"{stem}-{n:03d}", b.speaker, b.ids)
        taken.add(nb.id)
        out.append(nb)
    return out
