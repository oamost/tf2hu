"""III.9 fallback run: Drama 3 clips with a genuine mispronunciation go through F5-TTS.

The Whisper gate (``run.tts_verify``) marks a take ``bad`` when its words do not
come back; Drama 3 mispronounces many short or shouted Hungarian lines and the
owner decided that retakes cannot fix that.  A ``bad`` verdict alone is NOT
enough (hallucinations, swallowed words and spelling noise also give it), so only
ids that the pronunciation classifier (``run.pron_check``) listed in
``state/pron_check/<speaker>.f5.txt`` are re-synthesised with the Hungarian F5-TTS
model (``pipeline.fallback_tts``); the existing verifier then picks the better
take: a fallback take is placed exactly like a retake.

Failing set (read-only): per speaker, the ids listed in
``state/pron_check/<speaker>.f5.txt`` (or exactly the ids of ``--ids-file FILE``)
INTERSECTED with: the NEWEST verdict in ``state/tts_verify/<speaker>.tsv`` is
``bad``, the id is a ``state/lines.tsv`` row with category ``speech`` and rule
``tts``, its Drama 3 wav exists, and it is not in ``state/gap_compact/<speaker>.tsv``
(a clip with unnatural silent gaps needs its gaps cut, not a new engine).  When the
pron_check list is missing and no ``--ids-file`` is given the run refuses with rc 2
and touches nothing.

Reference: one ``ok`` Drama 3 clip of the same speaker, 5-12 s, lowest
``sha256(id)`` (deterministic), newest verdict ``ok``, wav present; its
transcript is the line's ``hungarian`` through ``clean_text``.  Without such a
clip the ``ok`` clip closest to 8 s is used and reported.

Placement (so ``run.tts_verify --only-ids`` keeps the better take):
K = (highest ``attempt`` in the speaker's verify table) + 1, computed at the
moment the take is placed.  The current wav moves to
``<wav dir>/_takes/<stem>.attempt<A>.wav`` -- ``A`` is the clip's own newest
attempt, which is the name its verify row has and the name
``tts_verify.keep_best_take`` looks for (it equals K-1 whenever the clip was
verified in the last pass; ``tts_batch.preserve_take`` names takes the same way).
If that archive name already exists the id is refused and skipped, never
overwritten.  The F5 wav then becomes the final file, ``state/lineage/<speaker>/
<id>.json`` records ``engine: "f5"``, ``attempt: K`` and the reference id, and
``state/fallback_run/<speaker>.tsv`` (id engine attempt reference_id seconds
orig_seconds) makes the run resumable.  Nothing is deleted; nothing else under
``state/`` is touched.

    python -m run.fallback_run --speaker heavy --ids-file ids_in.txt --emit-ids /tmp/ids.txt
    rvc_env/bin/python -m run.tts_verify --speaker heavy --only-ids /tmp/ids.txt

Licence: the F5-TTS Hungarian model is CC-BY-NC-4.0, personal use only.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
import time
from pathlib import Path

from common import paths
from pipeline import fallback_tts
from run import tts_batch as batch
from run import tts_verify as verify

COLUMNS = ("id", "engine", "attempt", "reference_id", "seconds", "orig_seconds")
ENGINE = "f5"
PROGRESS_EVERY = 50
REF_MIN_SECONDS = 5.0
REF_MAX_SECONDS = 12.0
REF_FALLBACK_SECONDS = 8.0


# ---------------------------------------------------------------------------
# Table helpers
# ---------------------------------------------------------------------------

def read_rows(path: Path) -> list[dict]:
    """Rows of a TSV, or nothing when the file does not exist yet."""
    path = Path(path)
    return batch.read_rows(path) if path.is_file() else []


def newest(rows) -> dict[str, dict]:
    """The newest row of every id (the table is append-only)."""
    result: dict[str, dict] = {}
    for row in rows:
        if row.get("id"):
            result[row["id"]] = row
    return result


def newest_attempt(rows, line_id: str) -> int | None:
    row = newest(rows).get(line_id)
    return verify.reads_as_int(row.get("attempt")) if row else None


def sha_rank(line_id: str) -> str:
    """The deterministic tie-break the spec names: lowest sha256(id) first."""
    return hashlib.sha256(line_id.encode("utf-8")).hexdigest()


def duration_of(path) -> float:
    """WAV duration in seconds (header only, no decoding)."""
    import soundfile as sf

    info = sf.info(str(path))
    return info.frames / info.samplerate


# ---------------------------------------------------------------------------
# Failing set, exclusions and the reference clip
# ---------------------------------------------------------------------------

def gap_compacted(speaker: str, state_root: Path | None = None) -> set[str]:
    """Ids ``pipeline.gap_compact`` already cut for this speaker (read-only)."""
    state = Path(state_root) if state_root is not None else paths.STATE
    return {row["id"] for row in read_rows(state / "gap_compact" / f"{speaker}.tsv")
            if row.get("id")}


def speaker_lines(speaker: str, lines) -> list[dict]:
    """The speaker's speakable lines: category speech, rule tts, with an id/path."""
    return [row for row in lines
            if (row.get("speaker") or "").strip() == speaker
            and row.get("id") and row.get("path") and batch.is_speech_tts(row)]


