"""Resumable Drama 3 batch runner for Hungarian TTS (README III.2, III.4, III.5).

The runner reads translated speech lines, gives every line its own English clip as
the clone reference, synthesises in batches and writes a take-lineage record next
to the audio, so a later invocation can tell an accepted take from a failed one
and never overwrite evidence.

Resume is content-bound, not name-bound: a row is skipped only when its WAV exists
*and* the stored lineage has a selected complete attempt plus a complete raw stage
whose measured output hash equals the bytes now on disk.  Anything else is
re-synthesised, and an existing file is moved into ``_takes/`` first.

GPU discipline lives in this module's CLI surface only: one speaker, one batch of
``--batch-size`` requests per engine invocation, and ``--cpu-expert-layers`` is a
flag because another job may already hold part of the card.

Rows whose text carries ``<redmond>`` / ``<blutarch>`` hold two voices in one
clip: they get ``<|speaker:N|>`` markers and two ordered reference clips instead
of the own-clip clone (``pipeline.two_voice``); every other row is unchanged.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
import posixpath
import re
import time
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

from common import paths
from pipeline import drama3_adapter, take_lineage, two_voice
from pipeline.synthesis_request import Reference, Request, Sampling

SLUG = re.compile(r"^[a-z0-9][a-z0-9_-]*$")
VO_PREFIX = "sound/vo/"
MIN_ENGLISH_CHARS = 4
LOOP_SHARE = 0.5
TAKES_DIR = "_takes"
REFS_HEADER = ("id", "path", "ref_used", "english", "reason")
TIMING_HEADER = ("speaker", "id", "path", "original_sec", "generated_sec",
                 "ratio", "risk")
LINEAGE_VERSION = take_lineage.LINEAGE_VERSION


# ---------------------------------------------------------------------------
# Table and path helpers
# ---------------------------------------------------------------------------

def read_rows(path: Path) -> list[dict]:
    """Read a tab-separated lines table; every value stays a string."""
    with Path(path).open(encoding="utf-8", newline="") as stream:
        return list(csv.DictReader(stream, delimiter="\t"))


def load_english(path: Path) -> dict[str, str]:
    """Whisper transcripts by source path; a missing table is not an error."""
    if not Path(path).is_file():
        return {}
    return {row["path"].strip(): (row.get("english") or "").strip()
            for row in read_rows(path) if row.get("path")}


def row_key(row: dict) -> str:
    """The row id; a row without one (584 of the 913 nonspeech/rvc_only rows have an empty id) gets the stable id
    ``NS-<sha1(path)[:10]>`` so that the RVC conversion and the mastering do not silently skip it."""
    row_id = (row.get("id") or "").strip()
    if row_id:
        return row_id
    path = (row.get("path") or "").strip()
    return "NS-" + hashlib.sha1(path.encode("utf-8")).hexdigest()[:10] if path else ""


def is_speech_tts(row: dict) -> bool:
    """Only speech rows with the tts rule are synthesised.

    An override table (for example the pilot lines) carries no category or rule
    columns; there the row is speech/tts by construction.
    """
    category = (row.get("category") or "speech").strip()
    rule = (row.get("rule") or "tts").strip()
    return category == "speech" and rule == "tts"


def relative_clip(path_text: str) -> str:
    """The clip path relative to the voiced-audio root, without its extension."""
    text = path_text.strip().replace("\\", "/")
    while text.startswith("./"):
        text = text[2:]
    if text.startswith(VO_PREFIX):
        text = text[len(VO_PREFIX):]
    parts = posixpath.normpath(text).split("/")
    if not text or any(part in ("..", ".") for part in parts):
        raise ValueError(f"unsafe clip path: {path_text}")
    return posixpath.splitext(text)[0]


def output_path(speaker: str, source_path: str, tts_root: Path | None = None) -> Path:
    """``tts/<speaker>/<path without sound/vo/ and extension>.wav``."""
    root = Path(tts_root) if tts_root is not None else paths.TTS
    return root / speaker / (relative_clip(source_path) + ".wav")


def seed_for(line_id: str, attempt: int = 0) -> int:
    """The documented deterministic seed; the attempt number is part of the key."""
    key = line_id if attempt == 0 else f"{line_id}#{attempt}"
    return int(hashlib.sha256(key.encode("utf-8")).hexdigest()[:8], 16) % 2 ** 31


def timing_risk(original_sec: float, generated_sec: float) -> str:
    if generated_sec > original_sec * 1.15:
        return "LONG"
    if original_sec > 0.5 and generated_sec < original_sec * 0.6:
        return "SHORT"
    return "OK"


# ---------------------------------------------------------------------------
# Reference selection (README III.2)
# ---------------------------------------------------------------------------

def reference_decision(row: dict, english: dict[str, str],
                       input_root: Path | None = None) -> tuple[bool, str, str]:
    """Return ``(used, english_text, reason)`` for one row, deterministically."""
    root = Path(input_root) if input_root is not None else paths.INPUT
    text = ((row.get("english") or "").strip()
            or (english.get(row.get("path", "")) or "")).strip()
    if not text:
        return False, "", "missing_english"
    if len(text) < MIN_ENGLISH_CHARS:
        return False, text, "too_short"
    compact = "".join(char for char in text.lower() if not char.isspace())
    if compact:
        share = max(Counter(compact).values()) / len(compact)
        if share > LOOP_SHARE:
            return False, text, "asr_loop"
    if "subtitles" in text.lower():
        return False, text, "subtitles"
    if not (root / row.get("path", "")).is_file():
        return False, text, "missing_audio"
    return True, text, "used"


def line_text(row: dict) -> str:
    """The authored text of a row (``tts_text`` first, the plain line second) with the approved
    respellings of ``mapping/tts_lexicon.tsv`` applied (TTS input only, the line itself is unchanged); every
    sentence gets its own tag group (``pipeline.sentence_tags``; a no-op on stored texts, a net for fix variants)."""
    from common import tts_lexicon
    from pipeline.sentence_tags import fill
    return tts_lexicon.apply(fill(row.get("tts_text") or "") or row.get("hungarian") or "")


def build_request(row: dict, *, english_text: str, use_reference: bool,
                  target: Path, seed: int, input_root: Path | None = None,
                  text: str | None = None, references=None) -> Request:
    """A request for one row.

    A two-voice row passes its own rewritten ``text`` and its ordered
    ``references``; every other row uses the single-clone default.
    """
    root = Path(input_root) if input_root is not None else paths.INPUT
    if references is None:
        references = ()
        if use_reference:
            references = (Reference(audio_path=str(root / row["path"]),
                                    text=english_text),)
    return Request(line_id=row["id"],
                   text=line_text(row) if text is None else text,
                   output_path=str(target), language="hu",
                   references=tuple(references), sampling=Sampling(seed=seed))


# ---------------------------------------------------------------------------
# Take lineage persistence and the resume lookup
# ---------------------------------------------------------------------------

def lineage_path(speaker: str, line_id: str, state_root: Path | None = None) -> Path:
    root = Path(state_root) if state_root is not None else paths.STATE
    return root / "lineage" / speaker / (re.sub(r"[^A-Za-z0-9._-]+", "_", line_id) + ".json")


def write_lineage(path: Path, data: dict) -> None:
    """Write one lineage file atomically (never a half-readable record)."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    body = dict(data)
    body.setdefault("lineage_version", LINEAGE_VERSION)
    body["recorded_at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
    staging = path.with_suffix(path.suffix + ".tmp")
    staging.write_text(json.dumps(body, ensure_ascii=False, sort_keys=True, indent=1) + "\n",
                       encoding="utf-8")
    os.replace(staging, path)


def read_lineage(path: Path) -> dict | None:
    """Read and version-check a lineage file; a corrupt record is simply unusable."""
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict) or data.get("lineage_version") != LINEAGE_VERSION:
        return None
    return data


