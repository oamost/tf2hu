"""Deterministic removal of unnatural silent gaps inside generated TTS clips (README III.4).

A neural TTS sometimes leaves seconds of silence in the middle of a line.  Such a clip is far
longer than the original (timing LONG) and Whisper often hallucinates on it, so the clip is
verdict ``bad`` although the words may be fine.  The fix is NOT a new voice (the fallback TTS
must never be used for these clips) but cutting the gap:

* a silent run inside the speech that is >= ``MIN_GAP`` (0.50 s) is cut down to ``KEEP_GAP``
  (0.35 s): half of the kept silence stays on each side, the middle is removed, a 5 ms
  cross-fade joins the two halves;
* shorter pauses are natural and stay untouched, speech samples are never modified, leading and
  trailing silence is left to the mastering step.

Same input bytes -> same output bytes (no randomness).  The old take is moved to
``<wav dir>/_takes/<stem>.attempt<K-1>.wav`` where K is the speaker's next verification attempt, the
same convention ``run/tts_batch.py`` and ``run/tts_verify.py`` use, so the verifier keeps the BETTER of
the two takes after ``python -m run.tts_verify --speaker S --only-ids FILE``.

    python -m pipeline.gap_compact --speaker heavy [--dry-run] [--emit-ids FILE]
    python -m pipeline.gap_compact --all --emit-ids-dir /tmp/gap_ids

Sidecar ``state/gap_compact/<speaker>.tsv`` (``id attempt path orig_seconds new_seconds gaps_cut
seconds_removed max_gap_before``) makes the run resumable and tells the fallback runner which ids it
must NOT touch.  A later ``run.tts_batch`` run over the same rows would treat the changed wav as stale.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import os
import wave
from pathlib import Path

import numpy as np

from common import paths
from run import tts_batch as batch

FRAME_S = 0.010
MIN_GAP_S = 0.50
KEEP_GAP_S = 0.35
XFADE_S = 0.005
HEADER = ("id", "attempt", "path", "orig_seconds", "new_seconds", "gaps_cut",
          "seconds_removed", "max_gap_before")


def read_wav(path: Path) -> tuple[np.ndarray, int, int]:
    """Return (samples float32 shape (n, channels), rate, original sample width)."""
    with wave.open(str(path), "rb") as handle:
        channels, width, rate, frames = (handle.getnchannels(), handle.getsampwidth(),
                                         handle.getframerate(), handle.getnframes())
        raw = handle.readframes(frames)
    if width != 2:
        raise ValueError(f"{path}: only 16-bit PCM is supported (got {width * 8} bit)")
    data = np.frombuffer(raw, dtype="<i2").astype(np.float32) / 32768.0
    return data.reshape(-1, channels), rate, width


def write_wav(path: Path, samples: np.ndarray, rate: int) -> None:
    pcm = np.clip(np.rint(samples * 32768.0), -32768, 32767).astype("<i2")
    tmp = path.with_name(path.name + ".tmp")
    with wave.open(str(tmp), "wb") as handle:
        handle.setnchannels(samples.shape[1])
        handle.setsampwidth(2)
        handle.setframerate(rate)
        handle.writeframes(pcm.tobytes())
    os.replace(tmp, path)


def silence_threshold_db(frame_db: np.ndarray) -> float:
    """-50 dBFS, lowered for very quiet clips so soft speech is not called silence."""
    peak = float(frame_db.max()) if len(frame_db) else -90.0
    return max(-60.0, min(-50.0, peak - 40.0))


def find_gaps(samples: np.ndarray, rate: int, *, min_gap_s: float = MIN_GAP_S) -> list[tuple[int, int]]:
    """Sample ranges [start, end) of silent runs INSIDE the speech that are >= min_gap_s."""
    mono = samples.mean(axis=1)
    hop = max(int(round(rate * FRAME_S)), 1)
    frames = len(mono) // hop
    if frames == 0:
        return []
    rms = np.sqrt((mono[:frames * hop].reshape(frames, hop) ** 2).mean(axis=1))
    frame_db = 20.0 * np.log10(rms + 1e-9)
    loud = frame_db > silence_threshold_db(frame_db)
    voiced = np.flatnonzero(loud)
    if len(voiced) == 0:
        return []
    first, last = int(voiced[0]), int(voiced[-1])
    gaps, run_start = [], None
    for index in range(first, last + 1):
        if not loud[index]:
            if run_start is None:
                run_start = index
        elif run_start is not None:
            if (index - run_start) * FRAME_S >= min_gap_s - 1e-9:
                gaps.append((run_start * hop, index * hop))
            run_start = None
    return gaps


def compact(samples: np.ndarray, rate: int, *, min_gap_s: float = MIN_GAP_S,
            keep_gap_s: float = KEEP_GAP_S, xfade_s: float = XFADE_S):
    """Return (new samples, gaps cut, seconds removed, longest gap before in seconds)."""
    gaps = find_gaps(samples, rate, min_gap_s=min_gap_s)
    if not gaps:
        return samples, 0, 0.0, 0.0
    keep = int(round(keep_gap_s * rate))
    half = keep // 2
    fade = max(int(round(xfade_s * rate)), 1)
    segments, cursor, removed = [], 0, 0
    for start, end in gaps:
        cut_from, cut_to = start + half, end - (keep - half)
        if cut_to - cut_from <= 2 * fade:  # nothing worth cutting
            continue
        segments.append(samples[cursor:cut_from])
        cursor = cut_to
        removed += cut_to - cut_from
    segments.append(samples[cursor:])
    if len(segments) == 1:
        return samples, 0, 0.0, 0.0
    # Linear cross-fade at every junction: both sides are near-silent, the fade only avoids a step.
    result = segments[0].copy()
    ramp = np.linspace(1.0, 0.0, fade, dtype=np.float32)[:, None]
    for nxt in segments[1:]:
        result[-fade:] = result[-fade:] * ramp + nxt[:fade] * (1.0 - ramp)
        result = np.concatenate([result, nxt[fade:]], axis=0)
    cuts = len(segments) - 1
    longest = max(end - start for start, end in gaps) / rate
    return result, cuts, removed / rate, longest


def next_attempt(speaker: str) -> int:
    """Highest verification attempt of the speaker's table plus one (0 -> 1 when verified once)."""
    table = paths.STATE / "tts_verify" / f"{speaker}.tsv"
    if not table.is_file():
        return 1
    with table.open(encoding="utf-8", newline="") as fh:
        attempts = [int(r.get("attempt") or 0) for r in csv.DictReader(fh, delimiter="\t")]
    return max(attempts, default=0) + 1


