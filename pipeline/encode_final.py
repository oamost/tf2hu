"""Encode the mastered clips to the ORIGINAL file formats (README VI.2).

For every row of the lines table (``state/lines.tsv``) one file is produced at
``<pack>/<original path>`` (for example ``pack/sound/vo/heavy_no01.mp3``) so that
the tree can be dropped into a game overlay (``run.install_dub``) unchanged:

* ``speech/tts`` and ``nonspeech/rvc_only`` rows: the mastered wav
  ``<src-root>/<speaker>/<path without sound/vo/ and extension>.wav`` is encoded
  to the format of the original clip (``<input>/<path>``): mp3 originals become
  libmp3lame CBR 128 kbps (22.05 kHz originals: 32 kbps), wav originals become
  pcm_s16le at the original's rate and channel count.  A stereo original gets
  the mono clip duplicated to two channels.
* ``nonspeech/copy`` rows: the original clip is copied byte for byte.
* A row without a produced clip is NOT written; it is listed in
  ``state/pack_missing.tsv`` (``speaker id path reason``), never substituted.

``state/pack.tsv`` (``path codec rate channels bytes sha256 source``) describes
every produced file; ``--check`` verifies each of them with ffprobe against the
original and exits non-zero on any mismatch.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
import shutil
import subprocess
import sys
import threading
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from common import paths  # noqa: E402
from run.tts_batch import read_rows, relative_clip  # noqa: E402

PACK_HEADER = ("path", "codec", "rate", "channels", "bytes", "sha256", "source")
MISSING_HEADER = ("speaker", "id", "path", "reason")
MP3_BITRATE = {44100: "128k", 22050: "32k"}
DEFAULT_MP3_BITRATE = "128k"
DEFAULT_JOBS = 8
DEFAULT_NICE = 10
FFMPEG_TIMEOUT = 120


@dataclass(frozen=True)
class AudioFormat:
    """What ffprobe reports about the first audio stream."""

    codec: str
    rate: int
    channels: int


@dataclass(frozen=True)
class Target:
    """How to encode a clip so that it matches an original of ``fmt``."""

    codec: str       # ffmpeg encoder: libmp3lame | pcm_s16le
    container: str   # ffmpeg muxer: mp3 | wav
    rate: int
    channels: int
    bitrate: str | None
    expected_codec: str  # ffprobe codec_name of the produced file


# ---------------------------------------------------------------------------
# Format mapping
# ---------------------------------------------------------------------------

def target_for(original: AudioFormat, extension: str) -> Target:
    """The encoding target for an original of the given format and extension."""
    ext = extension.lower().lstrip(".")
    if ext == "mp3":
        bitrate = MP3_BITRATE.get(original.rate, DEFAULT_MP3_BITRATE)
        return Target("libmp3lame", "mp3", original.rate, original.channels,
                      bitrate, "mp3")
    if ext == "wav":
        return Target("pcm_s16le", "wav", original.rate, original.channels,
                      None, "pcm_s16le")
    raise ValueError(f"unsupported original extension: .{ext}")


def ffprobe(path: Path) -> AudioFormat:
    """Codec, sample rate and channel count of the first audio stream."""
    result = subprocess.run(
        ["ffprobe", "-v", "error", "-select_streams", "a:0", "-show_entries",
         "stream=codec_name,sample_rate,channels", "-of", "json", str(path)],
        capture_output=True, text=True, timeout=FFMPEG_TIMEOUT, check=False)
    if result.returncode != 0:
        raise RuntimeError(f"ffprobe failed for {path}: {result.stderr.strip()}")
    streams = json.loads(result.stdout).get("streams") or []
    if not streams:
        raise RuntimeError(f"no audio stream in {path}")
    stream = streams[0]
    return AudioFormat(str(stream["codec_name"]), int(stream["sample_rate"]),
                       int(stream["channels"]))


def ffmpeg_command(source: Path, target: Target, out: Path) -> list[str]:
    command = ["ffmpeg", "-nostdin", "-v", "error", "-y", "-i", str(source), "-vn",
               "-map_metadata", "-1", "-ac", str(target.channels),
               "-ar", str(target.rate), "-c:a", target.codec]
    if target.bitrate:
        command += ["-b:a", target.bitrate]
    if target.container == "mp3":
        command += ["-write_id3v2", "0"]
    return command + ["-f", target.container, str(out)]


def encode(source: Path, target: Target, out: Path, nice: int = DEFAULT_NICE) -> None:
    """Encode ``source`` to ``out`` atomically (temporary file, then rename)."""
    out.parent.mkdir(parents=True, exist_ok=True)
    partial = out.with_name(out.name + ".part")

    def lower_priority() -> None:
        if nice:
            os.nice(nice)

    try:
        result = subprocess.run(ffmpeg_command(source, target, partial),
                                capture_output=True, text=True, check=False,
                                timeout=FFMPEG_TIMEOUT, preexec_fn=lower_priority)
        if result.returncode != 0:
            raise RuntimeError(f"ffmpeg failed for {source}: {result.stderr.strip()[-300:]}")
        os.replace(partial, out)
    finally:
        partial.unlink(missing_ok=True)


def file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for block in iter(lambda: stream.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


# ---------------------------------------------------------------------------
# Planning
# ---------------------------------------------------------------------------

def normalize_path(path_text: str) -> str:
    """The original path as ``sound/vo/...``; unsafe paths raise ValueError."""
    relative_clip(path_text)  # rejects '..' and absolute-ish parts
    text = path_text.strip().replace("\\", "/")
    while text.startswith("./"):
        text = text[2:]
    if text.startswith("/"):
        raise ValueError(f"unsafe clip path: {path_text}")
    return text


def source_wav(src_root: Path, speaker: str, path_text: str) -> Path:
    return Path(src_root) / speaker / (relative_clip(path_text) + ".wav")


def _read(path: Path) -> list[dict]:
    path = Path(path)
    if not path.is_file():
        return []
    return read_rows(path)


def _write_tsv(path: Path, header: tuple[str, ...], rows: list[tuple]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    partial = path.with_name(path.name + ".part")
    with partial.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream, delimiter="\t", lineterminator="\n")
        writer.writerow(header)
        writer.writerows(rows)
    os.replace(partial, path)


def process_row(row: dict, *, input_root: Path, pack_root: Path,
                src_root: Path, nonspeech_root: Path, nice: int) -> tuple:
    """Produce one pack file.  Returns ``("ok", pack_row)`` or ``("missing", reason)``."""
    rel = normalize_path(row["path"])
    original = Path(input_root) / rel
    out = Path(pack_root) / rel
    rule = row.get("rule", "")
    if not original.is_file():
        return "missing", "original clip not found"
    if rule == "copy":
        if not (out.is_file() and file_sha256(out) == file_sha256(original)):
            out.parent.mkdir(parents=True, exist_ok=True)
            partial = out.with_name(out.name + ".part")
            shutil.copyfile(original, partial)
            os.replace(partial, out)
        fmt = ffprobe(out)
        source = "copy"
    elif rule in ("tts", "rvc_only"):
        root = src_root if row.get("category") == "speech" else nonspeech_root
        wav = source_wav(root, row["speaker"], row["path"])
        if not wav.is_file():
            return "missing", "mastered clip not produced yet"
        target = target_for(ffprobe(original), Path(rel).suffix)
        if not (out.is_file() and out.stat().st_mtime >= wav.stat().st_mtime):
            encode(wav, target, out, nice)
        fmt = ffprobe(out)
        source = "dub"
    else:
        return "missing", f"unknown rule {rule!r}"
    return "ok", (rel, fmt.codec, str(fmt.rate), str(fmt.channels),
                  str(out.stat().st_size), file_sha256(out), source)


def build(speakers: list[str] | None, *, lines: Path, input_root: Path,
          pack_root: Path, src_root: Path, nonspeech_root: Path, state: Path,
          jobs: int = DEFAULT_JOBS, nice: int = DEFAULT_NICE) -> dict:
    """Encode/copy every row of the chosen speakers (all when ``None``)."""
    rows = _read(lines)
    chosen = [r for r in rows if speakers is None or r["speaker"] in speakers]
    results: list[tuple[dict, tuple]] = []
    lock = threading.Lock()

    def work(row: dict) -> None:
        try:
            outcome = process_row(row, input_root=input_root, pack_root=pack_root,
                                  src_root=src_root, nonspeech_root=nonspeech_root,
                                  nice=nice)
        except (RuntimeError, ValueError, OSError, subprocess.SubprocessError) as error:
            outcome = ("missing", f"error: {error}")
        with lock:
            results.append((row, outcome))

    with ThreadPoolExecutor(max_workers=max(1, jobs)) as pool:
        list(pool.map(work, chosen))

    chosen_paths = set()
    for r in chosen:
        try:
            chosen_paths.add(normalize_path(r["path"]))
        except ValueError:
            pass
    kept = [r for r in _read(state / "pack.tsv") if r["path"] not in chosen_paths]
    chosen_speakers = {r["speaker"] for r in chosen}
    kept_missing = [r for r in _read(state / "pack_missing.tsv")
                    if r["speaker"] not in chosen_speakers]

    pack_rows = [tuple(r[k] for k in PACK_HEADER) for r in kept]
    missing_rows = [tuple(r[k] for k in MISSING_HEADER) for r in kept_missing]
    for row, (status, value) in results:
        if status == "ok":
            pack_rows.append(value)
        else:
            missing_rows.append((row["speaker"], row["id"], row["path"], value))
            # a stale file of an earlier run must not survive a now-missing clip
            try:
                (Path(pack_root) / normalize_path(row["path"])).unlink(missing_ok=True)
            except ValueError:
                pass
    _write_tsv(state / "pack.tsv", PACK_HEADER, sorted(pack_rows))
    _write_tsv(state / "pack_missing.tsv", MISSING_HEADER, sorted(missing_rows))
    return {"rows": len(chosen),
            "produced": sum(1 for _, o in results if o[0] == "ok"),
            "missing": sum(1 for _, o in results if o[0] == "missing")}


# ---------------------------------------------------------------------------
# Check
# ---------------------------------------------------------------------------

def check(*, input_root: Path, pack_root: Path, state: Path, jobs: int = DEFAULT_JOBS) -> list[str]:
    """Problems found in ``state/pack.tsv`` versus the files and the originals."""
    rows = _read(state / "pack.tsv")
    problems: list[str] = []
    lock = threading.Lock()

    def verify(row: dict) -> None:
        rel = row["path"]
        found: list[str] = []
        out = Path(pack_root) / rel
        original = Path(input_root) / rel
        try:
            if not out.is_file():
                found.append(f"{rel}: pack file missing")
            elif not original.is_file():
                found.append(f"{rel}: original missing")
            else:
                if file_sha256(out) != row["sha256"]:
                    found.append(f"{rel}: sha256 differs from pack.tsv")
                if row["source"] == "copy":
                    if file_sha256(out) != file_sha256(original):
                        found.append(f"{rel}: copy is not byte-identical")
                else:
                    want = target_for(ffprobe(original), Path(rel).suffix)
                    got = ffprobe(out)
                    if (got.codec, got.rate, got.channels) != (
                            want.expected_codec, want.rate, want.channels):
                        found.append(f"{rel}: format {got} != expected "
                                     f"{want.expected_codec}/{want.rate}/{want.channels}")
        except (RuntimeError, ValueError, OSError, subprocess.SubprocessError) as error:
            found.append(f"{rel}: {error}")
        if found:
            with lock:
                problems.extend(found)

    with ThreadPoolExecutor(max_workers=max(1, jobs)) as pool:
        list(pool.map(verify, rows))
    return sorted(problems)


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m pipeline.encode_final", description=__doc__.split("\n\n")[0])
    chosen = parser.add_mutually_exclusive_group(required=True)
    chosen.add_argument("--speaker", action="append", help="speaker slug (repeatable)")
    chosen.add_argument("--all", action="store_true", help="every speaker")
    chosen.add_argument("--check", action="store_true",
                        help="verify state/pack.tsv with ffprobe; rc != 0 on mismatch")
    parser.add_argument("--src-root", default=str(paths.MASTERED),
                        help="mastered speech clips (default: paths.MASTERED)")
    parser.add_argument("--nonspeech-root", default=None,
                        help="mastered rvc_only clips (default: --src-root)")
    parser.add_argument("--input-root", default=str(paths.INPUT))
    parser.add_argument("--pack-root", default=str(paths.PACK))
    parser.add_argument("--lines", default=None, help="lines table (default: state/lines.tsv)")
    parser.add_argument("--state", default=str(paths.STATE))
    parser.add_argument("--jobs", type=int, default=DEFAULT_JOBS)
    parser.add_argument("--nice", type=int, default=DEFAULT_NICE)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    state = Path(args.state)
    input_root, pack_root = Path(args.input_root), Path(args.pack_root)
    if args.check:
        problems = check(input_root=input_root, pack_root=pack_root, state=state,
                         jobs=args.jobs)
        for problem in problems:
            print(problem, file=sys.stderr)
        total = len(_read(state / "pack.tsv"))
        print(f"check: {total} files, {len(problems)} problems")
        return 1 if problems else 0
    src_root = Path(args.src_root)
    summary = build(None if args.all else args.speaker,
                    lines=Path(args.lines) if args.lines else state / "lines.tsv",
                    input_root=input_root, pack_root=pack_root, src_root=src_root,
                    nonspeech_root=Path(args.nonspeech_root) if args.nonspeech_root else src_root,
                    state=state, jobs=args.jobs, nice=args.nice)
    print(f"rows {summary['rows']}, produced {summary['produced']}, "
          f"missing {summary['missing']} (see {state / 'pack_missing.tsv'})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
