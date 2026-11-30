"""Voice isolator adapter (README V.1): Inworld Voice Isolator v1 over a speaker's clips.

Maps ``<src-root>/<speaker>/**/*.wav`` to ``<dst-root>/<speaker>/<same relative path>``
(48 kHz mono, 16-bit PCM), resumable and atomic, with one TSV row per clip in
``state/isolator/<speaker>.tsv``.  No loudness change and no trimming: mastering is a
later task.  The only level difference is the removed noise.

The module imports without torch (the project venv runs the unit tests with an
injected ``process``); the CLI runs under the isolator environment::

    thirdparty/isolator_env/bin/python -m pipeline.voice_isolator --speaker heavy \\
        [--src-root paths.CONVERTED] [--dst-root paths.FINAL] [--limit N] [--device cuda|cpu]

Environment: ``python -m run.isolator_env``.  The weights are the local
``thirdparty/voice-isolator/denoiser.safetensors`` (size and SHA-256 declared in
``run/bootstrap.py`` and checked before loading); the package is never allowed to
download anything.

Memory: the offline model sees 8 s chunks with 2 s overlap (``--chunk-seconds``,
``--overlap-seconds`` shrink them); VRAM peak is printed at the end on cuda.
"""

from __future__ import annotations

import argparse
import hashlib
import math
import os
import re
import sys
import time
from pathlib import Path

import numpy as np

from common import paths

MODEL_RATE = 48000
SLUG = re.compile(r"^[a-z0-9][a-z0-9_-]*$")
STATS_HEADER = ("path", "src_rms_db", "dst_rms_db", "src_peak", "dst_peak",
                "removed_rms_db", "seconds")
WEIGHTS = paths.THIRDPARTY / "voice-isolator" / "denoiser.safetensors"
WEIGHTS_ARTIFACT = "voice_isolator_denoiser"
SILENCE_DB = -120.0


# --- path mapping, resume ------------------------------------------------------------

def list_clips(src_dir: Path) -> list[Path]:
    """All ``*.wav`` files below ``src_dir``, sorted by relative path.

    Directories and files whose name starts with ``_`` or ``.`` are skipped: ``_takes/``
    holds archived stale TTS takes and ``.partial-*`` are interrupted writes.
    """
    src_dir = Path(src_dir)
    if not src_dir.is_dir():
        return []
    return sorted((p for p in src_dir.rglob("*.wav")
                   if p.is_file() and not any(part[0] in "_." for part in
                                              p.relative_to(src_dir).parts)),
                  key=lambda p: p.relative_to(src_dir).as_posix())


def map_destination(src: Path, src_dir: Path, dst_dir: Path) -> Path:
    """The destination of ``src`` below ``dst_dir``, same relative path."""
    return Path(dst_dir) / Path(src).relative_to(src_dir)


def is_up_to_date(src: Path, dst: Path) -> bool:
    """True when ``dst`` exists, is not empty and is not older than ``src``."""
    try:
        return dst.stat().st_size > 0 and dst.stat().st_mtime >= Path(src).stat().st_mtime
    except FileNotFoundError:
        return False


# --- stats -----------------------------------------------------------------------------

def rms_db(wav) -> float:
    wav = np.asarray(wav, dtype=np.float64)
    if wav.size == 0:
        return SILENCE_DB
    rms = math.sqrt(float(np.mean(wav * wav)))
    return max(20.0 * math.log10(rms), SILENCE_DB) if rms > 0 else SILENCE_DB


def peak(wav) -> float:
    wav = np.asarray(wav)
    return float(np.max(np.abs(wav))) if wav.size else 0.0


def stats_row(rel_path: str, src, dst, seconds: float) -> tuple:
    """``(path, src_rms_db, dst_rms_db, src_peak, dst_peak, removed_rms_db, seconds)``.

    ``src`` and ``dst`` are equal-length mono float arrays at the model rate (``dst`` the
    value that is written, after the s16 scale-down); ``removed_rms_db`` is the RMS of
    ``src - dst``, the energy the isolator took away.
    """
    return (rel_path, rms_db(src), rms_db(dst), peak(src), peak(dst),
            rms_db(np.asarray(src, dtype=np.float64) - np.asarray(dst, dtype=np.float64)),
            seconds)


def format_row(row: tuple) -> str:
    path, src_rms, dst_rms, src_peak, dst_peak, removed, seconds = row
    return "\t".join((str(path), f"{src_rms:.2f}", f"{dst_rms:.2f}", f"{src_peak:.5f}",
                      f"{dst_peak:.5f}", f"{removed:.2f}", f"{seconds:.2f}"))


