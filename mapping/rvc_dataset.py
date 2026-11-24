"""Per-speaker RVC training data (README II.1).

Builds, for every speaker that has at least one ``speech`` row in
``state/lines.tsv``, the layout ``run/rvc_step.py`` reads::

    rvc/dataset/<speaker>/train/<speaker>__<hash>.wav
    rvc/dataset/<speaker>/val/<speaker>__<hash>.wav
    rvc/dataset/<speaker>/index.tsv

Design decisions, in the order they apply:

- Only ``category == speech`` rows are used: words, no laughs or grunts
  (README I.5 sends those to ``rvc_only``).  Pyro is built like any other
  speaker; his muffled voice is II.5's problem, not this stage's.
- Every source clip becomes one 48 kHz mono s16 WAV, converted with ffmpeg
  without normalisation, loudness change or trimming (``-ar 48000 -ac 1
  -sample_fmt s16``).  Conversions run in parallel, are idempotent and land
  atomically (partial file plus rename).
- A converted clip shorter than ``MIN_DURATION`` (0.6 s) is dropped, never
  padded; it is listed in the report with reason ``short``.
- Byte-identical sources (same sha256) are one clip: the first by sorted path
  wins, the others are listed with ``duplicate_of``.  Deduplication is per
  speaker, because the dataset is per speaker.
- The split is leak-free by SOURCE clip, never by slice.  A clip is in ``val``
  iff ``int(sha256(speaker + "\\0" + path)[:8], 16) % 100 < 3``.  Speakers with
  at least 100 clips get at least 5 val clips (top up by hash order) and at
  most 5 % of their clips; speakers below 100 clips get 3 val clips (lowest
  hash order, and never fewer than one training clip).  Each source clip is in
  exactly one of train/val.
- File names are ``<speaker>__<sha256(path)[:12]>.wav``: stable across runs,
  and a collision is an explicit error instead of a silent overwrite.
- ``index.tsv`` has one row per kept clip, sorted by file: ``split file
  source_path source_sha256 duration_sec lines_id``.  Durations come from the
  produced WAV header, so the index describes what RVC will actually read.
- A rerun converts nothing that is already in place: an index row with the
  same source sha256 whose WAV exists at its split is reused, and a clip that
  the previous report recorded as short (same sha256) is skipped again without
  another conversion.  Files that the new index no longer lists are removed and
  reported (the whole dataset tree belongs to this tool).
- ``--check`` verifies the index against the filesystem: every row has its WAV
  with 48 kHz/mono (ffprobe, parallel), every WAV has its row, no source path
  is in both splits, and the train/val split is the deterministic assignment
  above.  Exit code 0 only when everything passes.

Usage::

    python3 -m mapping.rvc_dataset                  # build all speakers
    python3 -m mapping.rvc_dataset --speaker heavy  # one speaker
    python3 -m mapping.rvc_dataset --check          # verify the dataset
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import subprocess
import sys
import time
import wave
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path

import paths


LINES = paths.STATE / "lines.tsv"
INPUT_ROOT = paths.INPUT
DATASET_ROOT = paths.RVC_DATASET
REPORT = paths.STATE / "rvc_dataset.json"

LINES_HEADER = ("speaker", "path", "id", "hungarian", "tags",
                "original_duration_sec", "timing_risk", "tts_text",
                "category", "rule")
HEADER = ("split", "file", "source_path", "source_sha256", "duration_sec",
          "lines_id")
INDEX_NAME = "index.tsv"
SPLITS = ("train", "val")
STAGING = ".staging"
SPEECH = "speech"

MIN_DURATION = 0.6
SAMPLE_RATE = 48000
CHANNELS = 1

VAL_MODULUS = 100
VAL_LIMIT = 3            # val clips for a speaker below LARGE_SPEAKER
LARGE_SPEAKER = 100      # clips from which the 5 % rules apply
LARGE_MIN_VAL = 5
VAL_MAX_FRACTION = 0.05

CHUNK = 1 << 20


# ---------------------------------------------------------------------------
# Records
# ---------------------------------------------------------------------------

@dataclass
class Row:
    """One speech row of ``state/lines.tsv``."""
    speaker: str
    source_path: str
    lines_id: str


@dataclass
class Clip:
    """One kept clip: source row plus its converted WAV."""
    speaker: str
    source_path: str
    lines_id: str
    source_sha256: str
    name: str
    duration: float | None = None
    split: str = ""
    staged: bool = False
    known_short: bool = False


@dataclass
class SpeakerReport:
    train_clips: int = 0
    val_clips: int = 0
    train_minutes: float = 0.0
    val_minutes: float = 0.0
    converted: int = 0
    moved: int = 0
    short: list[dict] = field(default_factory=list)
    duplicates: list[dict] = field(default_factory=list)
    removed_stale: list[str] = field(default_factory=list)

    def as_json(self) -> dict:
        return {
            "train_clips": self.train_clips,
            "val_clips": self.val_clips,
            "train_minutes": round(self.train_minutes, 3),
            "val_minutes": round(self.val_minutes, 3),
            "total_minutes": round(self.train_minutes + self.val_minutes, 3),
            "converted": self.converted,
            "moved": self.moved,
            "skipped_short": list(self.short),
            "duplicates": list(self.duplicates),
            "removed_stale": list(self.removed_stale),
        }


# ---------------------------------------------------------------------------
# Inputs
# ---------------------------------------------------------------------------

def load_lines(path: Path, speakers: list[str] | None = None):
    """Return (speech rows, all speaker names seen in the table)."""
    rows: list[Row] = []
    seen_speakers: set[str] = set()
    with open(path, encoding="utf-8") as fh:
        header = fh.readline().rstrip("\n").split("\t")
        if tuple(header) != LINES_HEADER:
            raise ValueError(f"{path}: expected header {LINES_HEADER}")
        col = {name: i for i, name in enumerate(header)}
        for lineno, line in enumerate(fh, start=2):
            if not line.strip():
                continue
            cells = line.rstrip("\n").split("\t")
            if len(cells) != len(header):
                raise ValueError(f"{path}:{lineno}: expected {len(header)} "
                                 f"columns, got {len(cells)}")
            speaker = cells[col["speaker"]]
            seen_speakers.add(speaker)
            if cells[col["category"]] != SPEECH:
                continue
            if speakers is not None and speaker not in speakers:
                continue
            source_path = cells[col["path"]]
            if not source_path:
                raise ValueError(f"{path}:{lineno}: empty path")
            rows.append(Row(speaker=speaker, source_path=source_path,
                            lines_id=cells[col["id"]]))
    return rows, seen_speakers


def load_index(path: Path) -> list[dict]:
    """Read an index.tsv, validating its header and widening nothing."""
    rows: list[dict] = []
    with open(path, encoding="utf-8") as fh:
        header = fh.readline().rstrip("\n").split("\t")
        if tuple(header) != HEADER:
            raise ValueError(f"{path}: expected header {HEADER}")
        for lineno, line in enumerate(fh, start=2):
            if not line.strip():
                continue
            cells = line.rstrip("\n").split("\t")
            if len(cells) != len(HEADER):
                raise ValueError(f"{path}:{lineno}: expected {len(HEADER)} "
                                 f"columns, got {len(cells)}")
            row = dict(zip(HEADER, cells))
            if row["split"] not in SPLITS:
                raise ValueError(f"{path}:{lineno}: split {row['split']!r} "
                                 f"not in {SPLITS}")
            rows.append(row)
    return rows


# ---------------------------------------------------------------------------
# Hashing, naming, split rule
# ---------------------------------------------------------------------------

def file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as stream:
        for block in iter(lambda: stream.read(CHUNK), b""):
            digest.update(block)
    return digest.hexdigest()


def path_sha256(source_path: str) -> str:
    return hashlib.sha256(source_path.encode("utf-8")).hexdigest()


def split_key(speaker: str, source_path: str) -> int:
    """The deterministic val hash: sha256(speaker NUL path), first 32 bits."""
    digest = hashlib.sha256(speaker.encode("utf-8") + b"\0"
                            + source_path.encode("utf-8")).hexdigest()
    return int(digest[:8], 16)


def clip_name(speaker: str, source_path: str) -> str:
    return f"{speaker}__{path_sha256(source_path)[:12]}.wav"


def assign_splits(speaker: str, source_paths) -> dict[str, str]:
    """Map every kept source path to one split (pure, deterministic)."""
    ordered = sorted(source_paths)
    if len(set(ordered)) != len(ordered):
        raise ValueError(f"{speaker}: duplicate source paths in the clip set")
    keys = {p: split_key(speaker, p) for p in ordered}

    def by_hash(paths):
        return sorted(paths, key=lambda p: (keys[p], p))

    total = len(ordered)
    chosen: set[str] = set()
    if total and total < LARGE_SPEAKER:
        count = min(VAL_LIMIT, total - 1)
        chosen = set(by_hash(ordered)[:count])
    elif total:
        chosen = {p for p in ordered if keys[p] % VAL_MODULUS < VAL_LIMIT}
        cap = int(total * VAL_MAX_FRACTION)
        if len(chosen) < LARGE_MIN_VAL:
            rest = by_hash(p for p in ordered if p not in chosen)
            chosen |= set(rest[:LARGE_MIN_VAL - len(chosen)])
        elif len(chosen) > cap:
            chosen = set(by_hash(chosen)[:cap])
    return {p: ("val" if p in chosen else "train") for p in ordered}


# ---------------------------------------------------------------------------
# Audio
# ---------------------------------------------------------------------------

def ffmpeg_command(source: Path, target: Path) -> list[str]:
    """48 kHz mono s16 WAV: same samples, no normalisation, no trimming."""
    return ["ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "error", "-y",
            "-i", str(source), "-vn", "-map_metadata", "-1",
            "-ar", str(SAMPLE_RATE), "-ac", str(CHANNELS),
            "-c:a", "pcm_s16le", "-sample_fmt", "s16",
            "-f", "wav", str(target)]


def wav_duration(path: Path) -> float:
    with wave.open(str(path), "rb") as handle:
        frames, rate = handle.getnframes(), handle.getframerate()
    if rate <= 0:
        raise ValueError(f"{path}: invalid sample rate {rate}")
    return round(frames / rate, 3)


def convert_clip(source: Path, target: Path) -> float:
    """Convert one source clip to target atomically; return its duration."""
    target.parent.mkdir(parents=True, exist_ok=True)
    partial = target.with_name(target.name + ".partial")
    result = subprocess.run(ffmpeg_command(source, partial),
                            capture_output=True, text=True)
    if result.returncode != 0:
        partial.unlink(missing_ok=True)
        raise RuntimeError(f"ffmpeg failed for {source}: "
                           f"{result.stderr.strip()[-400:]}")
    duration = wav_duration(partial)
    os.replace(partial, target)
    return duration


def probe_stream(path: Path) -> tuple[int, int]:
    result = subprocess.run(
        ["ffprobe", "-v", "error", "-select_streams", "a:0",
         "-show_entries", "stream=sample_rate,channels", "-of", "csv=p=0",
         str(path)], capture_output=True, text=True)
    if result.returncode != 0:
        raise RuntimeError(f"ffprobe failed for {path}: "
                           f"{result.stderr.strip()[-400:]}")
    cells = result.stdout.strip().splitlines()
    if not cells:
        raise RuntimeError(f"ffprobe reported no audio stream for {path}")
    rate, channels = cells[0].split(",")[:2]
    return int(rate), int(channels)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def parallel(jobs: int, function, items):
    """Run function over items in a thread pool, keeping the input order."""
    items = list(items)
    if not items:
        return []
    with ThreadPoolExecutor(max_workers=max(1, int(jobs))) as pool:
        return list(pool.map(function, items))


def atomic_write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)


def load_previous_report(report_path: Path) -> dict:
    """The last report, or an empty mapping when it is missing or corrupt."""
    try:
        data = json.loads(Path(report_path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def load_previous_short(
        report_path: Path) -> dict[str, dict[str, tuple[str, float]]]:
    """Reuse last run's short verdicts so a rerun converts nothing.

    Returns ``{speaker: {source_path: (source_sha256, duration_sec)}}``.  A
    missing or unreadable report simply means nothing is reused.
    """
    try:
        data = json.loads(Path(report_path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    reused: dict[str, dict[str, tuple[str, float]]] = {}
    for speaker, entry in (data.get("speakers") or {}).items():
        for short in entry.get("skipped_short") or []:
            if not isinstance(short, dict) or "source_sha256" not in short:
                continue
            reused.setdefault(speaker, {})[short["source_path"]] = (
                short["source_sha256"], float(short["duration_sec"]))
    return reused


def source_file(input_root: Path, source_path: str) -> Path:
    path = Path(input_root) / source_path
    if not path.is_file():
        raise RuntimeError(f"missing source clip: {path}")
    return path


# ---------------------------------------------------------------------------
# Build
# ---------------------------------------------------------------------------

def build_speaker(speaker: str, rows: list[Row], *, input_root: Path,
                  dataset_root: Path, jobs: int,
                  previous_short: dict[str, tuple[str, float]] | None = None
                  ) -> SpeakerReport:
    """Rebuild one speaker's dataset directory and return its report."""
    report = SpeakerReport()
    previous_short = previous_short or {}
    directory = Path(dataset_root) / speaker
    index_path = directory / INDEX_NAME
    staging = Path(dataset_root) / STAGING / speaker
    previous = {}
    if index_path.is_file():
        for row in load_index(index_path):
            previous[row["file"]] = row

    # Hash the sources first: dedupe and the index need the digest anyway.
    ordered = sorted(rows, key=lambda row: row.source_path)
    digests = parallel(jobs, lambda row: file_sha256(
        source_file(input_root, row.source_path)), ordered)

    first_by_sha: dict[str, str] = {}
    clips: list[Clip] = []
    names: dict[str, str] = {}
    for row, digest in zip(ordered, digests):
        if digest in first_by_sha:
            report.duplicates.append({"source_path": row.source_path,
                                      "duplicate_of": first_by_sha[digest]})
            continue
        first_by_sha[digest] = row.source_path
        name = clip_name(speaker, row.source_path)
        if name in names:
            raise SystemExit(f"{speaker}: clip name collision {name}: "
                             f"{names[name]} and {row.source_path}")
        names[name] = row.source_path
        clips.append(Clip(speaker=speaker, source_path=row.source_path,
                          lines_id=row.lines_id, source_sha256=digest,
                          name=name))

    # Reuse what is already in place; convert the rest into the staging area.
    reused_short = 0
    for clip in clips:
        prior = previous.get(clip.name)
        if (prior is not None
                and prior["source_sha256"] == clip.source_sha256
                and (directory / prior["split"] / clip.name).is_file()):
            clip.duration = float(prior["duration_sec"])
            clip.split = prior["split"]
            continue
        short = previous_short.get(clip.source_path)
        if short is not None and short[0] == clip.source_sha256:
            clip.duration = short[1]
            clip.known_short = True
            reused_short += 1
    pending = [clip for clip in clips
               if clip.duration is None and not clip.known_short]

    def convert(clip: Clip) -> float:
        return convert_clip(source_file(input_root, clip.source_path),
                            staging / clip.name)

    durations = parallel(jobs, convert, pending)
    report.converted = len(pending)
    for clip, duration in zip(pending, durations):
        clip.duration = duration
        clip.staged = True

    kept: list[Clip] = []
    for clip in clips:
        if clip.known_short or (clip.duration is not None
                                and clip.duration < MIN_DURATION):
            if clip.staged:
                (staging / clip.name).unlink(missing_ok=True)
            report.short.append({"source_path": clip.source_path,
                                 "source_sha256": clip.source_sha256,
                                 "duration_sec": clip.duration})
            continue
        kept.append(clip)

    # Place every kept clip in its deterministic split.
    assignment = assign_splits(speaker, [clip.source_path for clip in kept])
    for clip in kept:
        clip.split = assignment[clip.source_path]
        target = directory / clip.split / clip.name
        target.parent.mkdir(parents=True, exist_ok=True)
        if clip.staged:
            os.replace(staging / clip.name, target)
            continue
        if target.is_file():
            continue
        other = directory / ("val" if clip.split == "train" else "train")
        if not (other / clip.name).is_file():
            raise RuntimeError(
                f"{speaker}: indexed clip vanished: {clip.name}")
        os.replace(other / clip.name, target)
        report.moved += 1

    # Index, then drop what the new index no longer lists.
    lines = ["\t".join(HEADER)]
    for clip in sorted(kept, key=lambda clip: clip.name):
        assert clip.duration is not None and clip.split
        lines.append("\t".join((clip.split, clip.name, clip.source_path,
                                clip.source_sha256, f"{clip.duration:.3f}",
                                clip.lines_id)))
    atomic_write_text(index_path, "\n".join(lines) + "\n")

    expected = {(clip.split, clip.name) for clip in kept}
    for split in SPLITS:
        folder = directory / split
        if not folder.is_dir():
            continue
        for path in sorted(folder.glob("*.wav")):
            if (split, path.name) not in expected:
                report.removed_stale.append(f"{split}/{path.name}")
                path.unlink()
    for path in sorted(directory.rglob("*.partial")):
        path.unlink()
    if staging.is_dir() and not any(staging.iterdir()):
        staging.rmdir()
        try:
            staging.parent.rmdir()  # only succeeds when every speaker is done
        except OSError:
            pass

    for clip in kept:
        if clip.split == "val":
            report.val_clips += 1
            report.val_minutes += clip.duration / 60.0
        else:
            report.train_clips += 1
            report.train_minutes += clip.duration / 60.0
    return report


