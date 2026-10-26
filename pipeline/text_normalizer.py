"""Game-independent ingestion and normalization for spoken text."""

from __future__ import annotations

import math
import re
import unicodedata
from dataclasses import dataclass

from pipeline.drama3_tags import EVENTS, VOCABULARY


_STAGE = re.compile(r"\([^()]*\)|\[[^\[\]]*\]")
_HORIZONTAL_SPACE = re.compile(r"[\t\f\v \u00a0]+")
_VOWEL_TAGS = re.compile(r"</?emphasis\s*>", re.IGNORECASE)
_TAG_TOKEN = re.compile(r"<(/?)([A-Za-z][A-Za-z0-9_-]*)\s*>")


@dataclass(frozen=True)
class NormalizedText:
    raw_text: str
    spoken_text: str
    stage_note: str
    tags: str
    syllables: int
    budget_syllables: int
    problems: tuple[str, ...]


def split_stage_annotation(text: str) -> tuple[str, str]:
    notes: list[str] = []
    spoken = _STAGE.sub(lambda match: notes.append(match.group(0)) or " ", text)
    spoken = re.sub(r"\s+([,.;!?])", r"\1", spoken)
    return spoken.strip(), " ".join(notes)


def normalize_dialogue(text: str) -> str:
    normalized = unicodedata.normalize("NFC", text)
    for old, new in (("“", '"'), ("”", '"'), ("„", '"'),
                     ("‘", "'"), ("’", "'"), ("‚", "'")):
        normalized = normalized.replace(old, new)
    normalized = normalized.replace("…", "...")
    normalized = re.sub(r"\.{4,}", "...", normalized)
    return _HORIZONTAL_SPACE.sub(" ", normalized).strip()


def count_syllables(text: str, *, vowels: str = "aeiouáéíóöőúüűy") -> int:
    clean = _VOWEL_TAGS.sub("", text)
    clean = re.sub(r"\[[^\]]*\]", "", clean)
    vowel_set = set(vowels.casefold())
    count = 0
    in_nucleus = False
    for char in clean.casefold():
        if char in vowel_set:
            if not in_nucleus:
                count += 1
            in_nucleus = True
        else:
            in_nucleus = False
    return count


def compute_syllable_budget(seconds: float, *, syllables_per_second: float = 5.5,
                            min_budget: int = 2) -> int:
    return max(min_budget, math.ceil(seconds * syllables_per_second)) if seconds > 0 else min_budget


def validate_normalized_text(spoken_text: str, tags: str = "") -> list[str]:
    problems: list[str] = []
    if not spoken_text.strip():
        problems.append("spoken_text must not be empty")
    if "[" in spoken_text or "]" in spoken_text:
        problems.append("spoken_text contains a square bracket control character")
    stack: list[str] = []
    position = 0
    malformed = False
    for match in _TAG_TOKEN.finditer(spoken_text):
        if "<" in spoken_text[position:match.start()] or ">" in spoken_text[position:match.start()]:
            malformed = True
            break
        closing, name = match.groups()
        if closing:
            if not stack or stack.pop() != name:
                problems.append(f"unbalanced scoped tag: {name}")
                break
        else:
            stack.append(name)
        position = match.end()
    if "<" in spoken_text[position:] or ">" in spoken_text[position:]:
        malformed = True
    if malformed:
        problems.append("malformed scoped tag")
    if stack and not any("unbalanced scoped tag" in problem for problem in problems):
        problems.append(f"unbalanced scoped tag: {stack[-1]}")
    valid = {entry[0] for entry in VOCABULARY} | {entry[0] for entry in EVENTS}
    if tags and tags.strip() not in valid:
        problems.append("tags must be a valid bracketed direction tag")
    return problems


def ingest_and_normalize(raw_text: str, *, tags: str = "", seconds: float = 1.0) -> NormalizedText:
    unannotated, stage_note = split_stage_annotation(raw_text)
    spoken = normalize_dialogue(unannotated)
    problems = validate_normalized_text(spoken, tags)
    return NormalizedText(raw_text, spoken, stage_note, tags,
                          count_syllables(spoken), compute_syllable_budget(seconds),
                          tuple(problems))