def _valid_records(items, kind) -> list:
    records = []
    for item in items or []:
        try:
            record = take_lineage.record_from_dict(item)
        except (ValueError, TypeError, KeyError):
            continue
        if isinstance(record, kind):
            records.append(record)
    return records


def lineage_accepted(path: Path, target: Path) -> bool:
    """True only when the stored record accepts the bytes currently on disk."""
    data = read_lineage(path)
    if not data or not data.get("accepted"):
        return False
    target = Path(target)
    evidence = take_lineage.artifact_evidence(target)
    if evidence is None:
        return False
    attempts = _valid_records(data.get("attempts"), take_lineage.AttemptRecord)
    if not any(record.selected and record.status == "complete" for record in attempts):
        return False
    for record in _valid_records(data.get("stages"), take_lineage.StageRecord):
        if record.status == "complete" and record.output_sha256 == evidence.sha256 \
                and record.output_bytes == evidence.bytes:
            return True
    return False


def newest_verified_attempt(speaker: str, line_id: str, state: Path) -> int | None:
    """Attempt number of the newest row of ``line_id`` in the speaker's verify table (None: not verified)."""
    table = Path(state) / "tts_verify" / f"{speaker}.tsv"
    if not table.is_file():
        return None
    newest = None
    with table.open(encoding="utf-8", newline="") as fh:
        for row in csv.DictReader(fh, delimiter="\t"):
            if row.get("id") == line_id:
                try:
                    newest = int(row.get("attempt") or 0)
                except ValueError:
                    pass
    return newest


