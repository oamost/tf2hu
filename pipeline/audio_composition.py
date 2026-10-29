"""Source-bound, exact-frame PCM16 WAV composition with atomic publication.

Inputs must share their sample rate and channel count; no implicit resampling,
trimming, normalization or timing adjustment occurs. Overlap is opt-in per pair
of turn IDs. Mixing uses a wide accumulator and saturates once at the very end;
the returned clipping count is evidence, not a quality or listening verdict.
"""

from __future__ import annotations

from dataclasses import dataclass
import hashlib
import io
import os
from pathlib import Path
import re
import tempfile
from typing import Sequence
import wave

import numpy as np


@dataclass(frozen=True)
class CompositionTurn:
    turn_id: str
    source_path: Path
    start_frame: int
    source_sha256: str


@dataclass(frozen=True)
class TurnEvidence:
    turn_id: str
    start_frame: int
    frames: int
    source_sha256: str


@dataclass(frozen=True)
class CompositionResult:
    frames: int
    sample_rate: int
    channels: int
    clipped_samples: int
    output_sha256: str
    turns: tuple[TurnEvidence, ...]


def _frame_count(value: int, name: str) -> int:
    if type(value) is not int or value < 0:
        raise ValueError(f"{name} must be a nonnegative integer frame count")
    return value


def _read_turn(turn: CompositionTurn) -> tuple[np.ndarray, int, int]:
    path = Path(turn.source_path)
    if path.is_symlink():
        raise ValueError(f"turn {turn.turn_id}: symlinked source is not allowed")
    if not isinstance(turn.source_sha256, str) or not re.fullmatch(
            r"[0-9a-f]{64}", turn.source_sha256):
        raise ValueError(f"turn {turn.turn_id}: a source SHA-256 hash is required")
    # Hash and decode the same snapshot, not two independently opened versions.
    payload = path.read_bytes()
    if hashlib.sha256(payload).hexdigest() != turn.source_sha256:
        raise ValueError(f"turn {turn.turn_id}: source hash mismatch")
    try:
        with wave.open(io.BytesIO(payload), "rb") as handle:
            if handle.getsampwidth() != 2 or handle.getcomptype() != "NONE":
                raise ValueError(f"turn {turn.turn_id}: source must be PCM16 WAV")
            rate, channels, frames = (handle.getframerate(), handle.getnchannels(),
                                      handle.getnframes())
            pcm = handle.readframes(frames)
    except (wave.Error, EOFError) as exc:
        raise ValueError(f"turn {turn.turn_id}: invalid PCM16 WAV") from exc
    if frames <= 0 or rate <= 0 or channels <= 0:
        raise ValueError(f"turn {turn.turn_id}: empty or invalid PCM16 WAV")
    if len(pcm) != frames * channels * 2:
        raise ValueError(f"turn {turn.turn_id}: truncated PCM16 frames")
    return np.frombuffer(pcm, dtype="<i2").reshape(frames, channels), rate, channels


def compose_pcm16(
    turns: Sequence[CompositionTurn],
    output_path: str | Path,
    *,
    expected_turn_ids: Sequence[str],
    allowed_overlaps: frozenset[tuple[str, str]] = frozenset(),
    total_frames: int | None = None,
) -> CompositionResult:
    """Compose the exact declared ID set into a deterministic PCM16 WAV.

    Offsets and duration are integer *frames*, not interleaved samples. Omitted
    ``total_frames`` means the last source frame; an explicit duration can add
    silence but cannot truncate any turn. Every intersecting pair needs an
    ``allowed_overlaps`` entry (either pair orientation is accepted). No source
    bytes or existing destination are changed on validation or publication error.
    """
    turns = tuple(turns)
    expected = tuple(expected_turn_ids)
    ids = tuple(turn.turn_id for turn in turns)
    if not turns or any(not isinstance(i, str) or not i.strip() for i in (*ids, *expected)):
        raise ValueError("nonempty turns and nonblank exact turn IDs are required")
    if len(set(ids)) != len(ids) or len(set(expected)) != len(expected):
        raise ValueError("duplicate turn IDs")
    if set(ids) != set(expected):
        raise ValueError("turn IDs differ from the expected exact set")
    for turn in turns:
        _frame_count(turn.start_frame, f"turn {turn.turn_id} start_frame")
    if total_frames is not None:
        _frame_count(total_frames, "total_frames")
    permitted = set()
    for pair in allowed_overlaps:
        if (not isinstance(pair, tuple) or len(pair) != 2
                or any(i not in ids for i in pair) or pair[0] == pair[1]):
            raise ValueError("overlap permissions must name two different existing turn IDs")
        permitted.add(frozenset(pair))

    output = Path(output_path)
    if output.is_symlink():
        raise ValueError("symlinked output is not allowed")
    if any(output.resolve() == Path(turn.source_path).resolve() for turn in turns):
        raise ValueError("output cannot overwrite a source")
    loaded = []
    format_pair = None
    for turn in sorted(turns, key=lambda item: (item.start_frame, item.turn_id)):
        pcm, rate, channels = _read_turn(turn)
        if format_pair is not None and format_pair != (rate, channels):
            raise ValueError(f"turn {turn.turn_id}: sample rate or channel count differs")
        format_pair = (rate, channels)
        loaded.append((turn, pcm))
    for index, (turn, pcm) in enumerate(loaded):
        end = turn.start_frame + len(pcm)
        for other, other_pcm in loaded[index + 1:]:
            if other.start_frame >= end:
                break
            if frozenset((turn.turn_id, other.turn_id)) not in permitted:
                raise ValueError(f"undeclared overlap: {turn.turn_id}, {other.turn_id}")
    required_frames = max(turn.start_frame + len(pcm) for turn, pcm in loaded)
    frames = required_frames if total_frames is None else total_frames
    if frames < required_frames:
        raise ValueError("total_frames would truncate a turn")
    rate, channels = format_pair
    mix = np.zeros((frames, channels), dtype=np.int64)
    evidence = []
    for turn, pcm in loaded:
        mix[turn.start_frame:turn.start_frame + len(pcm)] += pcm
        evidence.append(TurnEvidence(turn.turn_id, turn.start_frame,
                                     len(pcm), turn.source_sha256))
    clipped = int(np.count_nonzero((mix < -32768) | (mix > 32767)))
    samples = np.clip(mix, -32768, 32767).astype("<i2").tobytes()
    encoded = io.BytesIO()
    with wave.open(encoded, "wb") as handle:
        handle.setnchannels(channels)
        handle.setsampwidth(2)
        handle.setframerate(rate)
        handle.writeframes(samples)
    payload = encoded.getvalue()
    output.parent.mkdir(parents=True, exist_ok=True)
    staging = None
    try:
        with tempfile.NamedTemporaryFile(mode="wb", prefix="compose-", suffix=".wav",
                                         dir=output.parent, delete=False) as handle:
            staging = Path(handle.name)
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(staging, output)
    finally:
        if staging is not None:
            staging.unlink(missing_ok=True)
    return CompositionResult(frames, rate, channels, clipped,
                             hashlib.sha256(payload).hexdigest(), tuple(evidence))