def build(lines: Path = LINES, input_root: Path = INPUT_ROOT,
          dataset_root: Path = DATASET_ROOT, report_path: Path = REPORT,
          speakers: list[str] | None = None, jobs: int = 8,
          log=print) -> dict:
    """Build the dataset for the requested speakers and write the report."""
    rows, known = load_lines(lines, speakers)
    if speakers is not None:
        unknown = sorted(set(speakers) - known)
        if unknown:
            raise SystemExit(f"unknown speaker(s) in {lines}: "
                             + ", ".join(unknown))
    by_speaker: dict[str, list[Row]] = {}
    for row in rows:
        by_speaker.setdefault(row.speaker, []).append(row)
    Path(dataset_root).mkdir(parents=True, exist_ok=True)
    previous_short = load_previous_short(report_path)
    # A subset build must not drop the other speakers' entries (and with them
    # their remembered short verdicts); a full build is authoritative.
    kept_entries = {}
    if speakers is not None:
        for speaker, entry in (load_previous_report(report_path)
                               .get("speakers") or {}).items():
            if speaker not in by_speaker and isinstance(entry, dict):
                kept_entries[speaker] = entry

    report = {
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "dataset_root": str(dataset_root),
        "speakers": kept_entries,
        "skipped_speakers": sorted(
            name for name in known
            if name not in by_speaker
            and (speakers is None or name in speakers)),
    }
    for speaker in sorted(by_speaker):
        report["speakers"][speaker] = build_speaker(
            speaker, by_speaker[speaker], input_root=input_root,
            dataset_root=dataset_root, jobs=jobs,
            previous_short=previous_short.get(speaker)).as_json()

    report["built_speakers"] = sorted(by_speaker)
    report["run_totals"] = sum_entries(
        report["speakers"][speaker] for speaker in by_speaker)
    # Totals cover every speaker in the report, including merged entries.
    report["totals"] = sum_entries(report["speakers"].values())
    atomic_write_text(report_path,
                      json.dumps(report, indent=2, sort_keys=True) + "\n")
    print_report(report, dataset_root, report_path, log=log)
    return report