def read_id_list(path: Path) -> set[str]:
    """Ids of a one-id-per-line file (blank lines and ``#`` comments ignored)."""
    ids = set()
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#"):
            ids.add(line)
    return ids


def pron_list_path(speaker: str, state_root: Path | None = None) -> Path:
    """The pronunciation classifier's verdict list for a speaker (``run.pron_check``)."""
    state = Path(state_root) if state_root is not None else paths.STATE
    return state / "pron_check" / f"{speaker}.f5.txt"


def failing_set(speaker: str, *, lines, verify_rows, tts_root: Path | None = None,
                excluded=frozenset(), only_ids=None, include_ok: bool = False) -> list[dict]:
    """Rows of the speaker to send to F5, wav present, ordered.

    A row qualifies when its newest verdict is ``bad``, it is not in ``excluded``
    (gap-compacted ids) and it is listed in ``only_ids`` (the genuine
    pronunciation errors; ``None`` means no such restriction).
    """
    root = Path(tts_root) if tts_root is not None else paths.TTS
    newest_rows = newest(verify_rows)
    selected = []
    for row in speaker_lines(speaker, lines):
        verdict = newest_rows.get(row["id"])
        if verdict is None or verdict.get("verdict") not in (("bad", "ok") if include_ok else ("bad",)):
            continue
        if row["id"] in excluded:
            continue
        if only_ids is not None and row["id"] not in only_ids:
            continue
        wav = batch.output_path(speaker, row["path"], root)
        if not wav.is_file():
            continue
        selected.append(dict(row, wav=wav, verdict=verdict))
    return sorted(selected, key=lambda row: sha_rank(row["id"]))


def _ok_clips(speaker: str, verify_rows, tts_root: Path, duration) -> list[tuple]:
    """``(sha_rank, row, wav, seconds)`` of the speaker's newest-``ok`` clips."""
    root = Path(tts_root)
    found = []
    for row in newest(verify_rows).values():
        if row.get("verdict") != "ok" or not row.get("id"):
            continue
        wav = Path(row.get("path") or "")
        if not wav.is_file():
            continue
        found.append((sha_rank(row["id"]), row, wav, duration(wav)))
    return found


FEMALE_SPEAKERS = frozenset({"administrator", "pauling"})


def native_reference(speaker: str, *, state_root: Path | None = None) -> fallback_tts.Reference | None:
    """A native-Hungarian reference clip (Piper ``hu_HU-imre``/``berta``, ``state/fallback_ref/native_<voice>.{wav,txt}``).

    F5 clones the accent of its reference as well as the timbre.  A Drama 3 clip carries the English-like
    pronunciation we are trying to get rid of, so the reference of the fallback is a native Hungarian reading;
    the timbre does not matter because the voice converter replaces it afterwards.
    """
    state = Path(state_root) if state_root is not None else paths.STATE
    voice = "berta" if speaker in FEMALE_SPEAKERS else "imre"
    wav, text_file = state / "fallback_ref" / f"native_{voice}.wav", state / "fallback_ref" / f"native_{voice}.txt"
    if not (wav.is_file() and text_file.is_file()):
        return None
    import wave
    with wave.open(str(wav), "rb") as handle:
        seconds = handle.getnframes() / handle.getframerate()
    text = fallback_tts.clean_text(text_file.read_text(encoding="utf-8"))
    return fallback_tts.Reference(id=f"native_{voice}", path=wav, text=text, seconds=seconds)


