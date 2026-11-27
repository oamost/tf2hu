"""Loudness and duration fit of a dubbed clip to the original English clip (README VI.1).

Per clip the speech core of the dubbed clip (between its leading and trailing
silence, measured at -50 dB with the ``silencedetect`` rule of >= 20 ms) is
compared with the core of the original.  A clip that is LONGER than the
original is sped up (pitch preserved, ``rubberband -3 -D``) to the original
length, but by at most ``MAX_SPEEDUP`` (x1.20); beyond that cap it is sped up by
exactly 1.20 and stays longer than the original.  A clip that is shorter than
the original, or within 2 % of it, is not time-stretched at all: a shorter clip
simply ends earlier.  Nothing is ever slowed down.  The leading/trailing
silence is rebuilt to the original's and a pure gain matches the integrated
loudness of the original (``ebur128``); only a -1 dBTP true-peak ceiling may
reduce it further.  Pitch is never changed.

Policy (f = dubbed core length / original core length):

* f < 0.98          class ``shorter``  untouched, the clip ends earlier
* 0.98 <= f <= 1.02 class ``fit``      untouched
* 1.02 < f <= 1.20  class ``speedup``  sped up to the original length
* f > 1.20          class ``capped``   sped up by exactly 1.20, still longer

``needs_retake`` is "1" only for a ``capped`` clip whose overrun exceeds
``RETAKE_OVERRUN_SEC`` (2 s).  Output: 48 kHz mono 16-bit WAV in
``paths.MASTERED/<speaker>/<rel>.wav``; table ``state/mastering/<speaker>.tsv``
(``speed`` = factor applied, 1.000 when none; ``overrun_sec`` = output length
minus original length, 0 when not longer) and
``state/mastering/<speaker>.retake.txt``.  ``--no-speedup-ids FILE`` masters the
listed ids without any speed change (class flagged ``+plain``, ``speed`` 1.000)
so a clip rejected by ``pipeline.master_gate`` stays loudness-matched.
"""

from __future__ import annotations

import argparse
import csv
import math
import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import wave
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from common import paths
from run.tts_batch import relative_clip, row_key

SLUG = re.compile(r"^[a-z0-9][a-z0-9_-]*$")
SAMPLE_RATE = 48000
SILENCE_DB = -50.0
SILENCE_MIN_SEC = 0.020
TRUE_PEAK_CEILING_DBTP = -1.0
LIMITER_LIMIT = 10 ** (TRUE_PEAK_CEILING_DBTP / 20)
FIT_TOLERANCE = 0.02
MAX_SPEEDUP = 1.20
RETAKE_OVERRUN_SEC = 2.0
MAX_GAIN_DB = 24.0
MIN_CORE_SEC = 0.05
TABLE_HEADER = ("id", "path", "ratio", "stretch_class", "lufs_orig", "lufs_in",
                "lufs_out", "gain_db", "lead_ms_orig", "lead_ms_out",
                "trail_ms_orig", "trail_ms_out", "needs_retake", "speed",
                "overrun_sec")
FLUSH_EVERY = 50


# ---------------------------------------------------------------------------
# Policy
# ---------------------------------------------------------------------------

def classify_factor(factor: float) -> str:
    """``fit`` / ``shorter`` / ``speedup`` / ``capped`` for f = dubbed core / original core."""
    factor = round(float(factor), 6)
    if factor < 1.0 - FIT_TOLERANCE:
        return "shorter"
    if factor <= 1.0 + FIT_TOLERANCE:
        return "fit"
    if factor <= MAX_SPEEDUP:
        return "speedup"
    return "capped"


# ---------------------------------------------------------------------------
# Audio helpers (ffmpeg for decode and loudness, numpy for the rest)
# ---------------------------------------------------------------------------

def _run(cmd: list[str], data: bytes | None = None) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, input=data, capture_output=True, check=False)


def decode(path: Path, rate: int = SAMPLE_RATE) -> np.ndarray:
    """Any audio file as float32 mono at ``rate``."""
    result = _run(["ffmpeg", "-v", "error", "-nostdin", "-i", str(path), "-vn", "-ac", "1",
                   "-ar", str(rate), "-f", "f32le", "-"])
    if result.returncode != 0:
        raise RuntimeError(f"ffmpeg decode failed for {path}: "
                           f"{result.stderr.decode('utf-8', 'replace')[-300:]}")
    return np.frombuffer(result.stdout, dtype="<f4").astype(np.float32)


