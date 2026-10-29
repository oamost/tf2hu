"""Hash-bound Hungarian dialogue turn maps for recorded scenes.

A scene map binds an ordered turn list to the exact source bytes and the
current Hungarian text by SHA-256. Each turn carries a codepoint span of the
Hungarian text, an English time interval, an optional mutually declared
overlap, and an optional declared pause. Unresolved actors or spans stay
pending; a map is render-ready only when every turn is attributed, spanned
and evidenced. Spans are Python codepoint offsets (end exclusive), never
UTF-8 byte offsets.
"""

import hashlib
import math
import re
from dataclasses import dataclass

DIGEST_RE = re.compile(r"^[0-9a-fA-F]{64}$")
INT_RE = re.compile(r"^-?\d+$")
SPACE_RE = re.compile(r"\s")
STABLE_ID_RE = re.compile(r"^[A-Z][A-Z0-9_]*$")

PAUSE_NONE = -1
PAUSE_TOLERANCE_MS = 100.0

TSV_HEADER = (
    "turn_id\torder\tactor_id\thu_start\thu_end"
    "\ten_start_s\ten_end_s\toverlap_with\tpause_before_ms"
)
TSV_COLUMNS = 9


@dataclass(frozen=True)
class TurnSpec:
    turn_id: str
    order: int
    actor: str
    hu_start: int | None
    hu_end: int | None
    en_start_s: float
    en_end_s: float
    overlap: str
    pause: int


@dataclass(frozen=True)
class ResolvedTurn:
    turn_id: str
    order: int
    actor: str
    hu_start: int | None
    hu_end: int | None
    en_start_s: float
    en_end_s: float
    overlap: str
    pause: int
    resolved: bool
    evidence: str


@dataclass(frozen=True)
class SceneMap:
    scene_id: str
    source_sha256: str
    hu_text_sha256: str
    hu_text: str
    turns: tuple[ResolvedTurn, ...]
    pending_turn_ids: tuple[str, ...]
    render_ready: bool


def _validate_scene_id(scene_id):
    if not isinstance(scene_id, str) or not STABLE_ID_RE.fullmatch(scene_id):
        raise ValueError("scene id must be a stable identifier like SCENE_DEMO_01")


def _validate_digest(value, what):
    if not isinstance(value, str) or not DIGEST_RE.fullmatch(value):
        raise ValueError(f"expected {what} sha256 must be a 64-character hex digest")


def _validate_context(hu_text, expected_hu_sha256, source_bytes,
                      expected_source_sha256, allowed_actors, source_duration_s):
    if not isinstance(source_bytes, (bytes, bytearray)):
        raise ValueError("source_bytes must be a non-empty bytes value")
    source_bytes = bytes(source_bytes)
    if not source_bytes:
        raise ValueError("source_bytes must not be empty")
    _validate_digest(expected_source_sha256, "source bytes")
    source_sha256 = hashlib.sha256(source_bytes).hexdigest()
    if source_sha256 != expected_source_sha256:
        raise ValueError(
            f"stale source bytes: map expects {expected_source_sha256}, "
            f"supplied bytes are {source_sha256}"
        )
    if not isinstance(hu_text, str) or not hu_text:
        raise ValueError("hu_text must be a non-empty string")
    _validate_digest(expected_hu_sha256, "Hungarian text")
    hu_text_sha256 = hashlib.sha256(hu_text.encode("utf-8")).hexdigest()
    if hu_text_sha256 != expected_hu_sha256:
        raise ValueError(
            f"stale Hungarian text: map expects {expected_hu_sha256}, "
            f"current text is {hu_text_sha256}"
        )
    if not isinstance(allowed_actors, frozenset):
        raise ValueError("allowed_actors must be an explicit caller-supplied frozenset")
    for actor in allowed_actors:
        if not isinstance(actor, str) or not actor.strip() or SPACE_RE.search(actor):
            raise ValueError("allowed actor ids must be stable non-blank tokens")
    if isinstance(source_duration_s, bool) or not isinstance(source_duration_s, (int, float)):
        raise ValueError("source_duration_s must be a finite number of seconds")
    duration = float(source_duration_s)
    if not math.isfinite(duration) or duration <= 0.0:
        raise ValueError("source_duration_s must be finite and positive")
    return source_sha256, hu_text_sha256, duration


