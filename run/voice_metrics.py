"""Per-clip voice "thinness" for the review dashboard (``state/review/voice_metrics.tsv``), CPU only.

For every tts row the delivered Hungarian clip (``out/preview/src_current/<speaker>/<rel>.wav``, the mastered take the
dashboard plays) is compared with its English original:

* ``f0_en`` / ``f0_hu`` - median RMVPE f0 of the voiced frames, ``semitones`` = HU vs EN;
* ``low_en`` / ``low_hu`` - share of 80..300 Hz energy in 80..4000 Hz (body of the voice);
* ``thin`` = 1 only when BOTH cues agree: the HU voice is >= ``THIN_SEMITONES`` higher AND has < ``THIN_LOW_RATIO`` of the
  original's low share (one cue alone flagged ~40 % of the clips: per-line delivery and yin octave errors).

Run with the RVC env (librosa): ``thirdparty/rvc_env/bin/python -m run.voice_metrics [--jobs 12] [--speaker X]``.
"""
from __future__ import annotations

import argparse
import csv
import os
import sys
import tempfile
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

from common import paths  # noqa: E402
from run.tts_batch import read_rows, relative_clip, row_key  # noqa: E402

THIN_SEMITONES = 3.0
THIN_LOW_RATIO = 0.8
HEADER = ("id", "speaker", "f0_en", "f0_hu", "semitones", "low_en", "low_hu", "thin")


def measure(path: str):
    """(median f0 Hz or None, low-band share) of one file."""
    import librosa
    import numpy as np
    y, sr = librosa.load(path, sr=16000, mono=True)
    if len(y) < sr * 0.3:
        return None, None
    from run.pitch_plan import _f0          # RMVPE (RVC's own extractor): yin/pyin made octave errors per clip
    voiced = _f0(path)
    spec = np.abs(librosa.stft(y, n_fft=1024)) ** 2
    freqs = librosa.fft_frequencies(sr=sr, n_fft=1024)
    total = spec[(freqs >= 80) & (freqs < 4000)].sum()
    low = spec[(freqs >= 80) & (freqs < 300)].sum() / total if total > 0 else None
    return (float(np.median(voiced)) if len(voiced) else None), (float(low) if low is not None else None)


def classify(f0_en, f0_hu, low_en, low_hu) -> tuple[float | None, bool]:
    import math
    semis = 12 * math.log2(f0_hu / f0_en) if f0_en and f0_hu else None
    thin = (semis is not None and semis >= THIN_SEMITONES) and \
           (low_en is not None and low_hu is not None and low_en > 0.02 and low_hu < THIN_LOW_RATIO * low_en)
    return semis, bool(thin)


def work(job):
    clip_id, speaker, en, hu = job
    try:
        f0_en, low_en = measure(en)
        f0_hu, low_hu = measure(hu)
    except Exception:   # unreadable file: no metrics for this clip
        return None
    semis, thin = classify(f0_en, f0_hu, low_en, low_hu)
    fmt = lambda v, d: "" if v is None else f"{v:.{d}f}"
    return (clip_id, speaker, fmt(f0_en, 0), fmt(f0_hu, 0), fmt(semis, 1), fmt(low_en, 3), fmt(low_hu, 3), "1" if thin else "0")


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--jobs", type=int, default=12)
    parser.add_argument("--speaker")
    args = parser.parse_args(argv)
    src = paths.DATA / "out" / "preview" / "src_current"
    jobs = []
    for row in read_rows(paths.STATE / "lines.tsv"):
        if row.get("rule") != "tts" or (args.speaker and row["speaker"] != args.speaker):
            continue
        en = paths.INPUT / row["path"]
        hu = src / row["speaker"] / (relative_clip(row["path"]) + ".wav")
        if en.is_file() and hu.is_file():
            jobs.append((row_key(row), row["speaker"], str(en), str(hu)))
    print(f"clips: {len(jobs)}", flush=True)
    with ProcessPoolExecutor(args.jobs) as pool:
        rows = [r for r in pool.map(work, jobs, chunksize=16) if r]
    target = paths.STATE / "review" / "voice_metrics.tsv"
    if args.speaker and target.is_file():   # one speaker: keep the other speakers' rows
        rows += [tuple(r[h] for h in HEADER) for r in read_rows(target) if r["speaker"] != args.speaker]
    handle, name = tempfile.mkstemp(dir=target.parent, suffix=".tmp")
    with os.fdopen(handle, "w", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream, delimiter="\t", lineterminator="\n")
        writer.writerow(HEADER)
        writer.writerows(sorted(rows))
    os.replace(name, target)
    thin = sum(1 for r in rows if r[7] == "1")
    print(f"done {len(rows)} clips, thin {thin} -> {target}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
