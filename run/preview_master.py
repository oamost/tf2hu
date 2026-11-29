"""CPU-only preview mastering: tempo, per-speaker spectral match and loudness (owner request 2026-11-29).

Fixes three in-game problems of the first preview packs:

* **Loudness.**  The English originals are brickwall-limited (peak 0 dBFS, speech RMS about -12.5 dB); the dubbed
  clips have a larger crest factor, so a pure gain to the original LUFS hit the -1 dBTP limiter and stayed
  quiet (3813 clips > 1 dB below, spread of several dB).  Here every clip gets a gentle compressor first and an
  iterated gain + limiter loop until its integrated loudness is ``EN LUFS + BOOST_DB``.
* **Tempo.**  The dubbed speech core (between its edges) is sped up (rubberband R3, pitch kept) to
  ``TARGET_FIT`` x the original core, at least ``MIN_SPEEDUP`` and at most ``MAX_SPEEDUP``.
* **Thin voices.**  Per speaker a smooth EQ curve (dubbed -> original long-term spectrum, 1/3-octave bands,
  clamped to ``EQ_MIN_DB..EQ_MAX_DB``) is derived from a sample of clips and applied to every clip of the speaker.

Reads ``converted/`` and ``input/`` only; writes under ``--out`` (default ``out/preview/src_v3``) and the table
``--out/../v3_table.tsv``.  No GPU.  Run: ``python -m run.preview_master [--limit N] [--speaker X] [--jobs 10]``.
"""
from __future__ import annotations

import argparse
import csv
import sys
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np

from common import paths
from pipeline.mastering import (LIMITER_LIMIT, SAMPLE_RATE, TRUE_PEAK_CEILING_DBTP, _limit, _run,
                                _write_pcm16_atomic, decode, edges, fit_length, measure, stretch_audio)
from run.tts_batch import read_rows, relative_clip

BOOST_DB = 1.0            # target = original LUFS + this (owner: clips were too quiet in game)
TARGET_FIT = 0.95         # dubbed core aims at this fraction of the original core
MIN_SPEEDUP = 1.05        # every tts clip is at least this much faster
MAX_SPEEDUP = 1.35        # rubberband stays clean up to about this
EQ_MIN_DB, EQ_MAX_DB = -3.0, 6.0
EQ_SAMPLE = 160           # clips per speaker used to estimate the curve
BANDS = np.array([63, 80, 100, 125, 160, 200, 250, 315, 400, 500, 630, 800, 1000, 1250, 1600, 2000, 2500,
                  3150, 4000, 5000, 6300, 8000, 10000], dtype=np.float64)
REF_LO, REF_HI = 300.0, 3000.0
HEADER = ("id", "path", "speaker", "f_in", "speed", "en_lufs", "hu_lufs", "lufs_out", "tp_out", "iters", "note")


# ---------------------------------------------------------------------------
# Spectrum / EQ
# ---------------------------------------------------------------------------