def _validate_evidence(evidence):
    if evidence is None:
        return
    if not isinstance(evidence, dict):
        raise ValueError("evidence must be a mapping of turn_id to evidence text")
    for turn_id, note in evidence.items():
        if not isinstance(turn_id, str) or not isinstance(note, str):
            raise ValueError("evidence must map turn ids (str) to evidence text (str)")


def _evidence_for(evidence, turn_id):
    if evidence and isinstance(evidence.get(turn_id), str) and evidence[turn_id].strip():
        return evidence[turn_id]
    return ""


def _validate_turn_id_style(turn_id, where):
    if not isinstance(turn_id, str) or not turn_id or turn_id != turn_id.strip() \
            or SPACE_RE.search(turn_id):
        raise ValueError(f"{where} must be a stable non-blank token")


def _validate_turns_structural(turns, allowed_actors):
    if not isinstance(turns, (list, tuple)) or not turns:
        raise ValueError("a scene needs at least one turn")
    for turn in turns:
        if not isinstance(turn, TurnSpec):
            raise ValueError("turns must be TurnSpec objects")
    ids = [t.turn_id for t in turns]
    if len(set(ids)) != len(ids):
        raise ValueError("turn ids must be unique")
    for turn in turns:
        _validate_turn_id_style(turn.turn_id, "turn id")
        if isinstance(turn.order, bool) or not isinstance(turn.order, int):
            raise ValueError("turn order must be an integer")
    if [t.order for t in turns] != list(range(len(turns))):
        raise ValueError("turn order values must be exactly 0..n-1 in list order")
    for turn in turns:
        if not isinstance(turn.actor, str):
            raise ValueError("turn actor must be a string (empty when pending)")
        if turn.actor and turn.actor not in allowed_actors:
            raise ValueError(
                f"actor {turn.actor!r} is not in the caller-supplied allowed set"
            )
        if not isinstance(turn.overlap, str):
            raise ValueError("overlap_with must be a string (empty when none)")
    id_index = {t.turn_id: i for i, t in enumerate(turns)}
    for i, turn in enumerate(turns):
        if turn.overlap:
            if turn.overlap not in id_index:
                raise ValueError(
                    f"overlap_with references unknown turn id {turn.overlap!r} (overlap)"
                )
            if abs(id_index[turn.overlap] - i) != 1:
                raise ValueError(
                    f"turn {turn.turn_id} overlap must name an adjacent turn (overlap)"
                )


def _validate_span(turn, text_length):
    start, end = turn.hu_start, turn.hu_end
    if (start is None) != (end is None):
        raise ValueError(
            f"turn {turn.turn_id} span must be resolved together (both or neither)"
        )
    if start is None:
        return
    for value in (start, end):
        if isinstance(value, bool) or not isinstance(value, int):
            raise ValueError("HU spans must be integer code-point offsets")
    if start < 0 or end < 0:
        raise ValueError("HU span offsets must be non-negative code points")
    if start >= end:
        raise ValueError(f"turn {turn.turn_id} HU span must have start < end")
    if end > text_length:
        raise ValueError(
            f"turn {turn.turn_id} HU span end {end} exceeds text length "
            f"{text_length} (spans are code points, not UTF-8 bytes)"
        )


