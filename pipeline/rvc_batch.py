"""Resumable batch RVC conversion per speaker (README IV.1/IV.2).

One model load per speaker per run: the sources of a chunk are staged as symlinks
in a temporary directory and the RVC CLI is called once for that directory, so
``model.pth`` and ``index.faiss`` are loaded once per chunk instead of once per
clip.  Outputs are 48 kHz mono 16-bit WAV files, written atomically, and every
converted clip gets a row in ``state/rvc_batch/<speaker>.tsv`` with the columns
``id source_path source_sha256 out_path params_hash seconds``.

Inputs come from the lines table (``state/lines.tsv``): speech rows with the
``tts`` rule convert the Hungarian TTS take (``tts/<speaker>/<rel>.wav``),
nonspeech rows with the ``rvc_only`` rule convert the original English clip
(``input/<path>``, owner decision: a laugh or grunt of the same character is
converted too).  Rows with the ``copy`` rule are not touched here, and rows whose
source file is missing are counted and skipped.

Resume is content-bound: a clip is skipped only when its output exists *and* the
sidecar row names the same source sha256 and the same effective parameters hash.

Determinism: the RVC CLI is seeded once per chunk with
``rvc_seed.derive_line_seed(<first id of the chunk>, params.seed)`` and chunks are
formed from the pending clips sorted by id, so the same chunk composition
reproduces the same output.  A clip's audio therefore depends on which other clips
share its chunk (chunk boundaries move once earlier clips are converted); a
per-clip seed is impossible with a single directory call.
"""

from __future__ import annotations

import argparse
import csv
import dataclasses
import hashlib
import json
import os
import re
import shutil
import subprocess
import threading
import time
import wave
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from common import paths
from pipeline import rvc_convert, rvc_seed
from run.tts_batch import output_path as tts_output_path
from run.tts_batch import relative_clip, row_key

SLUG = re.compile(r"^[a-z0-9][a-z0-9_-]*$")
CHUNK_SIZE = 200
OUTPUT_RATE = 48000
SIDECAR_HEADER = ("id", "source_path", "source_sha256", "out_path",
                  "params_hash", "seconds")
PARAM_FIELDS = tuple(field.name for field in dataclasses.fields(rvc_convert.RvcParams))
# RVC's documented defaults, except rms_mix_rate 0.25 (the batch default) and a
# base seed of 0 (the chunk seed is derived from it and the chunk's first id).
DEFAULT_PARAMS = rvc_convert.RvcParams(rms_mix_rate=0.25, seed=0)
FIXED_FILTER_RADIUS = 3


# ---------------------------------------------------------------------------
# Parameters
# ---------------------------------------------------------------------------