def preserve_take(target: Path, attempt: int, archived_as: int | None = None) -> Path | None:
    """Move an existing take into ``_takes/``; never delete audio evidence.

    The archive name carries the attempt number OF THE TAKE that is moved (``archived_as``), which is what
    ``run/tts_verify.py`` looks up when it swaps a worse retake back.  Default: ``attempt - 1``.
    """
    target = Path(target)
    if not target.is_file():
        return None
    takes = target.parent / TAKES_DIR
    takes.mkdir(parents=True, exist_ok=True)
    if attempt > 0:
        own = attempt - 1 if archived_as is None else archived_as
        name = f"{target.stem}.attempt{own}{target.suffix}"
    else:
        name = f"{target.stem}.stale{target.suffix}"
    destination = takes / name
    counter = 2
    while destination.exists():
        if attempt > 0:
            destination = takes / f"{target.stem}.attempt{own}-{counter}{target.suffix}"
        else:
            destination = takes / f"{target.stem}.stale-{counter}{target.suffix}"
        counter += 1
    os.replace(target, destination)
    return destination


# ---------------------------------------------------------------------------
# Small TSV writers
# ---------------------------------------------------------------------------

def write_tsv(path: Path, header, rows) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    staging = path.with_suffix(path.suffix + ".tmp")
    with staging.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream, delimiter="\t", lineterminator="\n")
        writer.writerow(header)
        writer.writerows(rows)
    os.replace(staging, path)


def append_tsv(path: Path, header, rows) -> None:
    """Append rows, writing the header only to a new or empty file."""
    path = Path(path)
    if not rows:
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    new = not path.is_file() or path.stat().st_size == 0
    with path.open("a", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream, delimiter="\t", lineterminator="\n")
        if new:
            writer.writerow(header)
        writer.writerows(rows)


def merge_rejected(path: Path, rows, resolved=()) -> None:
    """Keep earlier rejections, replace by id, drop ids that just became valid."""
    merged = {}
    if Path(path).is_file():
        for row in read_rows(path):
            if row.get("id"):
                merged[row["id"]] = row.get("reason") or ""
    for line_id in resolved:
        merged.pop(line_id, None)
    for line_id, reason in rows:
        merged[line_id] = reason
    if not merged and not Path(path).is_file():
        return
    write_tsv(path, ("id", "reason"), sorted(merged.items()))


# ---------------------------------------------------------------------------
# Log (same shape and one-write discipline as run/rvc_train.py)
# ---------------------------------------------------------------------------

def emit(log_path: Path, session: str, event: str, *, speaker: str = "-",
         batch: str = "-", line: str = "-", elapsed_s: int = 0,
         detail: str = "", level: str = "INFO") -> None:
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    detail = re.sub(r"\s+", " ", detail).strip()[:240] or "-"
    text = (f"[{now}] [{session}] [TTS] [{level}] event={event} speaker={speaker} "
            f"batch={batch} line={line} elapsed_s={elapsed_s} detail={detail}\n").encode()
    Path(log_path).parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(log_path, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o644)
    try:
        if os.write(fd, text) != len(text):
            raise OSError("incomplete log append")
    finally:
        os.close(fd)


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