def _validate_interval(turn, duration):
    for name in ("en_start_s", "en_end_s"):
        value = getattr(turn, name)
        if isinstance(value, bool) or not isinstance(value, (int, float)) \
                or not math.isfinite(value):
            raise ValueError(f"turn {turn.turn_id} {name} must be a finite number of seconds")
    if turn.en_start_s < 0 or turn.en_end_s < 0:
        raise ValueError("EN interval bounds must be zero or later")
    if turn.en_end_s <= turn.en_start_s:
        raise ValueError(f"turn {turn.turn_id} EN interval must have positive length")
    if turn.en_end_s > duration:
        raise ValueError(
            f"turn {turn.turn_id} EN interval end {turn.en_end_s} exceeds "
            f"source duration {duration}"
        )


def _validate_pause(turn):
    if isinstance(turn.pause, bool) or not isinstance(turn.pause, int) \
            or (turn.pause != PAUSE_NONE and turn.pause < 0):
        raise ValueError(
            f"turn {turn.turn_id} pause_before_ms must be -1 or a non-negative integer"
        )


def _validate_coverage(turns, text_length):
    if any(t.hu_start is None for t in turns):
        return
    spans = [(t.hu_start, t.hu_end) for t in turns]
    if min(s for s, _ in spans) != 0:
        raise ValueError("claimed HU coverage must start at text offset 0")
    if max(e for _, e in spans) != text_length:
        raise ValueError("claimed HU coverage must end at the HU text length")
    ordered = sorted(spans)
    for (s0, e0), (s1, _e1) in zip(ordered, ordered[1:]):
        if s1 != e0:
            raise ValueError("claimed HU coverage must be contiguous without gaps or overlaps")
    for first, second in zip(turns, turns[1:]):
        if first.hu_start >= second.hu_start:
            raise ValueError("turn order must follow contiguous HU span order")


def _validate_overlap_pair(a, b):
    if not (a.overlap == b.turn_id and b.overlap == a.turn_id):
        raise ValueError("overlap must be declared on both turns (mutual overlap)")
    if not (a.en_start_s < b.en_end_s and b.en_start_s < a.en_end_s):
        raise ValueError("a declared overlap must actually intersect in time")
    if b.pause != PAUSE_NONE:
        raise ValueError(
            f"turn {b.turn_id} declared pause is impossible with an overlapping "
            f"predecessor {a.turn_id}"
        )


def _validate_pause_against_gap(a, b):
    gap_ms = (b.en_start_s - a.en_end_s) * 1000.0
    if gap_ms < -PAUSE_TOLERANCE_MS:
        raise ValueError(
            "overlapping EN intervals must declare a mutual overlap between "
            f"turns {a.turn_id} and {b.turn_id}"
        )
    declared = b.pause
    if declared == PAUSE_NONE:
        if gap_ms > PAUSE_TOLERANCE_MS:
            raise ValueError(
                f"gap of {gap_ms:.0f} ms between turns {a.turn_id} and {b.turn_id} "
                f"needs a declared pause"
            )
        return
    if abs(declared - gap_ms) > PAUSE_TOLERANCE_MS:
        raise ValueError(
            f"declared pause {declared} ms on turn {b.turn_id} does not match "
            f"the measured {gap_ms:.0f} ms gap"
        )


def _validate_first_turn_start(first, claimed):
    if not claimed:
        return
    start_ms = first.en_start_s * 1000.0
    if first.pause == PAUSE_NONE:
        if start_ms > PAUSE_TOLERANCE_MS:
            raise ValueError(
                f"first turn starts {start_ms:.0f} ms in without a declared pause"
            )
        return
    if abs(first.pause - start_ms) > PAUSE_TOLERANCE_MS:
        raise ValueError(
            f"declared pause {first.pause} ms on first turn does not match "
            f"its {start_ms:.0f} ms start"
        )


def _validate_timeline(turns, claimed):
    for a, b in zip(turns, turns[1:]):
        if a.overlap == b.turn_id or b.overlap == a.turn_id:
            _validate_overlap_pair(a, b)
            continue
        if claimed:
            _validate_pause_against_gap(a, b)
    _validate_first_turn_start(turns[0], claimed)