def append_row(tsv: Path, row: tuple) -> None:
    tsv = Path(tsv)
    tsv.parent.mkdir(parents=True, exist_ok=True)
    new = not tsv.exists() or tsv.stat().st_size == 0
    with tsv.open("a", encoding="utf-8") as stream:
        if new:
            stream.write("\t".join(STATS_HEADER) + "\n")
        stream.write(format_row(row) + "\n")


# --- audio I/O (soundfile is imported lazily: the project venv has none) -----------------

def read_wav(path: Path):
    """Mono float32 array and the file's sample rate (channels are averaged)."""
    import soundfile as sf
    data, rate = sf.read(str(path), dtype="float32", always_2d=True)
    return np.ascontiguousarray(data.mean(axis=1), dtype=np.float32), int(rate)


def write_wav(path: Path, wav, rate: int) -> np.ndarray:
    """Atomically write 16-bit PCM; returns the float values that were written.

    A waveform peaking above 1.0 is scaled down to peak 1.0 (the model overshoots the
    input peak on loud clips; clipping would distort).  The temporary file is created
    beside the destination and renamed into place, so a crash never leaves a partial
    file that a resumed run would treat as done.
    """
    import soundfile as sf
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    wav = np.asarray(wav, dtype=np.float32)
    top = peak(wav)
    if top > 1.0:
        wav = wav / np.float32(top)
    staging = path.with_name(f".partial-{os.getpid()}-{path.name}")
    try:
        sf.write(str(staging), wav, rate, subtype="PCM_16", format="WAV")
        os.replace(staging, path)
    finally:
        if staging.exists():
            staging.unlink()
    return wav


def resample_to_model_rate(wav, rate: int):
    """The input at 48 kHz for the stats (identity at 48 kHz)."""
    if rate == MODEL_RATE:
        return np.asarray(wav, dtype=np.float32)
    import torch
    from inworld.voice_isolation import audio
    return audio.resample(torch.from_numpy(np.asarray(wav, dtype=np.float32)),
                          rate, MODEL_RATE).numpy()


# --- one file -------------------------------------------------------------------------------

def isolate_file(src, dst, *, device="cuda", process=None, reader=read_wav,
                 writer=write_wav, resampler=resample_to_model_rate) -> tuple:
    """Isolate ``src`` into ``dst`` (48 kHz mono s16); returns ``(src, written, seconds)``.

    ``process(wav, sr)`` returns the isolated voice as a 48 kHz mono float array; when it
    is None the real model is loaded (cached per device) with ``device``.
    """
    if process is None:
        process = load_process(device)
    wav, rate = reader(Path(src))
    started = time.monotonic()
    voice = np.asarray(process(wav, rate), dtype=np.float32)
    source = np.asarray(resampler(wav, rate), dtype=np.float32)
    n = min(len(source), len(voice))
    written = writer(Path(dst), voice[:n], MODEL_RATE)
    return source[:n], np.asarray(written, dtype=np.float32)[:n], time.monotonic() - started


# --- batch ------------------------------------------------------------------------------------

def run_speaker(speaker: str, *, src_root=None, dst_root=None, limit=None, device="cuda",
                process=None, state_root=None, reader=read_wav, writer=write_wav,
                resampler=resample_to_model_rate, log=print) -> dict:
    """Isolate every pending clip of ``speaker``; returns counters."""
    if not SLUG.match(speaker):
        raise ValueError(f"bad speaker slug: {speaker!r}")
    src_dir = Path(src_root if src_root is not None else paths.CONVERTED) / speaker
    dst_dir = Path(dst_root if dst_root is not None else paths.FINAL) / speaker
    tsv = Path(state_root if state_root is not None else paths.STATE) / "isolator" / f"{speaker}.tsv"
    clips = list_clips(src_dir)
    skip_file = Path(paths.STATE) / "gpu_chain" / "skip_rel.txt"
    if src_root is None and dst_root is None and skip_file.is_file():
        # review-v2 GPU chain: clips about to be regenerated (bulk_regen) are not isolated twice
        skip = {line for line in skip_file.read_text(encoding="utf-8").splitlines() if line.startswith(speaker + "/")}
        clips = [c for c in clips if f"{speaker}/{c.relative_to(src_dir).as_posix()}" not in skip]
    counts = {"total": len(clips), "done": 0, "skipped": 0, "failed": 0, "seconds": 0.0}
    for src in clips:
        dst = map_destination(src, src_dir, dst_dir)
        if is_up_to_date(src, dst):
            counts["skipped"] += 1
            continue
        if limit is not None and counts["done"] >= limit:
            break
        rel = src.relative_to(src_dir).as_posix()
        if process is None:
            process = load_process(device)
        try:
            source, written, seconds = isolate_file(src, dst, device=device, process=process,
                                                    reader=reader, writer=writer,
                                                    resampler=resampler)
        except Exception as error:  # one bad clip must not stop the batch
            counts["failed"] += 1
            log(f"FAILED {rel}: {error}")
            continue
        append_row(tsv, stats_row(rel, source, written, seconds))
        counts["done"] += 1
        counts["seconds"] += seconds
        log(f"{rel}\t{seconds:.2f}s")
    return counts


