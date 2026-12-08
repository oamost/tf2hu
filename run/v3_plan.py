"""Pipeline v3 planner: which lines are synthesised, in which stable batches, with which seeds.

A batch = up to ``size`` lines of ONE speaker (one Drama 3 model load per batch).  Batch ids are stable: speakers are
ordered busiest first (then by name), lines inside a speaker by id, so a restart always rebuilds the same batches.
"""
from __future__ import annotations

import collections
import csv
import re
from pathlib import Path
from dataclasses import dataclass

from run.tts_batch import is_speech_tts, row_key, seed_for

PRIMARY_TAKES = 5          # takes A-E: the current text, seeds 200-204
SWAPPED_TAKES = 5          # takes F-J: the same line with the approved word swaps, seeds 210-214 (mandatory for every line)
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


TAG_OR_WORD = re.compile(r"(\[[^\]]*\]|</?[a-z_]+>|[A-Za-záéíóöőúüűÁÉÍÓÖŐÚÜŰ]+)")


def load_swaps(path: Path) -> dict[str, str]:
    """mapping/pron_swaps.tsv -> {word (lowercase): replacement}; only hand-approved swaps live there."""
    out: dict[str, str] = {}
    for r in csv.DictReader(Path(path).open(encoding="utf-8"), delimiter="\t"):
        if r["word"].strip() and r["swap"].strip():
            out.setdefault(r["word"].strip().lower(), r["swap"].strip())     # the first row of a word is the default candidate
    return out


def load_swap_candidates(path: Path) -> dict[str, list[str]]:
    """Like load_swaps but keeps every candidate of a word (several rows per word are allowed); the clinic picks the best."""
    out: dict[str, list[str]] = {}
    for r in csv.DictReader(Path(path).open(encoding="utf-8"), delimiter="\t"):
        if r["word"].strip() and r["swap"].strip() and r["swap"].strip() not in out.setdefault(r["word"].strip().lower(), []):
            out[r["word"].strip().lower()].append(r["swap"].strip())
    return out


def apply_swaps(text: str, swaps: dict[str, str]) -> tuple[str, list[tuple[str, str]]]:
    """Replace whole words by their approved swap (first-letter case kept, tags untouched); returns (new text, [(old, new)])."""
    changed = []
    parts = []
    for tok in TAG_OR_WORD.split(text):
        low = tok.lower()
        if tok and not tok.startswith(("[", "<")) and low in swaps:
            new = swaps[low]
            if tok[0].isupper():
                new = new[0].upper() + new[1:]
            changed.append((tok, new))
            parts.append(new)
        else:
            parts.append(tok)
    return "".join(parts), changed


def merge_texts(rows: list[dict], swaps: dict[str, str]) -> list[dict]:
    """The v3 line table: ``text_a`` = the current text (takes A-E), ``text_b`` = the same line with the approved word swaps
    (takes F-J; equal to text_a when no word is swapped), ``swapped`` = "old>new;..." for the dashboard; ``tts_text`` stays text_a."""
    out = []
    for r in rows:
        text = r.get("tts_text") or r.get("hungarian") or ""
        text_b, changed = apply_swaps(text, swaps)
        out.append({**r, "tts_text": text, "text_a": text, "text_b": text_b, "swapped": ";".join(f"{a}>{b}" for a, b in changed)})
    return out