def reference_for_speaker(speaker: str, *, state_root: Path | None = None,
                          tts_root: Path | None = None, lines=None,
                          duration=None, mode: str = "native") -> fallback_tts.Reference | None:
    """The speaker's deterministic clone reference, or ``None`` if there is none.

    ``mode="native"`` (default) uses the native-Hungarian reading when it exists (see ``native_reference``);
    ``mode="speaker"`` (or no native clip) uses one of the speaker's own ``ok`` clips:

    One ``ok`` clip of 5-12 s with the lowest ``sha256(id)``; if no ``ok`` clip
    falls in that window, the ``ok`` clip closest to 8 s (still deterministic).
    """
    state = Path(state_root) if state_root is not None else paths.STATE
    if mode == "native":
        native = native_reference(speaker, state_root=state)
        if native is not None:
            return native
    root = Path(tts_root) if tts_root is not None else paths.TTS
    measure = duration or duration_of
    verify_rows = read_rows(state / "tts_verify" / f"{speaker}.tsv")
    rows = read_rows(state / "lines.tsv") if lines is None else lines
    texts = {row["id"]: row for row in rows if row.get("id")}
    candidates = _ok_clips(speaker, verify_rows, root, measure)
    if not candidates:
        return None
    in_window = [item for item in candidates if REF_MIN_SECONDS <= item[3] <= REF_MAX_SECONDS]
    if in_window:
        _, row, wav, seconds = min(in_window, key=lambda item: item[0])
    else:
        _, row, wav, seconds = min(
            candidates, key=lambda item: (abs(item[3] - REF_FALLBACK_SECONDS), item[0]))
    text = fallback_tts.clean_text((texts.get(row["id"]) or {}).get("hungarian")
                                  or row.get("ref_text") or "")
    if not text:
        return None
    return fallback_tts.Reference(id=row["id"], path=wav, text=text, seconds=seconds)


# ---------------------------------------------------------------------------
# Take placement
# ---------------------------------------------------------------------------

def archive_name(final_wav: Path, attempt: int) -> Path:
    """Where the current take is kept: ``_takes/<stem>.attempt<N>.wav``."""
    return Path(final_wav).parent / batch.TAKES_DIR / f"{Path(final_wav).stem}.attempt{attempt}.wav"


def place_take(final_wav: Path, staged_wav: Path, *, attempt: int) -> Path:
    """Archive the current take, then put the staged one at the final path.

    ``attempt`` is the number of the take being archived (the one the verify
    table already has); a collision is refused by the caller.
    """
    final_wav, staged_wav = Path(final_wav), Path(staged_wav)
    destination = archive_name(final_wav, attempt)
    destination.parent.mkdir(parents=True, exist_ok=True)
    if destination.exists():
        raise FileExistsError(destination)
    os.replace(final_wav, destination)
    os.replace(staged_wav, final_wav)
    return destination


