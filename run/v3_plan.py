"""Pipeline v3 planner: which lines are synthesised, in which stable batches, with which seeds.

A batch = up to ``size`` lines of ONE speaker (one Drama 3 model load per batch).  Batch ids are stable: speakers are
ordered busiest first (then by name), lines inside a speaker by id, so a restart always rebuilds the same batches.
"""
from __future__ import annotations

import collections
from dataclasses import dataclass

from run.tts_batch import is_speech_tts, row_key, seed_for

PRIMARY_TAKES = 5          # seeds 200-204
ALT_TAKES = 3              # seeds 210-212 (alternative texts, only when no primary take passes)
BATCH_SIZE = 32


@dataclass(frozen=True)
class Batch:
    id: str
    speaker: str
    ids: tuple[str, ...]


def select_rows(rows: list[dict]) -> list[dict]:
    """The synthesised lines: category speech and rule tts (copy / rvc_only / nonspeech rows are not touched)."""
    return [r for r in rows if is_speech_tts(r)]


def batches(rows: list[dict], size: int = BATCH_SIZE) -> list[Batch]:
    by_speaker: dict[str, list[str]] = collections.defaultdict(list)
    for r in select_rows(rows):
        by_speaker[r["speaker"]].append(row_key(r))
    out = []
    for speaker in sorted(by_speaker, key=lambda s: (-len(by_speaker[s]), s)):
        ids = sorted(by_speaker[speaker])
        for n, start in enumerate(range(0, len(ids), size)):
            out.append(Batch(f"{speaker}-{n:03d}", speaker, tuple(ids[start:start + size])))
    return out


def seed(line_id: str, k: int, alt: bool = False) -> int:
    """Deterministic seed of take ``k`` (0-4 primary, 0-2 alternative-text); the documented ``seed_for`` with a namespace."""
    return seed_for(line_id, (210 if alt else 200) + k)
