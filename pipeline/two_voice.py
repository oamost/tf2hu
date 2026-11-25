"""Two-speaker lines: author markers to engine slots, and one reference per voice.

The Mann brothers recordings carry two voices in one clip.  The authored
Hungarian marks the halves with ``<redmond>`` / ``<blutarch>``; Drama 3 spells
the same thing ``<|speaker:N|>``, where ``N`` indexes the ordered reference list
(``pipeline.synthesis_request._SPEAKER_SLOT`` and the ``multi_reference_cond``
option built in ``pipeline.drama3_binding``).  This module does the two pure
parts of that mapping:

* ``rewrite_markers`` turns the two author markers into slot markers and leaves
  every other ``<...>`` marker exactly as authored, so ``Request.problems()``
  keeps rejecting the rows whose other tags are still wrong.
* ``select`` picks one clean reference clip per voice from the lines table.  The
  choice depends on the table alone: the candidate with the lowest
  ``sha256(id)`` wins, so two runs pick the same two clips.

The reference checks themselves stay in the runner (``reference_decision``); it
is passed in as ``decide`` so this module never imports the runner back.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from pathlib import Path

#: Slot order, which is also the order of the references sent to the engine.
SPEAKERS = ("redmond", "blutarch")

#: A clone reference must be long enough to carry the voice and short enough to
#: fit the engine's reference window.
MIN_REFERENCE_SEC = 4.0
MAX_REFERENCE_SEC = 10.0

_MARKER = re.compile(r"<(" + "|".join(SPEAKERS) + r")>")

#: The third voice inside two Mann brothers clips (the father, Zepheniah).  No
#: clean clip of it exists in the lines table, so a reference for it cannot be
#: built. PROVISIONAL (worker's choice, not an owner decision): those half-lines
#: are read with the slot of the row's own voice instead of dropping the row
#: (only MB-0027 and MB-0028 are affected).
EXTRA_SPEAKERS = ("zepheniah",)
_EXTRA_MARKER = re.compile(r"<(" + "|".join(EXTRA_SPEAKERS) + r")>")


def slot_for(name: str) -> int:
    """The engine's speaker slot for one of the two names."""
    return SPEAKERS.index(name)


def has_markers(text: str) -> bool:
    """True when the text carries at least one two-voice author marker."""
    return bool(_MARKER.search(text or ""))


def primary_name(text: str) -> str | None:
    """The first author marker's name: the row's own voice (and its slot)."""
    match = _MARKER.search(text or "")
    return match.group(1) if match else None


def rewrite_markers(text: str, fallback_slot: int | None = None) -> str:
    """``<redmond>`` -> ``<|speaker:0|>``, ``<blutarch>`` -> ``<|speaker:1|>``.

    Everything around the markers (spaces, tabs, the ``[tag]`` groups) is kept
    byte for byte; unknown ``<...>`` markers are not touched.  With
    ``fallback_slot`` set, an extra-voice marker (``EXTRA_SPEAKERS``) is mapped
    onto that slot, because no reference clip exists for it.
    """
    text = _MARKER.sub(lambda match: f"<|speaker:{slot_for(match.group(1))}|>",
                       text or "")
    if fallback_slot is None:
        return text
    return _EXTRA_MARKER.sub(f"<|speaker:{fallback_slot}|>", text)


@dataclass(frozen=True)
class Voice:
    """The one reference clip chosen for one voice."""

    name: str
    line_id: str
    path: str         # clip path as written in the lines table
    audio_path: str   # absolute path handed to the engine
    text: str         # the transcript spoken in that clip

    @property
    def slot(self) -> int:
        return slot_for(self.name)


def seconds(value) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return 0.0


def candidate_key(line_id: str) -> tuple[str, str]:
    """Sort key: the documented ``sha256(id)``; the id breaks exact ties."""
    return hashlib.sha256(line_id.encode("utf-8")).hexdigest(), line_id


def select(rows, english: dict[str, str], input_root: Path,
           decide) -> tuple[tuple[Voice, ...], str]:
    """One voice per name, in slot order; ``((), reason)`` when a voice has none.

    ``decide(row, english, input_root) -> (used, text, reason)`` is the runner's
    reference rule, so both paths judge a clip the same way.
    """
    chosen = []
    for name in SPEAKERS:
        best = None
        for row in rows:
            if (row.get("speaker") or "").strip() != name:
                continue
            if (row.get("category") or "speech").strip() != "speech":
                continue
            if not (row.get("id") or "").strip() or not row.get("path"):
                continue
            duration = seconds(row.get("original_duration_sec"))
            if not MIN_REFERENCE_SEC <= duration <= MAX_REFERENCE_SEC:
                continue
            used, text, _ = decide(row, english, input_root)
            if not used:
                continue
            key = candidate_key(row["id"])
            if best is None or key < best[0]:
                best = (key, row, text)
        if best is None:
            return (), f"no {name} reference"
        _, row, text = best
        chosen.append(Voice(name=name, line_id=row["id"], path=row["path"],
                            audio_path=str(Path(input_root) / row["path"]),
                            text=text))
    return tuple(chosen), "used"