def record_lineage(speaker: str, line_id: str, *, attempt: int, reference_id: str,
                   final_wav: Path, seconds: float, orig_seconds: float,
                   seed: int, state_root: Path | None = None) -> Path:
    """Add the F5 take to the line's lineage file, keeping every earlier record."""
    state = Path(state_root) if state_root is not None else paths.STATE
    target = state / "lineage" / speaker / f"{line_id}.json"
    data = {}
    if target.is_file():
        try:
            data = json.loads(target.read_text(encoding="utf-8"))
        except ValueError:
            data = {}
    data.update({"engine": ENGINE, "attempt": attempt, "reference_id": reference_id,
                 "line_id": line_id, "speaker": speaker,
                 "output_path": str(final_wav)})
    data.setdefault("stages", []).append({
        "artifact": str(final_wav), "attempt": attempt, "component": "fallback_tts/1",
        "engine": ENGINE, "reference_id": reference_id, "seed": seed,
        "seconds": round(seconds, 3), "orig_seconds": round(orig_seconds, 3),
        "stage": "f5.fallback", "status": "complete"})
    target.parent.mkdir(parents=True, exist_ok=True)
    staging = target.with_suffix(".json.tmp")
    staging.write_text(json.dumps(data, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    os.replace(staging, target)
    return target


# ---------------------------------------------------------------------------
# The run
# ---------------------------------------------------------------------------

def _default_synth(device=None):
    """One F5 engine for the whole run, created on first use."""
    engine = fallback_tts.F5Engine(device=device)

    def synth(*, text, out_wav, reference, reference_text, seed, target_seconds):
        return engine.synthesize(text, out_wav, reference=reference,
                                 reference_text=reference_text, seed=seed,
                                 target_seconds=target_seconds)

    return synth


def speakers_with_tables(state_root: Path | None = None) -> list[str]:
    state = Path(state_root) if state_root is not None else paths.STATE
    return sorted(path.stem for path in (state / "tts_verify").glob("*.tsv"))


def run(*, speaker: str | None = None, every: bool = False, limit: int | None = None,
        emit_ids: Path | None = None, dry_run: bool = False, seed: int = fallback_tts.DEFAULT_SEED,
        synth=None, device: str | None = None, state_root: Path | None = None,
        tts_root: Path | None = None, lines=None, duration=None, out=print,
        ids_file: Path | None = None, redo: bool = False, scan: bool = False,
        reference_mode: str = "native") -> int:
    """Run the fallback for one speaker (or ``every``).

    Returns 0, or 2 when the pronunciation list of a speaker is missing and no
    ``ids_file`` overrides it (nothing is touched in that case).
    """
    if speaker is None and not every:
        raise ValueError("give a speaker or --all")
    if speaker is not None and not batch.SLUG.match(speaker):
        raise ValueError("speaker must be a lowercase slug")
    if limit is not None and limit < 0:
        raise ValueError("limit must not be negative")
    state = Path(state_root) if state_root is not None else paths.STATE
    root = Path(tts_root) if tts_root is not None else paths.TTS
    measure = duration or duration_of
    rows = read_rows(state / "lines.tsv") if lines is None else lines
    speakers = [speaker] if speaker else speakers_with_tables(state)
    forced = read_id_list(ids_file) if ids_file is not None else None

    def list_path(name: str) -> Path:
        # --scan: the hidden pronunciation errors found among the clips that PASSED the gate
        return state / "pron_check" / f"{name}.f5scan.txt" if scan else pron_list_path(name, state)

    if forced is None:
        missing = [list_path(name) for name in speakers if not list_path(name).is_file()]
        if missing:
            for path in missing:
                out(f"REFUSED: pronunciation list {path} does not exist; run run.pron_check "
                    f"first or pass --ids-file FILE")
            return 2
    emit = [] if emit_ids is not None else None
    total_clips = total_seconds = skipped = 0
    peak_vram = 0.0
    started = time.monotonic()
    synthier = synth

    for name in speakers:
        verify_rows = read_rows(state / "tts_verify" / f"{name}.tsv")
        excluded = gap_compacted(name, state)
        sidecar = state / "fallback_run" / f"{name}.tsv"
        # --redo ignores the resume sidecar: a further pass with a NEW seed over the still-bad ids
        done = set() if redo else {row["id"] for row in read_rows(sidecar) if row.get("id")}
        allowed = forced if forced is not None else read_id_list(list_path(name))
        selected = failing_set(name, lines=rows, verify_rows=verify_rows,
                               tts_root=root, excluded=excluded, only_ids=allowed, include_ok=scan)
        pending_all = [row for row in selected if row["id"] not in done]
        pending = pending_all[:limit] if limit is not None else pending_all
        out(f"speaker={name} listed={len(allowed)} failing={len(selected)} "
            f"excluded_gap_compact={len(excluded)} "
            f"already_done={len(selected) - len(pending_all)} planned={len(pending)}")
        if not pending:
            continue
        reference = reference_for_speaker(name, state_root=state, tts_root=root, mode=reference_mode,
                                          lines=rows, duration=measure)
        if reference is None:
            out(f"speaker={name}: no usable ok reference clip; skipped")
            continue
        out(f"reference={reference.id} seconds={reference.seconds:.2f} path={reference.path}")
        if dry_run:
            for row in pending:
                out(f"would_synthesise id={row['id']} orig={row.get('original_duration_sec')} "
                    f"text={fallback_tts.clean_text(row.get('tts_text') or row.get('hungarian'))[:60]!r}")
            continue
        if synthier is None:
            synthier = _default_synth(device)
        placed = 0
        for row in pending:
            final_wav = Path(row["wav"])
            current = verify.reads_as_int((newest(verify_rows).get(row["id"]) or {}).get("attempt"))
            attempt = verify.next_attempt(verify_rows)            # K, computed at placement
            archived = current if current is not None else attempt - 1
            if archive_name(final_wav, archived).exists():
                skipped += 1
                out(f"skip id={row['id']}: {archive_name(final_wav, archived)} already exists")
                continue
            orig = row.get("original_duration_sec")
            orig_seconds = float(orig) if orig not in (None, "") else measure(final_wav)
            staged = paths.TMP / "fallback_run" / name / f"{row['id']}.wav"
            text = row.get("tts_text") or row.get("hungarian") or ""
            result = synthier(text=text, out_wav=staged, reference=reference.path,
                              reference_text=reference.text, seed=seed,
                              target_seconds=orig_seconds)
            seconds = float(result.get("seconds") or measure(staged))
            place_take(final_wav, staged, attempt=archived)
            record_lineage(name, row["id"], attempt=attempt, reference_id=reference.id,
                           final_wav=final_wav, seconds=seconds, orig_seconds=orig_seconds,
                           seed=seed, state_root=state)
            batch.append_tsv(sidecar, COLUMNS, [(row["id"], ENGINE, attempt, reference.id,
                                                 f"{seconds:.3f}", f"{orig_seconds:.3f}")])
            placed += 1
            total_clips += 1
            total_seconds += seconds
            peak_vram = max(peak_vram, float(result.get("peak_vram_mib") or 0.0))
            if emit is not None:
                emit.append(row["id"])
            if placed % PROGRESS_EVERY == 0:
                out(f"progress speaker={name} clips={placed}/{len(pending)} "
                    f"seconds={total_seconds:.1f} wall={time.monotonic() - started:.0f}s")
        out(f"speaker={name} placed={placed} skipped={skipped}")

    if emit_ids is not None:
        target = Path(emit_ids)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text("".join(f"{line_id}\n" for line_id in emit or []), encoding="utf-8")
        out(f"emit_ids={len(emit or [])} file={target}")
    out(f"clips={total_clips} audio_seconds={total_seconds:.1f} "
        f"wall_seconds={time.monotonic() - started:.1f} skipped={skipped} "
        f"peak_vram_mib={peak_vram:.0f}")
    return 0


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--speaker", default=None, help="speaker slug")
    parser.add_argument("--all", dest="every", action="store_true",
                        help="every speaker that has a verify table")
    parser.add_argument("--limit", type=int, default=None, help="at most N clips per speaker")
    parser.add_argument("--emit-ids", type=Path, default=None,
                        help="write the synthesised ids, one per line, for tts_verify --only-ids")
    parser.add_argument("--ids-file", type=Path, default=None,
                        help="use exactly these ids (one per line) instead of "
                             "state/pron_check/<speaker>.f5.txt; still only newest-bad, "
                             "non gap-compacted ids")
    parser.add_argument("--dry-run", action="store_true", help="only print the plan")
    parser.add_argument("--seed", type=int, default=fallback_tts.DEFAULT_SEED)
    parser.add_argument("--reference", choices=("native", "speaker"), default="native",
                        help="clone reference: a native-Hungarian reading (default) or one of the speaker's own ok clips")
    parser.add_argument("--scan", action="store_true",
                        help="use state/pron_check/<speaker>.f5scan.txt (hidden errors in clips that passed the gate)")
    parser.add_argument("--redo", action="store_true",
                        help="ignore the resume sidecar (another pass with a new --seed over the still-bad ids)")
    parser.add_argument("--device", default=None)
    args = parser.parse_args(argv)
    if not args.speaker and not args.every:
        parser.error("give --speaker or --all")
    if args.speaker and not batch.SLUG.match(args.speaker):
        parser.error("speaker must be a lowercase slug")
    if args.limit is not None and args.limit < 0:
        parser.error("--limit must not be negative")
    return run(speaker=args.speaker, every=args.every, limit=args.limit,
               emit_ids=args.emit_ids, dry_run=args.dry_run, seed=args.seed, redo=args.redo,
               device=args.device, ids_file=args.ids_file, scan=args.scan,
               reference_mode=args.reference)


if __name__ == "__main__":
    sys.exit(main())