def _plan_rows(rows, speaker, attempt, tts_root, input_root, english, table=()):
    """One plan per row; a two-voice row gets slot text and two references."""
    voices, voice_reason, prepared = (), "used", False
    plans = []
    for row in rows:
        target = output_path(speaker, row["path"], tts_root)
        seed = seed_for(row["id"], attempt)
        text = line_text(row)
        if two_voice.has_markers(text):
            if not prepared:
                voices, voice_reason = two_voice.select(
                    table, english,
                    Path(input_root) if input_root is not None else paths.INPUT,
                    reference_decision)
                prepared = True
            problem = None if voice_reason == "used" else f"two_voice: {voice_reason}"
            references = () if problem else tuple(
                Reference(audio_path=voice.audio_path, text=voice.text)
                for voice in voices)
            if problem:
                ref_rows = [(row["id"], row["path"], "no", "", voice_reason)]
            else:
                ref_rows = [(row["id"], voice.path, "yes",
                             re.sub(r"\s+", " ", voice.text),
                             f"slot{voice.slot}:{voice.name}") for voice in voices]
            own = two_voice.primary_name(text)
            plans.append({
                "row": row, "target": target, "used": bool(references),
                "english": "", "reason": problem or "two_voice", "problem": problem,
                "request": build_request(
                    row, english_text="", use_reference=False, target=target,
                    seed=seed, input_root=input_root,
                    text=two_voice.rewrite_markers(
                        text, two_voice.slot_for(own) if own else None),
                    references=references),
                "ref_rows": ref_rows})
            continue
        used, english_text, reason = reference_decision(row, english, input_root)
        request = build_request(row, english_text=english_text, use_reference=used,
                                target=target, seed=seed, input_root=input_root)
        plans.append({"row": row, "target": target, "used": used,
                      "english": english_text, "reason": reason, "problem": None,
                      "request": request,
                      "ref_rows": [(row["id"], row["path"], "yes" if used else "no",
                                    re.sub(r"\s+", " ", english_text), reason)]})
    return plans