def load_scene(scene_id, *, hu_text, expected_hu_sha256, source_bytes,
               expected_source_sha256, allowed_actors, source_duration_s,
               turns, evidence=None):
    _validate_scene_id(scene_id)
    source_sha256, hu_text_sha256, duration = _validate_context(
        hu_text, expected_hu_sha256, source_bytes, expected_source_sha256,
        allowed_actors, source_duration_s,
    )
    _validate_evidence(evidence)
    _validate_turns_structural(turns, allowed_actors)
    text_length = len(hu_text)
    for turn in turns:
        _validate_span(turn, text_length)
        _validate_interval(turn, duration)
        _validate_pause(turn)
    claimed = all(t.hu_start is not None for t in turns)
    if claimed:
        _validate_coverage(turns, text_length)
    _validate_timeline(turns, claimed)
    resolved_turns = []
    for turn in turns:
        note = _evidence_for(evidence, turn.turn_id)
        resolved = bool(turn.actor) and turn.actor in allowed_actors \
            and turn.hu_start is not None and bool(note)
        resolved_turns.append(ResolvedTurn(
            turn.turn_id, turn.order, turn.actor, turn.hu_start, turn.hu_end,
            turn.en_start_s, turn.en_end_s, turn.overlap, turn.pause,
            resolved, note,
        ))
    pending = tuple(t.turn_id for t in resolved_turns if not t.resolved)
    return SceneMap(
        scene_id, source_sha256, hu_text_sha256, hu_text,
        tuple(resolved_turns), pending, not pending,
    )


def _int_cell(cell, what, allow_blank=False):
    if allow_blank and cell == "":
        return None
    if not INT_RE.fullmatch(cell):
        raise ValueError(f"{what} must be an integer, got {cell!r}")
    return int(cell)


def _float_cell(cell, what):
    try:
        value = float(cell)
    except (TypeError, ValueError):
        raise ValueError(f"{what} must be a finite number of seconds, got {cell!r}") from None
    if not math.isfinite(value):
        raise ValueError(f"{what} must be finite, got {cell!r}")
    return value


def read_turns_tsv(text):
    if not isinstance(text, str) or not text:
        raise ValueError("turn TSV text must be a non-empty string")
    lines = text.splitlines()
    if lines[0] != TSV_HEADER:
        raise ValueError("turn TSV header must be exact")
    turns = []
    for line_no, line in enumerate(lines[1:], start=2):
        cells = line.split("\t")
        if len(cells) != TSV_COLUMNS:
            raise ValueError(
                f"turn TSV line {line_no} needs {TSV_COLUMNS} columns, got {len(cells)}"
            )
        turn_id, order, actor, h0, h1, s0, s1, overlap, pause = cells
        _validate_turn_id_style(turn_id, "turn id")
        turns.append(TurnSpec(
            turn_id,
            _int_cell(order, "order"),
            actor,
            _int_cell(h0, "hu_start", allow_blank=True),
            _int_cell(h1, "hu_end", allow_blank=True),
            _float_cell(s0, "en_start_s"),
            _float_cell(s1, "en_end_s"),
            overlap,
            _int_cell(pause, "pause_before_ms") if pause != "" else PAUSE_NONE,
        ))
    return turns


def to_tsv(scene_map):
    if not isinstance(scene_map, SceneMap):
        raise ValueError("to_tsv needs a SceneMap")
    rows = [TSV_HEADER]
    for turn in scene_map.turns:
        rows.append("\t".join((
            turn.turn_id,
            str(turn.order),
            turn.actor,
            "" if turn.hu_start is None else str(turn.hu_start),
            "" if turn.hu_end is None else str(turn.hu_end),
            repr(float(turn.en_start_s)),
            repr(float(turn.en_end_s)),
            turn.overlap,
            str(turn.pause),
        )))
    return "\n".join(rows) + "\n"


def load_scene_tsv(tsv_text, scene_id, **context):
    turns = read_turns_tsv(tsv_text)
    context.pop("turns", None)
    return load_scene(scene_id, turns=turns, **context)