def sum_entries(entries) -> dict:
    """Clip/minute/conversion totals over report entries."""
    totals = {"train_clips": 0, "val_clips": 0, "total_minutes": 0.0,
              "converted": 0, "short": 0, "duplicates": 0,
              "removed_stale": 0}
    for data in entries:
        totals["train_clips"] += data["train_clips"]
        totals["val_clips"] += data["val_clips"]
        totals["total_minutes"] += data["total_minutes"]
        totals["converted"] += data["converted"]
        totals["short"] += len(data["skipped_short"])
        totals["duplicates"] += len(data["duplicates"])
        totals["removed_stale"] += len(data["removed_stale"])
    totals["total_minutes"] = round(totals["total_minutes"], 3)
    return totals


def print_report(report: dict, dataset_root: Path, report_path: Path,
                 log=print) -> None:
    log(f"rvc dataset: {dataset_root}")
    log(f"  {'speaker':<16}{'train':>7}{'val':>6}{'minutes':>10}"
        f"{'short':>7}{'dup':>5}")
    for speaker in report["built_speakers"]:
        data = report["speakers"][speaker]
        log(f"  {speaker:<16}{data['train_clips']:>7}{data['val_clips']:>6}"
            f"{data['total_minutes']:>10.1f}{len(data['skipped_short']):>7}"
            f"{len(data['duplicates']):>5}")
    totals = report["run_totals"]
    log(f"  this run: {totals['train_clips'] + totals['val_clips']} clips, "
        f"{totals['total_minutes']:.1f} min, {totals['converted']} converted, "
        f"{totals['short']} short, {totals['duplicates']} duplicates")
    if len(report["speakers"]) != len(report["built_speakers"]):
        whole = report["totals"]
        log(f"  report covers {len(report['speakers'])} speakers, "
            f"{whole['train_clips'] + whole['val_clips']} clips, "
            f"{whole['total_minutes']:.1f} min")
    if report["skipped_speakers"]:
        log("  skipped speakers (no speech rows): "
            + ", ".join(report["skipped_speakers"]))
    log(f"  report: {report_path}")


