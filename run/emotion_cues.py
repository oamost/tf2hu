"""Acoustic emotion cues per clip: how intense the English original is vs the delivered Hungarian clip.

Writes ``state/review/emotion_cues.tsv`` (CPU, rvc_env for librosa) for the tag review (owner 2026-11-30: the preview is
~65 % of the original's emotion):

* ``en_mmax`` / ``hu_mmax`` - loudest 400 ms (EBU momentary, LUFS) relative to the clip's integrated loudness: a shout
  has a high peak over its body; ``en_lufs`` the integrated loudness of the original;
* ``en_range`` / ``hu_range`` - f0 spread p10..p90 in semitones (a flat delivery has a small range);
* ``en_rate`` / ``hu_rate`` - voiced-frame share (pauses vs dense delivery);
* ``gap`` - intensity of the original minus the Hungarian (range difference + 0.5 x peak difference): > 3 = flatter HU.

    thirdparty/rvc_env/bin/python -m run.emotion_cues [--jobs 8] [--speaker X]
"""
from __future__ import annotations

import argparse
import csv
import os
import re
import subprocess
import sys
import tempfile
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

from common import paths  # noqa: E402
from run.tts_batch import read_rows, relative_clip, row_key  # noqa: E402

HEADER = ("id", "speaker", "en_lufs", "en_mmax", "hu_mmax", "en_range", "hu_range", "en_rate", "hu_rate", "gap")
_M = re.compile(r"\sM:\s*(-?\d+\.\d+)")
_I = re.compile(r"I:\s+(-?\d+\.\d+) LUFS")


def loudness(path: str) -> tuple[float | None, float | None]:
    """(integrated LUFS, loudest momentary LUFS) via ffmpeg ebur128."""
    out = subprocess.run(["ffmpeg", "-hide_banner", "-nostdin", "-v", "verbose", "-i", path, "-af", "ebur128=framelog=verbose",
                          "-f", "null", "-"], capture_output=True, text=True).stderr
    m = [float(x) for x in _M.findall(out) if float(x) > -70]
    i = _I.findall(out)
    return (float(i[-1]) if i else None), (max(m) if m else None)


def pitch(path: str) -> tuple[float | None, float | None]:
    """(f0 p10..p90 range in semitones, voiced share) of the loud frames."""
    import librosa
    import numpy as np
    y, sr = librosa.load(path, sr=16000, mono=True)
    if len(y) < sr * 0.3:
        return None, None
    f0 = librosa.yin(y, fmin=60, fmax=600, sr=sr, frame_length=1024)
    rms = librosa.feature.rms(y=y, frame_length=1024, hop_length=256)[0]
    n = min(len(f0), len(rms))
    loud = rms[:n] > rms.max() * 0.2
    voiced = f0[:n][loud]
    if len(voiced) < 5:
        return None, float(loud.mean())
    lo, hi = np.percentile(voiced, [10, 90])
    return float(12 * np.log2(hi / lo)), float(loud.mean())


def work(job):
    clip_id, speaker, en, hu = job
    try:
        en_i, en_m = loudness(en)
        hu_i, hu_m = loudness(hu)
        en_r, en_v = pitch(en)
        hu_r, hu_v = pitch(hu)
    except Exception:   # unreadable file: no cues for this clip
        return None
    peak_en = en_m - en_i if en_m is not None and en_i is not None else None
    peak_hu = hu_m - hu_i if hu_m is not None and hu_i is not None else None
    gap = None
    if en_r is not None and hu_r is not None and peak_en is not None and peak_hu is not None:
        gap = (en_r - hu_r) + 0.5 * (peak_en - peak_hu)
    f = lambda v, d=1: "" if v is None else f"{v:.{d}f}"
    return (clip_id, speaker, f(en_i), f(peak_en), f(peak_hu), f(en_r), f(hu_r), f(en_v, 2), f(hu_v, 2), f(gap))


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--jobs", type=int, default=8)
    parser.add_argument("--speaker")
    args = parser.parse_args(argv)
    src = paths.DATA / "out" / "preview" / "src_current"
    jobs = []
    for row in read_rows(paths.STATE / "lines.tsv"):
        if row.get("rule") != "tts" or (args.speaker and row["speaker"] != args.speaker):
            continue
        en, hu = paths.INPUT / row["path"], src / row["speaker"] / (relative_clip(row["path"]) + ".wav")
        if en.is_file() and hu.is_file():
            jobs.append((row_key(row), row["speaker"], str(en), str(hu)))
    print(f"clips: {len(jobs)}", flush=True)
    with ProcessPoolExecutor(args.jobs) as pool:
        rows = [r for r in pool.map(work, jobs, chunksize=16) if r]
    target = paths.STATE / "review" / "emotion_cues.tsv"
    handle, name = tempfile.mkstemp(dir=target.parent, suffix=".tmp")
    with os.fdopen(handle, "w", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream, delimiter="\t", lineterminator="\n")
        writer.writerow(HEADER)
        writer.writerows(sorted(rows))
    os.replace(name, target)
    flat = sum(1 for r in rows if r[9] and float(r[9]) > 3)
    print(f"done {len(rows)} clips, flatter HU (gap > 3): {flat} -> {target}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
