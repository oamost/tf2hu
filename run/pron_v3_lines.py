"""Pipeline v3 line review (phase 2): primary text + 3 alternative texts per line, risky words swapped.

Pure helpers here; ``run_speaker`` (Qwen driver) is added next to them.  A variant is valid only when it keeps every
tag (``[emotion]`` and ``<speaker>`` markers, in order) and stays within max(5 letters, 25 %) of the original's word letters.
"""
from __future__ import annotations

import re

TAG = re.compile(r"\[[^\]]*\]|</?[a-z_]+>")
WORD = re.compile(r"[a-záéíóöőúüű]+")
LENGTH_TOLERANCE = 0.25
LENGTH_SLACK = 5            # short lines: a swap may change up to 5 letters regardless of the percentage


def tags_of(text: str) -> list[str]:
    return TAG.findall(text)


def words_of(text: str) -> list[str]:
    return WORD.findall(TAG.sub(" ", text).lower())


def _letters(text: str) -> int:
    return sum(len(w) for w in words_of(text))


def valid_variant(original: str, variant: str, require_different: bool = False) -> tuple[bool, str]:
    """(ok, reason): tags kept in order, length within tolerance, non-empty, optionally different from the original."""
    if not variant.strip() or not words_of(variant):
        return False, "empty"
    if tags_of(variant) != tags_of(original):
        return False, "tags"
    base = max(1, _letters(original))
    if abs(_letters(variant) - base) > max(LENGTH_SLACK, LENGTH_TOLERANCE * base):
        return False, "length"
    if require_different and variant.strip() == original.strip():
        return False, "same"
    return True, ""


def risky_in(text: str, verdicts: dict[str, tuple[str, list[str]]]) -> dict[str, list[str]]:
    """The RISK / SWAP words of a line with their replacement candidates (OK words and unknown words are ignored)."""
    out: dict[str, list[str]] = {}
    for w in words_of(text):
        v = verdicts.get(w)
        if v and v[0] in ("RISK", "SWAP"):
            out[w] = list(v[1])
    return out


def parse_answer(text: str, ids: set[str]) -> dict[str, list[str]]:
    """Lines ``id|primary|alt1|alt2|alt3``; only complete rows of known ids are kept."""
    got = {}
    for ln in text.splitlines():
        p = [x.strip() for x in ln.split("|")]
        if len(p) == 5 and p[0] in ids and all(p[1:]):
            got[p[0]] = p[1:]
    return got