# ---------------------------------------------------------------------------
# Check
# ---------------------------------------------------------------------------

def check(dataset_root: Path = DATASET_ROOT, speakers: list[str] | None = None,
          jobs: int = 8) -> tuple[bool, list[str], list[str]]:
    """Verify the dataset against its index; (ok, report lines, problems)."""
    problems: list[str] = []
    out: list[str] = []
    root = Path(dataset_root)
    if speakers is None:
        directories = sorted(
            path for path in root.iterdir()
            if path.is_dir() and not path.name.startswith(".")) \
            if root.is_dir() else []
        if not directories:
            problems.append(f"no speaker datasets under {root}")
    else:
        directories = [root / speaker for speaker in speakers]

    for directory in directories:
        speaker = directory.name
        index_path = directory / INDEX_NAME
        if not index_path.is_file():
            problems.append(f"{speaker}: missing {INDEX_NAME}")
            continue
        try:
            rows = load_index(index_path)
        except ValueError as exc:
            problems.append(f"{speaker}: {exc}")
            continue

        sources: dict[str, str] = {}
        for row in rows:
            seen = sources.setdefault(row["source_path"], row["split"])
            if seen != row["split"]:
                problems.append(f"{speaker}: source in both splits: "
                                f"{row['source_path']}")
        accounted: dict[str, set[str]] = {split: set() for split in SPLITS}
        present: list[tuple[dict, Path]] = []
        for row in rows:
            target = directory / row["split"] / row["file"]
            accounted[row["split"]].add(row["file"])
            if not target.is_file():
                problems.append(f"{speaker}: missing wav {row['split']}/"
                                f"{row['file']}")
                continue
            present.append((row, target))

        def probe(item):
            row, target = item
            try:
                return row, target, probe_stream(target), None
            except (RuntimeError, ValueError, OSError) as exc:
                return row, target, None, str(exc)

        for row, target, stream, error in parallel(jobs, probe, present):
            if error is not None:
                problems.append(f"{speaker}: {error}")
            elif stream != (SAMPLE_RATE, CHANNELS):
                problems.append(f"{speaker}: {row['split']}/{row['file']} is "
                                f"{stream[0]} Hz/{stream[1]} ch, expected "
                                f"{SAMPLE_RATE} Hz/{CHANNELS} ch")

        for split in SPLITS:
            folder = directory / split
            if not folder.is_dir():
                continue
            for path in sorted(folder.glob("*.wav")):
                if path.name not in accounted[split]:
                    problems.append(f"{speaker}: wav without index row: "
                                    f"{split}/{path.name}")

        expected = assign_splits(speaker, [row["source_path"] for row in rows])
        wrong = [row["file"] for row in rows
                 if expected[row["source_path"]] != row["split"]]
        for name in wrong[:5]:
            problems.append(f"{speaker}: split is not the deterministic "
                            f"assignment for {name}")
        if len(wrong) > 5:
            problems.append(f"{speaker}: {len(wrong) - 5} more split "
                            f"mismatches")
        train = sum(1 for row in rows if row["split"] == "train")
        out.append(f"{speaker}: {train} train, {len(rows) - train} val clips")

    return (not problems), out, problems


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="mapping.rvc_dataset",
                                     description=__doc__.splitlines()[0])
    parser.add_argument("--speaker", action="append", metavar="S",
                        help="speaker slug to build/check (repeatable; "
                             "default: every speaker with speech rows)")
    parser.add_argument("--jobs", type=int, default=8,
                        help="parallel ffmpeg/ffprobe/hash workers "
                             "(default 8)")
    parser.add_argument("--check", action="store_true",
                        help="verify the dataset instead of building it; "
                             "exit 1 on any problem")
    args = parser.parse_args(argv)
    if args.jobs < 1:
        parser.error("--jobs must be at least 1")

    if args.check:
        ok, out, problems = check(DATASET_ROOT, args.speaker, args.jobs)
        for line in out:
            print(f"check: {line}")
        if problems:
            for problem in problems:
                print(f"PROBLEM: {problem}")
            return 1
        print("check: OK")
        return 0

    build(speakers=args.speaker, jobs=args.jobs)
    return 0


if __name__ == "__main__":
    sys.exit(main())