def sidecar_path(speaker: str) -> Path:
    return paths.STATE / "gap_compact" / f"{speaker}.tsv"


def read_sidecar(speaker: str) -> dict[str, dict]:
    path = sidecar_path(speaker)
    if not path.is_file():
        return {}
    with path.open(encoding="utf-8", newline="") as fh:
        return {row["id"]: row for row in csv.DictReader(fh, delimiter="\t")}


def process_speaker(speaker: str, *, dry_run: bool = False, emit_ids: Path | None = None,
                    tts_root: Path | None = None, state_root: Path | None = None,
                    only_ids: set[str] | None = None) -> dict:
    rows = [r for r in batch.read_rows(paths.STATE / "lines.tsv")
            if r["speaker"] == speaker and batch.is_speech_tts(r)]
    if only_ids is not None:
        rows = [r for r in rows if r["id"] in only_ids]
    done = read_sidecar(speaker)
    attempt = next_attempt(speaker)
    changed, scanned, skipped = [], 0, 0
    new_rows = []
    for row in rows:
        target = batch.output_path(speaker, row["path"], tts_root)
        # an explicit id list overrides the sidecar: a replaced take has to be compacted again
        if not target.is_file() or (only_ids is None and row["id"] in done):
            skipped += 1 if row["id"] in done else 0
            continue
        scanned += 1
        samples, rate, _width = read_wav(target)
        out, cuts, removed, longest = compact(samples, rate)
        if cuts == 0:
            continue
        orig_s, new_s = len(samples) / rate, len(out) / rate
        if not dry_run:
            archive = target.parent / batch.TAKES_DIR / f"{target.stem}.attempt{attempt - 1}.wav"
            k = 0   # a preserved take of this attempt number may exist already: never overwrite it, use the ``-k`` suffix
            while archive.exists():
                k += 1
                archive = target.parent / batch.TAKES_DIR / f"{target.stem}.attempt{attempt - 1}-{k}.wav"
            archive.parent.mkdir(parents=True, exist_ok=True)
            os.replace(target, archive)
            write_wav(target, out, rate)
        changed.append(row["id"])
        new_rows.append((row["id"], attempt, str(target), f"{orig_s:.3f}", f"{new_s:.3f}",
                         cuts, f"{removed:.3f}", f"{longest:.3f}"))
    if new_rows and not dry_run:
        batch.append_tsv(sidecar_path(speaker), HEADER, new_rows)
    if emit_ids is not None:
        Path(emit_ids).write_text("".join(f"{i}\n" for i in changed), encoding="utf-8")
    return {"speaker": speaker, "scanned": scanned, "changed": len(changed),
            "seconds_removed": sum(float(r[6]) for r in new_rows), "attempt": attempt,
            "skipped_done": skipped}


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--speaker")
    group.add_argument("--all", action="store_true")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--only-ids", type=Path, default=None,
                        help="single speaker: only these ids (one per line); the sidecar is ignored, so a replaced take is compacted again")
    parser.add_argument("--emit-ids", type=Path, default=None, help="ids changed (single speaker)")
    parser.add_argument("--emit-ids-dir", type=Path, default=None, help="with --all: one <speaker>.txt each")
    args = parser.parse_args(argv)
    if args.all:
        speakers = sorted({r["speaker"] for r in batch.read_rows(paths.STATE / "lines.tsv")
                           if batch.is_speech_tts(r)})
    else:
        speakers = [args.speaker]
    total = 0
    for speaker in speakers:
        emit = args.emit_ids
        if args.emit_ids_dir is not None:
            args.emit_ids_dir.mkdir(parents=True, exist_ok=True)
            emit = args.emit_ids_dir / f"{speaker}.txt"
        only = None
        if args.only_ids is not None:
            only = {line.strip() for line in args.only_ids.read_text(encoding="utf-8").splitlines() if line.strip()}
        report = process_speaker(speaker, dry_run=args.dry_run, emit_ids=emit, only_ids=only)
        total += report["changed"]
        print(f"{speaker:<14} scanned={report['scanned']:>5} changed={report['changed']:>4} "
              f"removed={report['seconds_removed']:.0f}s attempt={report['attempt']} "
              f"already={report['skipped_done']}{' (dry run)' if args.dry_run else ''}")
    print(f"total changed: {total}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