def params_hash(params: rvc_convert.RvcParams) -> str:
    """Short stable hash of the effective parameters (part of the resume key)."""
    body = json.dumps(dataclasses.asdict(params), sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(body.encode("utf-8")).hexdigest()[:16]


def load_params(speaker: str, params_file: str | Path | None = None,
                params_root: str | Path | None = None) -> rvc_convert.RvcParams:
    """Official defaults merged with an optional per-speaker JSON file.

    The file may set any field of ``RvcParams``; ``filter_radius`` is accepted
    only at RVC's fixed value 3 because the pinned CLI does not expose it.
    """
    root = Path(params_root) if params_root is not None else Path(paths.STATE) / "rvc_params"
    path = Path(params_file) if params_file is not None else root / f"{speaker}.json"
    values = dataclasses.asdict(DEFAULT_PARAMS)
    if path.is_file():
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (UnicodeError, json.JSONDecodeError) as exc:
            raise ValueError(f"invalid RVC parameter JSON: {path}") from exc
        if not isinstance(data, dict):
            raise ValueError(f"RVC parameter file must hold an object: {path}")
        unknown = sorted(set(data) - set(PARAM_FIELDS) - {"filter_radius"})
        if unknown:
            raise ValueError(f"unknown RVC parameter(s) {unknown} in {path}; "
                             f"allowed: {sorted(PARAM_FIELDS)}")
        radius = data.get("filter_radius", FIXED_FILTER_RADIUS)
        if radius != FIXED_FILTER_RADIUS:
            raise ValueError(f"filter_radius is fixed at {FIXED_FILTER_RADIUS} by the "
                             f"pinned RVC CLI, got {radius!r}")
        values.update({key: value for key, value in data.items() if key in PARAM_FIELDS})
    params = rvc_convert.RvcParams(**values)
    problems = params.problems()
    if problems:
        raise ValueError(f"invalid RVC parameters in {path}: " + "; ".join(problems))
    return params


# ---------------------------------------------------------------------------
# Row selection and paths
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class Clip:
    row_id: str
    source: Path
    target: Path


def select_clips(table, speaker: str, *, tts_root=None, input_root=None,
                 converted_root=None) -> tuple[list[Clip], list[tuple[str, Path]]]:
    """``(clips sorted by id, missing sources)`` for one speaker.

    Speech/tts rows convert the TTS take, nonspeech/rvc_only rows the original
    clip; every other row (for example rule=copy) is not ours.
    """
    tts = Path(tts_root) if tts_root is not None else Path(paths.TTS)
    source_root = Path(input_root) if input_root is not None else Path(paths.INPUT)
    converted = Path(converted_root) if converted_root is not None else Path(paths.CONVERTED)
    clips, missing, seen = [], [], set()
    for row in table:
        row_speaker = (row.get("speaker") or "").strip()
        if row_speaker and row_speaker != speaker:
            continue
        row_id = row_key(row)
        row_path = (row.get("path") or "").strip()
        if not row_id or not row_path or row_id in seen:
            continue
        # An override table (for example the pilot lines) has no category/rule
        # columns; there the row is speech/tts by construction.
        category = (row.get("category") or ("speech" if "category" not in row else "")).strip()
        rule = (row.get("rule") or ("tts" if "rule" not in row else "")).strip()
        if category == "speech" and rule == "tts":
            source = tts_output_path(speaker, row_path, tts)
        elif category == "nonspeech" and rule == "rvc_only":
            source = source_root / row_path
        else:
            continue
        seen.add(row_id)
        if not source.is_file():
            missing.append((row_id, source))
            continue
        target = converted / speaker / (relative_clip(row_path) + ".wav")
        clips.append(Clip(row_id=row_id, source=source, target=target))
    clips.sort(key=lambda clip: clip.row_id)
    missing.sort(key=lambda item: item[0])
    return clips, missing


# ---------------------------------------------------------------------------
# Sidecar (resume record)
# ---------------------------------------------------------------------------

def sidecar_path(speaker: str, state_root=None) -> Path:
    root = Path(state_root) if state_root is not None else Path(paths.STATE)
    return root / "rvc_batch" / f"{speaker}.tsv"


def read_sidecar(path: Path) -> dict[str, dict]:
    """Sidecar rows by clip id; a missing or unreadable table is simply empty."""
    path = Path(path)
    if not path.is_file():
        return {}
    with path.open(encoding="utf-8", newline="") as stream:
        return {row["id"]: row for row in csv.DictReader(stream, delimiter="\t")
                if row.get("id")}


def write_sidecar(path: Path, records: dict[str, dict]) -> None:
    """Rewrite the whole sidecar atomically, rows ordered by id."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    staging = path.with_suffix(path.suffix + ".tmp")
    with staging.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream, delimiter="\t", lineterminator="\n")
        writer.writerow(SIDECAR_HEADER)
        for row_id in sorted(records):
            writer.writerow([records[row_id].get(column, "") for column in SIDECAR_HEADER])
    os.replace(staging, path)


def _sha256(path: Path) -> str:
    with Path(path).open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def is_current(record: dict | None, clip: Clip, digest: str, params_key: str) -> bool:
    """True when the sidecar row still describes this source and these params."""
    if not record:
        return False
    return (record.get("source_sha256") == digest
            and record.get("params_hash") == params_key
            and Path(record.get("out_path", "")) == clip.target
            and clip.target.is_file())


# ---------------------------------------------------------------------------
# Audio output: 48 kHz mono 16-bit, atomic
# ---------------------------------------------------------------------------

def read_mono_16(path: str | Path) -> tuple[np.ndarray, int]:
    """Read a 16-bit PCM WAV as a mono ``int16`` array (channels averaged)."""
    with wave.open(str(path), "rb") as source:
        channels, width, rate = (source.getnchannels(), source.getsampwidth(),
                                 source.getframerate())
        raw = source.readframes(source.getnframes())
    if width != 2:
        raise ValueError(f"expected 16-bit PCM WAV: {path}")
    samples = np.frombuffer(raw, dtype="<i2")
    if channels > 1:
        samples = samples.reshape(-1, channels).mean(axis=1).astype(np.int16)
    return samples, rate


def resample(samples: np.ndarray, source_rate: int, target_rate: int) -> np.ndarray:
    """Linear-interpolation resampling (documented, dependency-free)."""
    if source_rate == target_rate or not len(samples):
        return samples
    count = int(round(len(samples) * target_rate / source_rate))
    positions = np.arange(count) * (source_rate / target_rate)
    values = np.interp(positions, np.arange(len(samples)), samples.astype(np.float64))
    return np.clip(np.round(values), -32768, 32767).astype(np.int16)


def write_final(source: str | Path, target: str | Path, *,
                rate: int = OUTPUT_RATE) -> None:
    """Write ``target`` as mono 16-bit WAV at ``rate``, never half-written."""
    samples, source_rate = read_mono_16(source)
    samples = resample(samples, source_rate, rate)
    target = Path(target)
    target.parent.mkdir(parents=True, exist_ok=True)
    staging = target.with_suffix(target.suffix + ".tmp")
    with wave.open(str(staging), "wb") as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(rate)
        out.writeframes(samples.astype("<i2").tobytes())
    os.replace(staging, target)


# ---------------------------------------------------------------------------
# Staging and the real converter
# ---------------------------------------------------------------------------

def _safe_stem(row_id: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "_", row_id).strip("._") or "clip"
    return f"{cleaned}_{hashlib.sha1(row_id.encode('utf-8')).hexdigest()[:6]}"


def stage_chunk(clips, directory: Path, keys=None) -> dict[str, Clip]:
    """Symlink ``clips`` into ``directory``; returns ``{staged stem: clip}``."""
    directory = Path(directory)
    if directory.exists():
        shutil.rmtree(directory)
    directory.mkdir(parents=True)
    staged = {}
    for index, clip in enumerate(clips):
        stem = _safe_stem(keys[index] if keys else clip.row_id)
        link = directory / (stem + clip.source.suffix.lower())
        try:
            os.symlink(clip.source.resolve(), link)
        except OSError:
            shutil.copy2(clip.source, link)
        staged[stem] = clip
    return staged


def rvc_cli_converter(stage: str | Path, out: str | Path, *,
                      params: rvc_convert.RvcParams, model_dir: str | Path,
                      seed: int | None = None, timeout: int = 7200) -> None:
    """One RVC CLI call for a staged directory (the model loads once)."""
    model = rvc_convert.verify_rvc_model(model_dir)
    Path(out).mkdir(parents=True, exist_ok=True)
    command = rvc_convert.build_rvc_command(
        model["model_path"], stage, out, index_path=model["index_path"],
        params=params, recursive=False, seed=seed)
    env = rvc_convert.build_rvc_env()
    result = subprocess.run(command, env=env, capture_output=True, text=True,
                            timeout=timeout)
    if result.returncode:
        raise RuntimeError(f"RVC conversion failed ({result.returncode}): "
                           f"{(result.stderr or '').strip()[-400:]}")


# ---------------------------------------------------------------------------
# Peak VRAM sampling
# ---------------------------------------------------------------------------

def nvidia_smi_used() -> int | None:
    """Used GPU memory in MiB, or ``None`` when nvidia-smi is unavailable."""
    try:
        result = subprocess.run(
            ["nvidia-smi", "--query-gpu=memory.used", "--format=csv,noheader,nounits"],
            capture_output=True, text=True, timeout=15)
    except (OSError, subprocess.SubprocessError):
        return None
    if result.returncode:
        return None
    values = [int(line) for line in result.stdout.split() if line.strip().isdigit()]
    return max(values) if values else None


class VramPeak:
    """Background sampler: ``peak`` is the highest used-MiB value seen."""

    def __init__(self, sample=nvidia_smi_used, interval: float = 1.0):
        self._sample, self._interval = sample, interval
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._loop, daemon=True)
        self.peak: int | None = None

    def _loop(self) -> None:
        while not self._stop.is_set():
            value = self._sample()
            if value is not None:
                self.peak = value if self.peak is None else max(self.peak, value)
            self._stop.wait(self._interval)

    def __enter__(self):
        self._thread.start()
        return self

    def __exit__(self, *exc_info):
        self._stop.set()
        self._thread.join(timeout=5)


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

ROBOT_DIRS = ("/mvm/norm/", "/mvm/mght/")


def is_robot_clip(clip) -> bool:
    """A line spoken by an MvM robot (``vo/mvm/norm`` / ``vo/mvm/mght``), not by the human mercenary."""
    text = str(clip.target).replace("\\", "/")
    return any(d in text for d in ROBOT_DIRS)


def split_models(models: Path, speaker: str):
    """``(human_dir, robot_dir)`` when ``<speaker>_human`` and ``<speaker>_robot`` models both exist, else None."""
    human, robot = Path(models) / f"{speaker}_human", Path(models) / f"{speaker}_robot"
    return (human, robot) if (human / "model.pth").is_file() and (robot / "model.pth").is_file() else None


def model_tag(model_dir: Path) -> str:
    """Short identity of a trained model (provenance model_hash), part of the conversion key."""
    try:
        return json.loads((Path(model_dir) / "provenance.txt").read_text(encoding="utf-8"))["model_hash"][:12]
    except (OSError, ValueError, KeyError):
        return Path(model_dir).name


def _has_params(name: str, params_root=None) -> bool:
    root = Path(params_root) if params_root is not None else Path(paths.STATE) / "rvc_params"
    return (root / f"{name}.json").is_file()


def run(*, speaker: str, lines: str | Path | None = None, limit: int | None = None,
        params_file: str | Path | None = None, out_root: str | Path | None = None,
        chunk_size: int = CHUNK_SIZE, dry_run: bool = False, state_root=None,
        tts_root=None, input_root=None, converted_root=None, model_root=None,
        tmp_root=None, params_root=None, converter=None, vram_sampler=None, jobs=None) -> int:
    """Convert one speaker's clips; returns 0 unless a conversion failed.

    ``jobs`` (pipeline v3: one entry per take label, ``{"name", "lines", "tts_root", "out_root"}``) replaces ``lines`` /
    ``tts_root`` / ``out_root``: the clips of all jobs are pooled, so the model loads once per chunk instead of once per job.
    The same row id occurs in every job, so the resume record of a job clip is keyed ``<row id>~<job name>``."""
    if not SLUG.match(speaker or ""):
        raise ValueError("speaker must be a lowercase slug")
    if chunk_size < 1:
        raise ValueError("chunk_size must be positive")
    if limit is not None and limit < 0:
        raise ValueError("limit must not be negative")
    state = Path(state_root) if state_root is not None else Path(paths.STATE)
    source_table = Path(lines) if lines is not None else state / "lines.tsv"
    sources = ([(str(job["name"]), Path(job["lines"]), job["tts_root"], Path(job["out_root"])) for job in jobs] if jobs
               else [("", source_table, tts_root, None)])
    for _name, table_path, _tts, _out in sources:
        if not table_path.is_file():
            raise FileNotFoundError(f"lines table not found: {table_path}")
    converted = Path(out_root) if out_root is not None else Path(paths.CONVERTED)
    models = Path(model_root) if model_root is not None else Path(paths.RVC_MODELS)
    tmp = Path(tmp_root) if tmp_root is not None else Path(paths.TMP)

    params = load_params(speaker, params_file, params_root)
    key = params_hash(params)
    split = split_models(models, speaker)        # (human_dir, robot_dir) when the speaker has separate models
    table, clips, missing, record_keys = [], [], [], []
    for name, table_path, tts_dir, out_dir in sources:
        rows = _read_table(table_path)
        found, lost = select_clips(rows, speaker, tts_root=tts_dir, input_root=input_root,
                                   converted_root=out_dir if out_dir is not None else converted)
        table += rows
        clips += found
        missing += lost
        record_keys += [f"{clip.row_id}~{name}" if name else clip.row_id for clip in found]
    skip_file = Path(paths.STATE) / "gpu_chain" / "skip_ids.txt"
    if not jobs and lines is None and out_root is None and tts_root is None and skip_file.is_file():
        # review-v2 GPU chain: clips about to be regenerated (bulk_regen) are not converted twice
        skip = set(skip_file.read_text(encoding="utf-8").split())
        clips = [clip for clip in clips if clip.row_id not in skip]
        record_keys = [clip.row_id for clip in clips]
    if limit is not None:
        clips, record_keys = clips[:limit], record_keys[:limit]

    sidecar = sidecar_path(speaker, state)
    records = read_sidecar(sidecar)
    # review v2: the robot lines of the MvM robots (vo/mvm/norm|mght) go through the robot model, every other line
    # through the human model; the model identity is part of the key, so a retrained model re-converts its clips
    variants = {}
    if split:
        robot_params = load_params(speaker + "_robot", None, params_root) if _has_params(speaker + "_robot", params_root) else params
        variants = {"human": (split[0], params, params_hash(params) + ":" + model_tag(split[0])),
                    "robot": (split[1], robot_params, params_hash(robot_params) + ":" + model_tag(split[1]))}
    pending = []
    for clip, record_key in zip(clips, record_keys):
        digest = _sha256(clip.source)
        variant = ("robot" if is_robot_clip(clip) else "human") if split else ""
        clip_key = variants[variant][2] if split else key
        if is_current(records.get(record_key), clip, digest, clip_key):
            continue
        pending.append((clip, digest, variant, record_key))

    chunks = []
    for variant in sorted({v for _c, _d, v, _k in pending}):
        group = [item for item in pending if item[2] == variant]
        chunks += [group[index:index + chunk_size] for index in range(0, len(group), chunk_size)]
    summary = (f"speaker={speaker} rows={len(table)} selected={len(clips)} "
               f"pending={len(pending)} skipped={len(clips) - len(pending)} "
               f"missing={len(missing)} chunks={len(chunks)} params_hash={key}")
    if dry_run:
        print(summary + " dry_run=1")
        return 0

    model_dir = models / speaker
    if pending and converter is None and not split and not model_dir.is_dir():
        raise FileNotFoundError(f"RVC model directory not found: {model_dir}")
    convert = converter or rvc_cli_converter
    sampler = VramPeak(vram_sampler or nvidia_smi_used)
    start = time.monotonic()
    done = failed = 0
    stage_root = tmp / "rvc_batch_staging" / speaker

    with sampler:
        for index, chunk in enumerate(chunks):
            stage = stage_root / f"chunk-{index:04d}"
            out = stage / "out"
            variant = chunk[0][2]
            c_model, c_params, c_key = variants[variant] if variant else (model_dir, params, key)
            seed = (rvc_seed.derive_line_seed(chunk[0][0].row_id, c_params.seed)
                    if c_params.seed is not None else None)
            digests = {record_key: digest for _clip, digest, _v, record_key in chunk}
            chunk_start = time.monotonic()
            try:
                staged = stage_chunk([item[0] for item in chunk], stage, keys=[item[3] for item in chunk])
                keys_by_stem = {_safe_stem(item[3]): item[3] for item in chunk}
                out.mkdir(parents=True, exist_ok=True)
                convert(stage, out, params=c_params, model_dir=c_model, seed=seed)
            except Exception as exc:  # a dead chunk must not stop the rest
                failed += len(chunk)
                print(f"chunk={index + 1}/{len(chunks)} failed: {exc}")
                shutil.rmtree(stage, ignore_errors=True)
                continue
            chunk_seconds = time.monotonic() - chunk_start
            share = chunk_seconds / len(chunk)
            for stem, clip in staged.items():
                record_key = keys_by_stem[stem]
                digest = digests[record_key]
                produced = out / (stem + ".wav")
                if not produced.is_file():
                    failed += 1
                    print(f"clip={clip.row_id} failed: no RVC output for {clip.source}")
                    continue
                finalise_start = time.monotonic()
                try:
                    write_final(produced, clip.target)
                except (OSError, ValueError, wave.Error) as exc:
                    failed += 1
                    print(f"clip={clip.row_id} failed: {exc}")
                    continue
                seconds = share + (time.monotonic() - finalise_start)
                records[record_key] = {
                    "id": record_key, "source_path": str(clip.source),
                    "source_sha256": digest, "out_path": str(clip.target),
                    "params_hash": c_key, "seconds": f"{seconds:.3f}"}
                done += 1
            write_sidecar(sidecar, records)
            shutil.rmtree(stage, ignore_errors=True)

    wall = time.monotonic() - start
    peak = f"{sampler.peak}" if sampler.peak is not None else "unknown"
    print(summary + f" converted={done} failed={failed} "
          f"wall_s={wall:.1f} peak_vram_mib={peak}")
    return 0 if not failed else 1


def _read_table(path: Path) -> list[dict]:
    with Path(path).open(encoding="utf-8", newline="") as stream:
        return list(csv.DictReader(stream, delimiter="\t"))


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--speaker", required=True, help="speaker slug")
    parser.add_argument("--limit", type=int, default=None,
                        help="convert at most N selected clips (after sorting by id)")
    parser.add_argument("--params", type=Path, default=None,
                        help="parameter JSON (default: state/rvc_params/<speaker>.json)")
    parser.add_argument("--out-root", type=Path, default=None,
                        help="converted root (default: paths.CONVERTED)")
    parser.add_argument("--lines", type=Path, default=None,
                        help="lines table (default: state/lines.tsv)")
    parser.add_argument("--tts-root", type=Path, default=None,
                        help="TTS take root (default: paths.TTS); review candidates use their own root")
    parser.add_argument("--state-root", type=Path, default=None,
                        help="state directory (sidecar); default the project state (trial conversions use a scratch one)")
    parser.add_argument("--chunk-size", type=int, default=CHUNK_SIZE,
                        help=f"clips per RVC CLI call (default {CHUNK_SIZE})")
    parser.add_argument("--jobs", type=Path, default=None,
                        help="JSON list of {name, lines, tts_root, out_root}: convert all of them with one model load per chunk")
    parser.add_argument("--dry-run", action="store_true",
                        help="print counts only, never touch the GPU")
    args = parser.parse_args(argv)
    if not SLUG.match(args.speaker):
        parser.error("speaker must be a lowercase slug")
    if args.chunk_size < 1:
        parser.error("--chunk-size must be positive")
    if args.limit is not None and args.limit < 0:
        parser.error("--limit must not be negative")
    if args.params is not None and not args.params.is_file():
        parser.error(f"parameter file not found: {args.params}")
    if args.lines is not None and not args.lines.is_file():
        parser.error(f"lines table not found: {args.lines}")
    jobs = None
    if args.jobs is not None:
        if not args.jobs.is_file():
            parser.error(f"jobs file not found: {args.jobs}")
        jobs = json.loads(args.jobs.read_text(encoding="utf-8"))
    return run(jobs=jobs, speaker=args.speaker, lines=args.lines, limit=args.limit,
               params_file=args.params, out_root=args.out_root, tts_root=args.tts_root,
               chunk_size=args.chunk_size, dry_run=args.dry_run, state_root=args.state_root)


if __name__ == "__main__":
    raise SystemExit(main())