def band_levels(x: np.ndarray, rate: int = SAMPLE_RATE) -> np.ndarray | None:
    """Mean power (linear) per 1/3-octave band over the active frames of ``x``; None when too short."""
    n = 2048
    if x.size < n * 2:
        return None
    frames = np.lib.stride_tricks.sliding_window_view(x, n)[::n // 2]
    energy = np.sqrt((frames ** 2).mean(1))
    keep = frames[energy > energy.max() * 0.15]
    if len(keep) < 3:
        return None
    spec = (np.abs(np.fft.rfft(keep * np.hanning(n), axis=1)) ** 2).mean(0)
    freqs = np.fft.rfftfreq(n, 1 / rate)
    edges_ = np.concatenate([[BANDS[0] / 2 ** (1 / 6)], BANDS * 2 ** (1 / 6)])
    return np.array([spec[(freqs >= edges_[i]) & (freqs < edges_[i + 1])].sum() for i in range(len(BANDS))]) + 1e-12


def normalize_db(levels_db: np.ndarray) -> np.ndarray:
    ref = (BANDS >= REF_LO) & (BANDS <= REF_HI)
    return levels_db - levels_db[ref].mean()


def speaker_curve(pairs: list[tuple[Path, Path]]) -> tuple[np.ndarray, int]:
    """EQ curve in dB at ``BANDS`` (original minus dubbed, normalised mid-band), and the clip count used."""
    en_sum, hu_sum, used = np.zeros(len(BANDS)), np.zeros(len(BANDS)), 0
    for en, hu in pairs:
        try:
            a, b = band_levels(decode(en)), band_levels(decode(hu))
        except RuntimeError:
            continue
        if a is None or b is None:
            continue
        en_sum += a
        hu_sum += b
        used += 1
    if used == 0:
        return np.zeros(len(BANDS)), 0
    curve = normalize_db(10 * np.log10(en_sum / used)) - normalize_db(10 * np.log10(hu_sum / used))
    kernel = np.array([0.25, 0.5, 0.25])
    padded = np.concatenate([[curve[0]], curve, [curve[-1]]])
    smooth = np.convolve(padded, kernel, mode="valid")
    taper = np.clip((BANDS - 5000.0) / 3000.0, 0.0, 1.0)      # leave the top octave alone
    return np.clip(smooth * (1 - taper), EQ_MIN_DB, EQ_MAX_DB), used


def apply_eq(x: np.ndarray, curve_db: np.ndarray, rate: int = SAMPLE_RATE) -> np.ndarray:
    if not np.any(np.abs(curve_db) > 0.05) or x.size == 0:
        return x
    size = 1 << int(np.ceil(np.log2(x.size + 4096)))
    spectrum = np.fft.rfft(x, size)
    freqs = np.fft.rfftfreq(size, 1 / rate)
    gains = np.interp(np.log(np.maximum(freqs, 1.0)), np.log(BANDS), curve_db)   # flat beyond the ends
    out = np.fft.irfft(spectrum * 10 ** (gains / 20), size)[:x.size]
    return out.astype(np.float32)


# ---------------------------------------------------------------------------
# One clip
# ---------------------------------------------------------------------------

def _compress(x: np.ndarray) -> np.ndarray:
    result = _run(["ffmpeg", "-v", "error", "-nostdin", "-f", "f32le", "-ar", str(SAMPLE_RATE), "-ac", "1", "-i", "-",
                   "-af", "acompressor=threshold=0.125:ratio=3:attack=5:release=80:makeup=1:knee=4",
                   "-f", "f32le", "-"], np.ascontiguousarray(x, dtype="<f4").tobytes())
    if result.returncode != 0:
        raise RuntimeError("compressor failed: " + result.stderr.decode("utf-8", "replace")[-200:])
    return fit_length(np.frombuffer(result.stdout, dtype="<f4").astype(np.float32), x.size)


def loud_match(x: np.ndarray, target: float) -> tuple[np.ndarray, float | None, float | None, int]:
    """Compress, then iterate gain + limiter until the integrated loudness reaches ``target`` (+-0.3 dB)."""
    base = _compress(x)
    lufs, _ = measure(base)
    if lufs is None:
        return x, None, None, 0
    gain, out, last, tp = target - lufs, base, None, None
    for step in range(1, 6):
        out = base * np.float32(10 ** (gain / 20))
        if float(np.max(np.abs(out))) > LIMITER_LIMIT:
            out = _limit(out)
        last, tp = measure(out)
        if last is None or abs(target - last) <= 0.3 or gain > 30:
            break
        gain += (target - last) * 1.0
    if tp is not None and tp > TRUE_PEAK_CEILING_DBTP:
        out = out * np.float32(10 ** ((TRUE_PEAK_CEILING_DBTP - tp - 0.02) / 20))
        last, tp = measure(out)
    return np.clip(out, -1.0, 1.0).astype(np.float32), last, tp, step


def tempo(core: np.ndarray, target_core: int) -> tuple[np.ndarray, float]:
    """Speed ``core`` up so it reaches ``TARGET_FIT`` x ``target_core`` within ``[MIN_SPEEDUP, MAX_SPEEDUP]``."""
    factor = core.size / max(1, target_core)
    speed = min(MAX_SPEEDUP, max(MIN_SPEEDUP, factor / TARGET_FIT))
    count = max(1, int(round(core.size / speed)))
    out, _ = stretch_audio(core, count)
    return fit_length(out, count), speed


def master(en_path: Path, hu_path: Path, curve: np.ndarray, speech: bool) -> tuple[np.ndarray, dict]:
    original, clip = decode(en_path), decode(hu_path)
    info = {"f_in": "", "speed": "1.000", "note": ""}
    en_lufs, _ = measure(original)
    hu_lufs, _ = measure(clip)
    info["en_lufs"], info["hu_lufs"] = en_lufs, hu_lufs
    if en_lufs is None or hu_lufs is None or not np.any(clip):
        info["note"] = "unmeasurable, copied"
        return clip, info
    lead_o, trail_o = edges(original)
    lead_i, trail_i = edges(clip)
    core = clip[lead_i:clip.size - trail_i]
    target_core = original.size - lead_o - trail_o
    if speech and core.size > 0 and target_core >= int(0.05 * SAMPLE_RATE):
        info["f_in"] = f"{core.size / target_core:.3f}"
        core, speed = tempo(core, target_core)
        info["speed"] = f"{speed:.3f}"
        body = np.concatenate([np.zeros(min(lead_o, 9600), np.float32), core, np.zeros(min(trail_o, 4800), np.float32)])
    else:
        body = clip
    body = apply_eq(body, curve)
    out, lufs_out, tp, iters = loud_match(body, en_lufs + BOOST_DB)
    info.update(lufs_out=lufs_out, tp_out=tp, iters=iters)
    return out, info


# ---------------------------------------------------------------------------
# Batch
# ---------------------------------------------------------------------------

def _fmt(v) -> str:
    return "" if v is None else (v if isinstance(v, str) else f"{v:.2f}")


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--src", default=str(paths.DATA / "converted"))
    parser.add_argument("--out", default=str(paths.DATA / "out/preview/src_v3"))
    parser.add_argument("--speaker")
    parser.add_argument("--limit", type=int)
    parser.add_argument("--jobs", type=int, default=10)
    parser.add_argument("--no-eq", action="store_true")
    args = parser.parse_args(argv)
    src, out_root = Path(args.src), Path(args.out)
    jobs, per_speaker = [], {}
    for r in read_rows(paths.STATE / "lines.tsv"):
        if r["rule"] not in ("tts", "rvc_only") or (args.speaker and r["speaker"] != args.speaker):
            continue
        en = paths.INPUT / r["path"]
        hu = src / r["speaker"] / (relative_clip(r["path"]) + ".wav")
        if en.is_file() and hu.is_file():
            jobs.append((r, en, hu, out_root / r["speaker"] / (relative_clip(r["path"]) + ".wav")))
            if r["rule"] == "tts":
                per_speaker.setdefault(r["speaker"], []).append((en, hu))
    if args.limit:
        jobs = jobs[:args.limit]
    print(f"clips: {len(jobs)}", flush=True)

    curves = {}
    for speaker, pairs in sorted(per_speaker.items()):
        if args.speaker is None or speaker == args.speaker:
            step = max(1, len(pairs) // EQ_SAMPLE)
            curve, used = (np.zeros(len(BANDS)), 0) if args.no_eq else speaker_curve(pairs[::step][:EQ_SAMPLE])
            curves[speaker] = curve
            print(f"eq {speaker:14s} n={used:3d} " + " ".join(f"{v:+.0f}" for v in curve[::2]), flush=True)

    rows, lock, done = [], threading.Lock(), [0]

    def work(job):
        r, en, hu, out = job
        try:
            audio, info = master(en, hu, curves.get(r["speaker"], np.zeros(len(BANDS))), r["rule"] == "tts")
            _write_pcm16_atomic(out, audio)
            note = info["note"]
        except Exception as error:   # one bad clip must not stop the batch
            info, note = {}, f"error: {str(error)[:100]}"
        row = (r["id"], r["path"], r["speaker"], info.get("f_in", ""), info.get("speed", ""),
               _fmt(info.get("en_lufs")), _fmt(info.get("hu_lufs")), _fmt(info.get("lufs_out")),
               _fmt(info.get("tp_out")), str(info.get("iters", "")), note)
        with lock:
            rows.append(row)
            done[0] += 1
            if done[0] % 500 == 0:
                print(f"progress {done[0]}/{len(jobs)}", flush=True)

    with ThreadPoolExecutor(args.jobs) as pool:
        list(pool.map(work, jobs))
    rows.sort(key=lambda row: row[1])
    table = out_root.parent / "v3_table.tsv"
    with table.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream, delimiter="\t", lineterminator="\n")
        writer.writerow(HEADER)
        writer.writerows(rows)
    errors = sum(1 for row in rows if row[10].startswith("error"))
    print(f"done {len(rows)} errors={errors} table={table}", flush=True)
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