# --- the real model ----------------------------------------------------------------------------------

def _sha256(path: Path) -> str:
    with Path(path).open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def check_weights(weights: Path = WEIGHTS) -> Path:
    """Verify the local checkpoint against the size and SHA-256 declared in run/bootstrap.py."""
    from run.bootstrap import DECLARED_ARTIFACTS
    declared = next(a for a in DECLARED_ARTIFACTS if a.name == WEIGHTS_ARTIFACT)
    weights = Path(weights)
    if not weights.is_file() or weights.stat().st_size != declared.expected_bytes:
        raise RuntimeError(f"missing or wrong-sized weights: {weights} (run run/bootstrap.py)")
    if _sha256(weights) != declared.expected_sha256:
        raise RuntimeError(f"SHA-256 mismatch: {weights}")
    return weights


_PROCESSES: dict = {}


def load_process(device="cuda", *, threads=None, chunk_seconds=None, overlap_seconds=None):
    """Return ``process(wav, sr)`` backed by the real model on ``device`` (cached)."""
    key = (device, chunk_seconds, overlap_seconds)
    if key in _PROCESSES:
        return _PROCESSES[key]
    import torch
    from inworld import voice_isolation
    if threads:
        torch.set_num_threads(int(threads))
    model = voice_isolation.VoiceIsolator(str(check_weights()), device=device)

    def process(wav, rate):
        with torch.inference_mode():
            out = model.isolate(np.asarray(wav, dtype=np.float32), rate,
                                output_sample_rate=MODEL_RATE, chunk_seconds=chunk_seconds,
                                overlap_seconds=overlap_seconds)
        return np.asarray(out, dtype=np.float32)

    _PROCESSES[key] = process
    return process


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--speaker", required=True)
    parser.add_argument("--src-root", type=Path, default=paths.CONVERTED)
    parser.add_argument("--dst-root", type=Path, default=paths.FINAL)
    parser.add_argument("--limit", type=int, default=None, help="process at most N pending clips")
    parser.add_argument("--state-root", type=Path, default=paths.STATE,
                        help="where isolator/<speaker>.tsv is written")
    parser.add_argument("--device", choices=("cuda", "cpu"), default="cuda")
    parser.add_argument("--threads", type=int, default=4, help="torch CPU threads")
    parser.add_argument("--chunk-seconds", type=float, default=None,
                        help="model chunk length (default 8; smaller = less VRAM)")
    parser.add_argument("--overlap-seconds", type=float, default=None)
    args = parser.parse_args(argv)
    process = load_process(args.device, threads=args.threads, chunk_seconds=args.chunk_seconds,
                           overlap_seconds=args.overlap_seconds)
    if args.device == "cuda":
        import torch
        torch.cuda.reset_peak_memory_stats()
    counts = run_speaker(args.speaker, src_root=args.src_root, dst_root=args.dst_root,
                         limit=args.limit, device=args.device, process=process,
                         state_root=args.state_root)
    per_clip = counts["seconds"] / counts["done"] if counts["done"] else 0.0
    line = (f"speaker={args.speaker} total={counts['total']} done={counts['done']} "
            f"skipped={counts['skipped']} failed={counts['failed']} s_per_clip={per_clip:.2f}")
    if args.device == "cuda":
        import torch
        line += f" peak_vram_mb={torch.cuda.max_memory_allocated() / 2**20:.0f}"
    print(line)
    return 1 if counts["failed"] else 0


if __name__ == "__main__":
    sys.exit(main())