def run(*, speaker: str, lines: Path | None = None, english: Path | None = None,
        limit: int | None = None, batch_size: int = 48, attempt: int = 0,
        only_ids: Path | None = None, cpu_expert_layers: int | None = None,
        threads: int = 4, dry_run: bool = False, state_root: Path | None = None,
        tts_root: Path | None = None, input_root: Path | None = None,
        staging_root: Path | None = None, log_path: Path | None = None,
        session: str | None = None, run_sequence=None) -> int:
    """Process one speaker; returns 0 unless a batch was left incomplete."""
    if not SLUG.match(speaker):
        raise ValueError("speaker must be a lowercase slug")
    if batch_size < 1 or attempt < 0:
        raise ValueError("batch_size must be positive and attempt non-negative")
    state = Path(state_root) if state_root is not None else paths.STATE
    tts = Path(tts_root) if tts_root is not None else paths.TTS
    source = Path(lines) if lines is not None else state / "lines.tsv"
    english_table = Path(english) if english is not None else state / "english.tsv"
    staging = (Path(staging_root) if staging_root is not None
               else Path(paths.TMP) / "tts_staging") / speaker
    log = Path(log_path) if log_path is not None else paths.LOG
    session = session or os.environ.get("TF2HU_SESSION") or f"tts-{speaker}"
    layers = (drama3_adapter.CPU_EXPERT_LAYERS_BF16_24GB
              if cpu_expert_layers is None else cpu_expert_layers)
    runner = run_sequence or drama3_adapter.run_sequence
    start = _monotonic()

    table = read_rows(source)
    allowed = None
    if only_ids is not None:
        allowed = {line.strip() for line in Path(only_ids).read_text(
            encoding="utf-8").splitlines() if line.strip()}
    rows, seen = [], set()
    for row in table:
        row_speaker = (row.get("speaker") or "").strip()
        if row_speaker and row_speaker != speaker:
            continue
        if not is_speech_tts(row) or not row.get("id") or not row.get("path"):
            continue
        if allowed is not None and row["id"] not in allowed:
            continue
        if row["id"] in seen:
            continue
        seen.add(row["id"])
        rows.append(row)
    table_rows = len(table)
    if limit is not None:
        rows = rows[:limit]

    plans = _plan_rows(rows, speaker, attempt, tts, input_root,
                       load_english(english_table), table)

    refs_path = state / "refs" / f"{speaker}.tsv"
    write_tsv(refs_path, REFS_HEADER,
              [ref for plan in plans for ref in plan["ref_rows"]])

    rejected = [(p["row"]["id"],
                 "; ".join(p["request"].problems()) or (p["problem"] or ""))
                for p in plans if p["request"].problems() or p["problem"]]
    rejected_ids = {line_id for line_id, _ in rejected}
    merge_rejected(state / "tts_rejected.tsv", rejected,
                   resolved=[p["row"]["id"] for p in plans
                             if p["row"]["id"] not in rejected_ids])

    for line_id, reason in rejected:
        emit(log, session, "reject", speaker=speaker, line=line_id,
             elapsed_s=_elapsed(start), detail=reason, level="WARN")

    pending, skipped = [], 0
    for plan in plans:
        if plan["row"]["id"] in rejected_ids:
            continue
        # A new take (attempt > 0) always re-synthesises: the seed changed.
        if attempt == 0 and lineage_accepted(
                lineage_path(speaker, plan["row"]["id"], state), plan["target"]):
            skipped += 1
            continue
        pending.append(plan)

    no_reference = sum(1 for p in plans if not p["used"])
    emit(log, session, "start", speaker=speaker,
         detail=(f"table_rows={table_rows} rows={len(rows)} skipped_done={skipped} "
                 f"no_ref={no_reference} rejected={len(rejected)} pending={len(pending)} "
                 f"attempt={attempt} source={source}"),
         elapsed_s=0)

    if dry_run:
        print(f"speaker={speaker} table_rows={table_rows} rows={len(rows)} "
              f"skipped_done={skipped} no_ref={no_reference} "
              f"rejected={len(rejected)} pending={len(pending)} "
              f"batch_size={batch_size} attempt={attempt}")
        return 0

    def run_resilient(chunk, label):
        """Synthesise ``chunk``; if the engine call dies, halve it and retry.

        One request that the engine cannot render (for example "Drama 3 ended
        before producing an audio frame") used to take its 47 neighbours down
        with it.  Bisecting isolates the bad line(s): the good halves are kept.
        Returns ({line_id: item}, [(plan, exception), ...]).
        """
        try:
            result = runner([plan["request"] for plan in chunk],
                            staging_dir=str(staging),
                            cpu_expert_layers=layers, threads=threads)
            return {item["line_id"]: item for item in result.get("items", [])}, []
        except Exception as exc:  # a dead batch must not stop the rest
            if len(chunk) == 1:
                return {}, [(chunk[0], exc)]
            emit(log, session, "split", speaker=speaker, batch=label,
                 elapsed_s=_elapsed(start),
                 detail=f"engine call failed for {len(chunk)} lines, retrying as "
                        f"{len(chunk) // 2}+{len(chunk) - len(chunk) // 2}",
                 level="WARN")
            middle = len(chunk) // 2
            left_items, left_failed = run_resilient(chunk[:middle], label)
            right_items, right_failed = run_resilient(chunk[middle:], label)
            return {**left_items, **right_items}, left_failed + right_failed

    failures = 0
    total_batches = (len(pending) + batch_size - 1) // batch_size
    for index in range(total_batches):
        chunk = pending[index * batch_size:(index + 1) * batch_size]
        label = f"{index + 1}/{total_batches}"
        # Never overwrite audio: a replaced take is moved aside first.
        moved = [preserve_take(plan["target"], attempt,
                               newest_verified_attempt(speaker, plan["row"]["id"], state))
                 for plan in chunk]
        moved = [path.name for path in moved if path is not None]
        emit(log, session, "batch", speaker=speaker, batch=label,
             elapsed_s=_elapsed(start),
             detail=f"start n={len(chunk)} preserved={len(moved)}")
        items, failed = run_resilient(chunk, label)
        failed_ids = {plan["row"]["id"] for plan, _exc in failed}
        for plan, exc in failed:
            failures += 1
            attempts_by_id = getattr(exc, "attempt_records", {}) or {}
            # The command line fills the first 200 chars of str(exc); the cause is in
            # the engine's stderr tail (for example "out of memory").
            stderr = getattr(exc, "stderr", None)
            reason = (f"rc={getattr(exc, 'returncode', '?')} stderr_tail="
                      + " ".join(str(stderr).split())[-170:]) if stderr else str(exc)[:200]
            write_lineage(
                lineage_path(speaker, plan["row"]["id"], state),
                {"line_id": plan["row"]["id"], "speaker": speaker,
                 "output_path": str(plan["target"]), "attempt": attempt,
                 "ref_used": plan["used"], "accepted": False,
                 "attempts": attempts_by_id.get(plan["row"]["id"], []),
                 "stages": []})
            emit(log, session, "fail", speaker=speaker, batch=label,
                 line=plan["row"]["id"], elapsed_s=_elapsed(start),
                 detail=reason, level="ERROR")
        timing = []
        for plan in chunk:
            if plan["row"]["id"] in failed_ids:
                continue
            item = items.get(plan["row"]["id"])
            if item is None:
                failures += 1
                emit(log, session, "fail", speaker=speaker, batch=label,
                     line=plan["row"]["id"], elapsed_s=_elapsed(start),
                     detail="no item returned by the engine", level="ERROR")
                continue
            write_lineage(
                lineage_path(speaker, plan["row"]["id"], state),
                {"line_id": plan["row"]["id"], "speaker": speaker,
                 "output_path": item.get("output_path") or str(plan["target"]),
                 "attempt": attempt, "ref_used": plan["used"], "accepted": True,
                 "attempts": item.get("attempt_records", []),
                 "stages": item.get("stages", [])})
            generated = float(item.get("audio_duration_ms") or 0.0) / 1000.0
            original = _seconds(plan["row"].get("original_duration_sec"))
            risk = timing_risk(original, generated)
            ratio = generated / original if original > 0 else 0.0
            timing.append((speaker, plan["row"]["id"], plan["row"]["path"],
                           f"{original:.3f}", f"{generated:.3f}",
                           f"{ratio:.3f}", risk))
            emit(log, session, "clip", speaker=speaker, batch=label,
                 line=plan["row"]["id"], elapsed_s=_elapsed(start),
                 detail=(f"generated_s={generated:.3f} original_s={original:.3f} "
                         f"risk={risk} ref={'yes' if plan['used'] else 'no'}"))
        append_tsv(state / "timing_report.tsv", TIMING_HEADER, timing)
        emit(log, session, "batch", speaker=speaker, batch=label,
             elapsed_s=_elapsed(start), detail=f"done clips={len(timing)}")

    emit(log, session, "finish", speaker=speaker, elapsed_s=_elapsed(start),
         detail=f"batches={total_batches} failed_lines={failures} skipped_done={skipped}",
         level="INFO" if not failures else "ERROR")
    return 0 if not failures else 1