_LUFS = re.compile(r"Integrated loudness:\s*I:\s*(\S+)\s*LUFS")
_PEAK = re.compile(r"True peak:\s*Peak:\s*(\S+)\s*dBFS")


def measure(samples: np.ndarray, rate: int = SAMPLE_RATE) -> tuple[float | None, float | None]:
    """``(integrated LUFS, true peak dBTP)``; ``None`` when not measurable (silence).

    Clips shorter than one 400 ms gating block have no EBU R128 value; for them
    the unweighted RMS in dB minus 0.691 stands in for it.
    """
    if samples.size == 0 or not np.any(samples):
        return None, None
    result = _run(["ffmpeg", "-hide_banner", "-nostdin", "-nostats", "-f", "f32le", "-ar", str(rate),
                   "-ac", "1", "-i", "-", "-af", "ebur128=peak=true:framelog=quiet", "-f", "null", "-"],
                  np.ascontiguousarray(samples, dtype="<f4").tobytes())
    text = result.stderr.decode("utf-8", "replace")
    found, peak = _LUFS.search(text), _PEAK.search(text)
    lufs = None
    if found and found.group(1) not in ("-inf", "nan"):
        value = float(found.group(1))
        if value > -69.9:
            lufs = value
    if lufs is None:
        rms = float(np.sqrt(np.mean(np.square(samples.astype(np.float64)))))
        lufs = 20 * math.log10(rms) - 0.691 if rms > 0 else None
    true_peak = None
    if peak and peak.group(1) not in ("-inf", "nan"):
        true_peak = float(peak.group(1))
    return lufs, true_peak


def edges(samples: np.ndarray, rate: int = SAMPLE_RATE) -> tuple[int, int]:
    """``(lead, trail)`` silence in samples; a run counts when below -50 dB for >= 20 ms.

    An all-silent clip reports its whole length as lead and no trail.
    """
    threshold = 10 ** (SILENCE_DB / 20)
    loud = np.flatnonzero(np.abs(samples) >= threshold)
    if loud.size == 0:
        return int(samples.size), 0
    minimum = int(round(SILENCE_MIN_SEC * rate))
    lead = int(loud[0])
    trail = int(samples.size - 1 - loud[-1])
    return (lead if lead >= minimum else 0), (trail if trail >= minimum else 0)


def _write_float_wav(path: Path, samples: np.ndarray, rate: int) -> None:
    data = np.ascontiguousarray(samples, dtype="<f4").tobytes()
    header = (b"RIFF" + struct.pack("<I", 36 + len(data)) + b"WAVE" + b"fmt " +
              struct.pack("<IHHIIHH", 16, 3, 1, rate, rate * 4, 4, 32) +
              b"data" + struct.pack("<I", len(data)))
    Path(path).write_bytes(header + data)


