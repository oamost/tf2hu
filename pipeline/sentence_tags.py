"""Every sentence of a voice line gets its own Drama 3 tag group (owner, 2026-12-01).

A Drama 3 direction persists until another replaces it, so a multi-sentence line used to carry one tag group for
all of its sentences: "[worried][shouting] Riadó! Foglalják a középső pontot!".  The owner wants every sentence
tagged on its own, so the reader (and the model) sees the direction of each one.  ``fill`` inserts a tag group in
front of every sentence that has none:

* it inherits the direction in force (the last tag group before it, one-shot events such as ``[laughing]`` excluded);
* a sentence ending in ``!`` whose direction has no delivery tag gets ``[emphasis]`` (an exclamation, e.g.
  "Tegyenek valamit!");
* a new two-voice speaker marker (``<redmond>``) starts without an inherited direction.

Sentences that already start with a tag group are left alone (hand-authored directions win), so ``fill`` is
idempotent.  Used by ``run.emotion_tags apply`` (stored tts_text) and ``run.tts_batch.line_text`` (Drama 3 input).
"""
from __future__ import annotations

import re

from pipeline.drama3_tags import EVENTS

#: How it is said rather than what is felt.
DELIVERY = frozenset({"shouting", "screaming", "emphasis", "whispering", "in a hurry tone",
                      "panicked, speaking fast", "singing", "hysterical"})
#: One-shot sounds: never carried over to the next sentence.
ONE_SHOT = frozenset(t.strip("[]").lower() for t, _ in EVENTS)
MAX_TAGS = 3

_UP = "A-ZÁÉÍÓÖŐÚÜŰ"
_MARKER = re.compile(r"(<[a-z_]+>)")
_GROUP = re.compile(r"(?:\[[^\]]+\]\s*)+")
_TAG = re.compile(r"\[([^\]]+)\]")
# a sentence ends with . ! ? or an ellipsis (optionally a closing quote); the next one starts, after optional tags,
# with a capital letter, a digit, a quote or a scoped tag
_BOUNDARY = re.compile(r"(?<=[.!?…\"”])\s+(?=(?:\[[^\]]+\]\s*)*[" + _UP + r"0-9\"„«(<])")


def _tags(group: str) -> list[str]:
    return [t.strip() for t in _TAG.findall(group)]


def _direction(tags: list[str], current: list[str]) -> list[str]:
    """The direction in force after a tag group: the group without one-shot events, or the old one if only events."""
    kept = [t for t in tags if t.lower() not in ONE_SHOT]
    return kept if kept else current


def _group_for(direction: list[str], sentence: str) -> str:
    tags = list(dict.fromkeys(direction))
    end = sentence.rstrip().rstrip("\"”»)").rstrip()
    if end.endswith("!") and not any(t.lower() in DELIVERY for t in tags):
        tags.append("emphasis")
    if len(tags) > MAX_TAGS:   # keep the delivery tag, drop the extra emotions
        dl = [t for t in tags if t.lower() in DELIVERY]
        tags = [t for t in tags if t.lower() not in DELIVERY][:MAX_TAGS - len(dl)] + dl
    return "".join(f"[{t}]" for t in tags)


def _fill_voice(text: str) -> str:
    direction: list[str] = []
    out = []
    for sentence in _BOUNDARY.split(text):
        if not sentence.strip():
            out.append(sentence)
            continue
        lead = re.match(r"\s*", sentence).group(0)
        body = sentence[len(lead):]
        if not body.startswith("[") and direction:
            body = _group_for(direction, body) + " " + body
        for group in _GROUP.findall(body):
            direction = _direction(_tags(group), direction)
        out.append(lead + body)
    return " ".join(s.strip() for s in out if s.strip())


def fill(tts_text: str) -> str:
    """``tts_text`` with a tag group in front of every sentence (see the module doc)."""
    if not tts_text or "[" not in tts_text:
        return tts_text
    parts = _MARKER.split(tts_text)
    out = []
    for part in parts:
        if _MARKER.fullmatch(part) or not part.strip():
            out.append(part)
        else:
            lead, trail = part[:len(part) - len(part.lstrip())], part[len(part.rstrip()):]
            out.append(lead + _fill_voice(part.strip()) + trail)
    return "".join(out)


def untagged_sentences(tts_text: str) -> int:
    """Number of sentences without their own tag group (0 after ``fill``, except speaker parts without any tag)."""
    n = 0
    for part in _MARKER.split(tts_text or ""):
        if _MARKER.fullmatch(part):
            continue
        n += sum(1 for s in _BOUNDARY.split(part.strip()) if s.strip() and not s.strip().startswith("["))
    return n