def _monotonic() -> float:
    return time.monotonic()


def _elapsed(start: float) -> int:
    return int(_monotonic() - start)


def _seconds(value) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return 0.0


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--speaker", required=True, help="speaker slug")
    parser.add_argument("--lines", type=Path, default=None,
                        help="row source (default: paths.STATE/lines.tsv)")
    parser.add_argument("--limit", type=int, default=None,
                        help="process at most N selected rows")
    parser.add_argument("--batch-size", type=int, default=48,
                        help="requests per engine invocation (default 48)")
    parser.add_argument("--attempt", type=int, default=0,
                        help="take number; K > 0 re-synthesises with a new seed")
    parser.add_argument("--only-ids", type=Path, default=None,
                        help="file with one line id per line")
    parser.add_argument("--cpu-expert-layers", type=int, default=None,
                        help="CPU expert banks (default: adapter default)")
    parser.add_argument("--threads", type=int, default=4)
    parser.add_argument("--session", default=os.environ.get("TF2HU_SESSION"))
    parser.add_argument("--dry-run", action="store_true",
                        help="print counts without touching the GPU")
    args = parser.parse_args(argv)
    if not SLUG.match(args.speaker):
        parser.error("speaker must be a lowercase slug")
    if args.batch_size < 1:
        parser.error("--batch-size must be positive")
    if args.attempt < 0:
        parser.error("--attempt must not be negative")
    if args.limit is not None and args.limit < 0:
        parser.error("--limit must not be negative")
    if args.lines is not None and not args.lines.is_file():
        parser.error(f"lines table not found: {args.lines}")
    if args.only_ids is not None and not args.only_ids.is_file():
        parser.error(f"only-ids file not found: {args.only_ids}")
    return run(speaker=args.speaker, lines=args.lines, limit=args.limit,
               batch_size=args.batch_size, attempt=args.attempt,
               only_ids=args.only_ids,
               cpu_expert_layers=args.cpu_expert_layers, threads=args.threads,
               dry_run=args.dry_run, session=args.session)


if __name__ == "__main__":
    raise SystemExit(main())