def _read_wav(path: Path) -> np.ndarray:
    """Mono float32 samples of a PCM16 or float32 WAV."""
    raw = Path(path).read_bytes()
    if raw[:4] != b"RIFF" or raw[8:12] != b"WAVE":
        raise ValueError("not a WAV file")
    position, fmt, data = 12, None, None
    while position + 8 <= len(raw):
        name, size = raw[position:position + 4], struct.unpack("<I", raw[position + 4:position + 8])[0]
        body = raw[position + 8:position + 8 + size]
        if name == b"fmt ":
            fmt = struct.unpack("<HHIIHH", body[:16])
        elif name == b"data":
            data = body
        position += 8 + size + (size & 1)
    if fmt is None or data is None:
        raise ValueError("incomplete WAV file")
    tag, channels, _, _, _, bits = fmt
    if tag == 3 and bits == 32:
        values = np.frombuffer(data[:len(data) // 4 * 4], dtype="<f4")
    elif tag in (1, 0xFFFE) and bits == 16:
        values = np.frombuffer(data[:len(data) // 2 * 2], dtype="<i2").astype(np.float32) / 32768.0
    else:
        raise ValueError(f"unsupported WAV format tag={tag} bits={bits}")
    return values.reshape(-1, channels)[:, 0].astype(np.float32)


def _write_pcm16_atomic(path: Path, samples: np.ndarray, rate: int = SAMPLE_RATE) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    pcm = np.clip(np.rint(samples.astype(np.float64) * 32768.0), -32768, 32767).astype("<i2")
    handle, name = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    os.close(handle)
    try:
        with wave.open(name, "wb") as out:
            out.setnchannels(1)
            out.setsampwidth(2)
            out.setframerate(rate)
            out.writeframes(pcm.tobytes())
        os.replace(name, path)
    finally:
        if os.path.exists(name):
            os.unlink(name)


# ---------------------------------------------------------------------------
# Time stretch (injectable)
# ---------------------------------------------------------------------------

def fit_length(samples: np.ndarray, count: int) -> np.ndarray:
    """Cut or zero-pad at the end to exactly ``count`` samples."""
    if samples.size >= count:
        return samples[:count].astype(np.float32)
    return np.concatenate([samples, np.zeros(count - samples.size, dtype=np.float32)]).astype(np.float32)


def stretch_audio(core: np.ndarray, target_count: int, rate: int = SAMPLE_RATE) -> tuple[np.ndarray, str]:
    """Stretch ``core`` to ``target_count`` samples without changing pitch.

    Tool order: ``rubberband -3 -D`` (R3 engine, exact duration), the ffmpeg
    ``rubberband`` filter, then ``atempo`` (lower quality, named in the result so
    the table can flag it).  Returns ``(samples, tool)``.
    """
    seconds = target_count / rate
    with tempfile.TemporaryDirectory(prefix="mastering_") as tmp:
        source, target = Path(tmp) / "in.wav", Path(tmp) / "out.wav"
        _write_float_wav(source, core, rate)
        attempts = []
        if shutil.which("rubberband"):
            attempts.append(("rubberband", ["rubberband", "-3", "-q", "-D", f"{seconds:.6f}",
                                             str(source), str(target)]))
        tempo = core.size / target_count
        if shutil.which("ffmpeg"):
            attempts.append(("ffmpeg-rubberband", ["ffmpeg", "-v", "error", "-nostdin", "-y", "-i", str(source),
                                                    "-af", f"rubberband=tempo={tempo:.9f}:engine=finer",
                                                    "-c:a", "pcm_f32le", str(target)]))
            attempts.append(("atempo", ["ffmpeg", "-v", "error", "-nostdin", "-y", "-i", str(source),
                                         "-af", f"atempo={tempo:.9f}", "-c:a", "pcm_f32le", str(target)]))
        errors = []
        for tool, command in attempts:
            if target.exists():
                target.unlink()
            result = _run(command)
            if result.returncode == 0 and target.is_file():
                try:
                    return fit_length(_read_wav(target), target_count), tool
                except ValueError as error:
                    errors.append(f"{tool}: {error}")
            else:
                errors.append(f"{tool}: rc={result.returncode} {result.stderr.decode('utf-8', 'replace')[-200:]}")
        raise RuntimeError("no working time-stretch tool: " + "; ".join(errors))


# ---------------------------------------------------------------------------
# One clip
# ---------------------------------------------------------------------------

@dataclass
class Result:
    ratio: float
    stretch_class: str
    lufs_orig: float | None
    lufs_in: float | None
    lufs_out: float | None
    gain_db: float
    lead_ms_orig: float
    lead_ms_out: float
    trail_ms_orig: float
    trail_ms_out: float
    needs_retake: bool
    tool: str
    audio: np.ndarray
    speed: float = 1.0
    overrun_sec: float = 0.0


def _limit(samples: np.ndarray) -> np.ndarray:
    """Apply the ffmpeg limiter (auto level off) at the true-peak ceiling."""
    result = _run(["ffmpeg", "-v", "error", "-nostdin", "-f", "f32le", "-ar", str(SAMPLE_RATE), "-ac", "1",
                   "-i", "-", "-af", f"alimiter=limit={LIMITER_LIMIT:.6f}:attack=2:release=40:level=disabled",
                   "-f", "f32le", "-"], np.ascontiguousarray(samples, dtype="<f4").tobytes())
    if result.returncode != 0:
        raise RuntimeError(f"limiter failed: {result.stderr.decode('utf-8', 'replace')[-200:]}")
    return fit_length(np.frombuffer(result.stdout, dtype="<f4").astype(np.float32), samples.size)


def master_clip(clip: np.ndarray, original: np.ndarray, *, stretch=stretch_audio,
                rate: int = SAMPLE_RATE, force_plain: bool = False) -> Result:
    """Fit ``clip`` (float mono at ``rate``) to ``original``; ``stretch(core, count)`` is injectable.

    ``force_plain`` masters the clip without any speed change (loudness and edges
    only) and flags the class with ``+plain``; ``--no-speedup-ids`` uses it.
    """
    ratio = clip.size / original.size if original.size else 0.0
    lead_o, trail_o = edges(original, rate)
    lead_i, trail_i = edges(clip, rate)
    clip_silent = not np.any(np.abs(clip) >= 10 ** (SILENCE_DB / 20))
    orig_silent = lead_o >= original.size
    tool = "none"

    # Layout of the output: head silence + core + tail silence.  Normally head/tail
    # are the original's and the core is the clip's speech between its own edges.
    head, tail = lead_o, trail_o
    core = clip[lead_i:clip.size - trail_i]
    target_core = original.size - head - tail
    if clip_silent or orig_silent or target_core < int(MIN_CORE_SEC * rate):
        head = tail = 0                      # nothing to anchor edges on: treat the clip as one block
        core, target_core = clip, original.size

    factor = core.size / target_core if target_core > 0 and core.size else 1.0
    klass = classify_factor(factor)
    speed = 1.0
    if not clip_silent and core.size and target_core > 0:
        if force_plain:
            klass += "+plain"                # loudness only: the requested speed-up is skipped
        elif klass == "speedup":
            core, tool = stretch(core, target_core)
            core = fit_length(np.asarray(core, dtype=np.float32), target_core)
            speed = factor
        elif klass == "capped":
            count = max(1, int(round(core.size / MAX_SPEEDUP)))
            core, tool = stretch(core, count)
            core = fit_length(np.asarray(core, dtype=np.float32), count)
            speed = MAX_SPEEDUP
    body = np.concatenate([np.zeros(head, np.float32), core.astype(np.float32), np.zeros(tail, np.float32)])

    lufs_orig, _ = measure(original, rate)
    lufs_in, _ = measure(clip, rate)
    gain = 0.0
    if lufs_orig is not None and lufs_in is not None:
        gain = max(-MAX_GAIN_DB, min(MAX_GAIN_DB, lufs_orig - lufs_in))
    out = body * np.float32(10 ** (gain / 20))
    if out.size and float(np.max(np.abs(out))) > LIMITER_LIMIT:
        out = _limit(out)
    lufs_out, true_peak = measure(out, rate)
    if true_peak is not None and true_peak > TRUE_PEAK_CEILING_DBTP:
        out = out * np.float32(10 ** ((TRUE_PEAK_CEILING_DBTP - true_peak - 0.02) / 20))
        lufs_out, _ = measure(out, rate)
    out = np.clip(out, -1.0, 1.0).astype(np.float32)
    lead_out, trail_out = edges(out, rate)
    ms = 1000.0 / rate
    overrun = max(0.0, (out.size - original.size) / rate) if original.size else 0.0
    base = klass.split("+")[0]
    return Result(ratio=ratio, stretch_class=klass + ("+atempo" if tool == "atempo" else ""),
                  lufs_orig=lufs_orig, lufs_in=lufs_in, lufs_out=lufs_out, gain_db=gain,
                  lead_ms_orig=lead_o * ms if not orig_silent else 0.0, lead_ms_out=lead_out * ms,
                  trail_ms_orig=trail_o * ms, trail_ms_out=trail_out * ms,
                  needs_retake=(base == "capped" and overrun > RETAKE_OVERRUN_SEC),
                  tool=tool, audio=out, speed=speed, overrun_sec=overrun)


# ---------------------------------------------------------------------------
# Table, selection, run
# ---------------------------------------------------------------------------

def _fmt(value, digits: int = 2) -> str:
    return "" if value is None else f"{value:.{digits}f}"


def row_of(row_id: str, row_path: str, result: Result) -> dict[str, str]:
    return {"id": row_id, "path": row_path, "ratio": f"{result.ratio:.4f}",
            "stretch_class": result.stretch_class, "lufs_orig": _fmt(result.lufs_orig),
            "lufs_in": _fmt(result.lufs_in), "lufs_out": _fmt(result.lufs_out),
            "gain_db": f"{result.gain_db:.2f}", "lead_ms_orig": _fmt(result.lead_ms_orig, 1),
            "lead_ms_out": _fmt(result.lead_ms_out, 1), "trail_ms_orig": _fmt(result.trail_ms_orig, 1),
            "trail_ms_out": _fmt(result.trail_ms_out, 1), "needs_retake": "1" if result.needs_retake else "0",
            "speed": f"{result.speed:.3f}", "overrun_sec": f"{result.overrun_sec:.3f}"}


def table_path(speaker: str, state_root=None) -> Path:
    root = Path(state_root) if state_root is not None else Path(paths.STATE)
    return root / "mastering" / f"{speaker}.tsv"


def read_table(path: Path) -> dict[str, dict[str, str]]:
    path = Path(path)
    if not path.is_file():
        return {}
    with path.open(encoding="utf-8", newline="") as stream:
        return {row["id"]: row for row in csv.DictReader(stream, delimiter="\t") if row.get("id")}


def _atomic_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    handle, name = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(handle, "w", encoding="utf-8", newline="") as stream:
            stream.write(text)
        os.replace(name, path)
    finally:
        if os.path.exists(name):
            os.unlink(name)


def write_table(path: Path, rows: dict[str, dict[str, str]]) -> None:
    lines = ["\t".join(TABLE_HEADER)]
    for key in sorted(rows):
        lines.append("\t".join(rows[key].get(column, "") for column in TABLE_HEADER))
    _atomic_text(Path(path), "\n".join(lines) + "\n")
    retake = [key for key in sorted(rows) if rows[key].get("needs_retake") == "1"]
    _atomic_text(Path(path).with_suffix(".retake.txt"), "".join(f"{key}\n" for key in retake))


@dataclass(frozen=True)
class Clip:
    row_id: str
    row_path: str
    source: Path
    original: Path
    target: Path


def default_src_root(speaker: str) -> Path:
    """The isolator output when it ran for the speaker, else the RVC output."""
    final = Path(paths.FINAL) / speaker
    if final.is_dir() and any(final.rglob("*.wav")):
        return Path(paths.FINAL)
    return Path(paths.CONVERTED)


def select_clips(table, speaker: str, *, src_root: Path, input_root: Path,
                 out_root: Path) -> tuple[list[Clip], list[tuple[str, Path]]]:
    """``(clips sorted by id, missing sources)``; rule=copy rows are not ours."""
    clips, missing, seen = [], [], set()
    for row in table:
        row_speaker = (row.get("speaker") or "").strip()
        if row_speaker and row_speaker != speaker:
            continue
        row_id, row_path = row_key(row), (row.get("path") or "").strip()
        if not row_id or not row_path or row_id in seen:
            continue
        category = (row.get("category") or ("speech" if "category" not in row else "")).strip()
        rule = (row.get("rule") or ("tts" if "rule" not in row else "")).strip()
        if not ((category == "speech" and rule == "tts") or (category == "nonspeech" and rule == "rvc_only")):
            continue
        seen.add(row_id)
        rel = relative_clip(row_path)
        source = Path(src_root) / speaker / (rel + ".wav")
        original = Path(input_root) / row_path
        if not source.is_file() or not original.is_file():
            missing.append((row_id, source if not source.is_file() else original))
            continue
        clips.append(Clip(row_id, row_path, source, original, Path(out_root) / speaker / (rel + ".wav")))
    clips.sort(key=lambda clip: clip.row_id)
    missing.sort(key=lambda item: item[0])
    return clips, missing


def is_current(clip: Clip, rows: dict[str, dict[str, str]]) -> bool:
    if clip.row_id not in rows or not clip.target.is_file():
        return False
    stamp = clip.target.stat().st_mtime
    return stamp >= clip.source.stat().st_mtime and stamp >= clip.original.stat().st_mtime


def _read_lines(path: Path) -> list[dict[str, str]]:
    with Path(path).open(encoding="utf-8", newline="") as stream:
        return list(csv.DictReader(stream, delimiter="\t"))


def process(clip: Clip, stretch, plain: bool = False) -> dict[str, str]:
    result = master_clip(decode(clip.source), decode(clip.original), stretch=stretch,
                         force_plain=plain)
    _write_pcm16_atomic(clip.target, result.audio)
    return row_of(clip.row_id, clip.row_path, result)


def read_ids(path) -> set[str]:
    """Ids listed one per line (``--no-speedup-ids``, ``master_gate`` revert lists)."""
    if path is None:
        return set()
    return {line.strip() for line in Path(path).read_text(encoding="utf-8").splitlines()
            if line.strip()}


def run(*, speaker: str, src_root=None, lines=None, limit: int | None = None, jobs: int = 8,
        out_root=None, input_root=None, state_root=None, stretch=stretch_audio,
        no_speedup=None) -> int:
    """Master one speaker's clips; returns 0 unless a clip failed.

    ``no_speedup`` is a file of ids (one per line) to master with speed 1.0
    (loudness only, class flagged ``+plain``); such a clip is always redone.
    """
    if not SLUG.match(speaker or ""):
        raise ValueError("speaker must be a lowercase slug")
    if jobs < 1:
        raise ValueError("jobs must be positive")
    if limit is not None and limit < 0:
        raise ValueError("limit must not be negative")
    state = Path(state_root) if state_root is not None else Path(paths.STATE)
    source_table = Path(lines) if lines is not None else state / "lines.tsv"
    if not source_table.is_file():
        raise FileNotFoundError(f"lines table not found: {source_table}")
    plain_ids = read_ids(no_speedup)
    source = Path(src_root) if src_root is not None else default_src_root(speaker)
    clips, missing = select_clips(
        _read_lines(source_table), speaker, src_root=source,
        input_root=Path(input_root) if input_root is not None else Path(paths.INPUT),
        out_root=Path(out_root) if out_root is not None else Path(paths.MASTERED))
    if limit is not None:
        clips = clips[:limit]
    table_file = table_path(speaker, state)
    rows = read_table(table_file)
    pending = [clip for clip in clips
               if clip.row_id in plain_ids or not is_current(clip, rows)]
    print(f"speaker={speaker} src={source} selected={len(clips)} pending={len(pending)} "
          f"skipped={len(clips) - len(pending)} missing={len(missing)} "
          f"plain={sum(1 for clip in clips if clip.row_id in plain_ids)}", flush=True)

    failed, done = 0, 0
    with ThreadPoolExecutor(max_workers=jobs) as pool:
        futures = [(clip, pool.submit(process, clip, stretch, clip.row_id in plain_ids))
                   for clip in pending]
        for clip, future in futures:
            try:
                rows[clip.row_id] = future.result()
            except Exception as error:  # one bad clip must not stop the batch
                failed += 1
                print(f"FAILED {clip.row_id}: {error}", file=sys.stderr, flush=True)
                continue
            done += 1
            if done % FLUSH_EVERY == 0:
                write_table(table_file, rows)
    if pending or not table_file.is_file():
        write_table(table_file, rows)
    print(f"mastered={done} failed={failed} table={table_file}", flush=True)
    return 1 if failed else 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Loudness + duration fit to the original clip (VI.1)")
    parser.add_argument("--speaker", required=True)
    parser.add_argument("--src-root", help="default: final/ when the isolator ran, else converted/")
    parser.add_argument("--lines", help="lines table (default: state/lines.tsv)")
    parser.add_argument("--limit", type=int)
    parser.add_argument("--jobs", type=int, default=8)
    parser.add_argument("--no-speedup-ids", type=Path, default=None,
                        help="ids (one per line) to master with speed 1.0, loudness only "
                             "(e.g. state/master_gate/<speaker>.revert.txt)")
    args = parser.parse_args(argv)
    return run(speaker=args.speaker, src_root=args.src_root, lines=args.lines,
               limit=args.limit, jobs=args.jobs, no_speedup=args.no_speedup_ids)


if __name__ == "__main__":
    raise SystemExit(main())
