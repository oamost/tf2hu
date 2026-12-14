"""Repair round R1, step R1.2: acoustic whisper cues of the English originals (CPU, numpy + ffmpeg).

A whispered line has no voiced excitation: the 60-400 Hz autocorrelation peak is weak in almost every frame and the spectrum is
noise-like (high flatness).  For every clip the table ``state/repair/r1/whisper_cues.tsv`` carries

* ``voiced_ratio``  share of the active frames whose normalised autocorrelation peak (60-400 Hz) is >= 0.45,
* ``flatness``      mean spectral flatness (200-5000 Hz) of the active frames (noise ~ 0.5+, voiced speech < 0.1),
* ``centroid``      mean spectral centroid in Hz,  ``rms_db`` the loudest active frame, ``n_active`` the active frame count,
* ``score``         0..1 whisper likelihood, ``class`` whisper | uncertain | normal | unmeasured.

The thresholds are calibrated on our own originals (see docs/REPAIR-R1.md); the owner confirms the suspicious lines by ear in the
dashboard before a ``[whispering]`` tag is used for them.

    python -m run.repair_whisper [--speaker sniper] [--all-lines] [--jobs 8]
"""

from __future__ import annotations

import argparse
import csv
import subprocess
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np

SR = 16000
FRAME = int(0.032 * SR)
HOP = int(0.010 * SR)
ACTIVE_DB = -30.0                 # a frame is active when within 30 dB of the loudest frame
VOICED_PEAK = 0.45
LAG_MIN, LAG_MAX = SR // 400, SR // 60
WHISPER, UNCERTAIN = 0.40, 0.25   # score thresholds (calibrated on the 1 210 sniper originals: the quiet 'kill whisper' taunts score 0.3-0.5; the owner confirms by ear)
FIELDS = ("id", "speaker", "en", "voiced_ratio", "flatness", "centroid", "rms_db", "n_active", "en_a", "score", "class")


def features(y: np.ndarray, sr: int = SR) -> dict:
    """Voicing, spectral flatness and centroid over the active frames of a mono float signal."""
    y = np.asarray(y, dtype=np.float32)
    n = 1 + max(0, (len(y) - FRAME) // HOP)
    if len(y) < FRAME:
        return {"voiced_ratio": 0.0, "flatness": 0.0, "centroid": 0.0, "rms_db": -120.0, "n_active": 0}
    idx = np.arange(FRAME)[None, :] + HOP * np.arange(n)[:, None]
    frames = y[idx]
    rms = np.sqrt((frames ** 2).mean(axis=1) + 1e-12)
    top = rms.max()
    if top < 1e-4:
        return {"voiced_ratio": 0.0, "flatness": 0.0, "centroid": 0.0, "rms_db": -120.0, "n_active": 0}
    active = rms >= top * 10 ** (ACTIVE_DB / 20)
    frames = frames[active] * np.hanning(FRAME)[None, :].astype(np.float32)
    spec = np.fft.rfft(frames, n=2 * FRAME, axis=1)
    power = np.abs(spec) ** 2
    ac = np.fft.irfft(power, axis=1)[:, :LAG_MAX + 1]
    ac = ac / (ac[:, :1] + 1e-12)
    win = np.hanning(FRAME)
    acw = np.fft.irfft(np.abs(np.fft.rfft(win, n=2 * FRAME)) ** 2)[:LAG_MAX + 1]
    ac = ac / np.maximum(acw / acw[0], 0.2)[None, :]               # undo the decay that the analysis window puts on the autocorrelation
    voiced = ac[:, LAG_MIN:LAG_MAX + 1].max(axis=1) >= VOICED_PEAK
    freqs = np.fft.rfftfreq(2 * FRAME, 1.0 / sr)
    band = (freqs >= 200) & (freqs <= 5000)
    p = power[:, band] + 1e-12
    flat = np.exp(np.log(p).mean(axis=1)) / p.mean(axis=1)
    centroid = (power * freqs[None, :]).sum(axis=1) / (power.sum(axis=1) + 1e-12)
    return {"voiced_ratio": float(voiced.mean()), "flatness": float(flat.mean()), "centroid": float(centroid.mean()),
            "rms_db": float(20 * np.log10(top)), "n_active": int(active.sum())}


def score(f: dict, arousal: float | None = None) -> float | None:
    """0..1 whisper likelihood from the audio: unvoiced frames (35 %), a noise-like spectrum (15 %), a quiet delivery (25 %: whispers sit
    well below the normal speech level of these clips, which peak around -9..-12 dBFS) and, when the audeering model's arousal of the
    original is known (state/review/emotion_meter.tsv), a LOW arousal (25 %).  Without arousal the other three scale up to 1.0."""
    if not f["n_active"]:
        return None
    unvoiced = min(1.0, max(0.0, (0.55 - f["voiced_ratio"]) / 0.40))
    noisy = min(1.0, max(0.0, (f["flatness"] - 0.08) / 0.20))
    quiet = min(1.0, max(0.0, (-12.0 - f["rms_db"]) / 10.0))
    if arousal is None:
        return round((0.35 * unvoiced + 0.15 * noisy + 0.25 * quiet) / 0.75, 3)
    calm = min(1.0, max(0.0, (0.5 - arousal) / 0.3))
    return round(0.35 * unvoiced + 0.15 * noisy + 0.25 * quiet + 0.25 * calm, 3)


def classify(s: float | None) -> str:
    return "unmeasured" if s is None else "whisper" if s >= WHISPER else "uncertain" if s >= UNCERTAIN else "normal"


def decode(path: Path) -> np.ndarray:
    """The audio file as mono float32 at 16 kHz (ffmpeg)."""
    raw = subprocess.run(["ffmpeg", "-hide_banner", "-nostdin", "-v", "error", "-i", str(path), "-ac", "1", "-ar", str(SR), "-f", "f32le", "-"],
                         capture_output=True, check=True).stdout
    return np.frombuffer(raw, dtype=np.float32)


def _measure(job: tuple[str, str, float | None]) -> dict:
    cid, path, arousal = job
    try:
        f = features(decode(Path(path)))
    except Exception as exc:  # a broken file must not stop the table
        return {"id": cid, "error": str(exc)[:80]}
    s = score(f, arousal)
    return {"id": cid, **{k: round(v, 4) if isinstance(v, float) else v for k, v in f.items()}, "en_a": "" if arousal is None else arousal,
            "score": "" if s is None else s, "class": classify(s)}


def main(argv=None) -> int:
    from common import paths
    from run.tts_batch import read_rows, row_key
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--speaker", action="append", default=[])
    ap.add_argument("--all-lines", action="store_true", help="every speech line of the speaker(s), not only the rejected ones (calibration)")
    ap.add_argument("--jobs", type=int, default=6)
    ap.add_argument("--out", type=Path, default=paths.STATE / "repair" / "r1" / "whisper_cues.tsv")
    args = ap.parse_args(argv)

    english = {}
    for name in ("english.tsv", "tf2_phonemes_en.tsv"):
        f = paths.STATE / name
        if f.is_file():
            english.update({r["path"]: r["english"] for r in csv.DictReader(f.open(encoding="utf-8"), delimiter="\t") if r.get("english")})
    wanted = None
    if not args.all_lines:
        wanted = {r["id"] for d in (paths.STATE / "repair" / "r1" / "dossier").glob("*.tsv")
                  for r in csv.DictReader(d.open(encoding="utf-8"), delimiter="\t")}
    arousal = {}
    em = paths.STATE / "review" / "emotion_meter.tsv"
    if em.is_file():
        for r in csv.DictReader(em.open(encoding="utf-8"), delimiter="\t"):
            try:
                arousal[r["id"]] = float(r["en_a"])
            except (KeyError, ValueError):
                pass
    jobs, meta = [], {}
    for r in read_rows(paths.STATE / "lines.tsv"):
        cid = row_key(r)
        if not cid or r.get("rule") != "tts" or r.get("category") != "speech":
            continue
        if args.speaker and r["speaker"] not in args.speaker:
            continue
        if wanted is not None and cid not in wanted:
            continue
        src = paths.INPUT / r["path"]
        if src.is_file():
            jobs.append((cid, str(src), arousal.get(cid)))
            meta[cid] = (r["speaker"], english.get(r["path"], ""))
    with ProcessPoolExecutor(args.jobs) as pool:
        results = list(pool.map(_measure, jobs, chunksize=8))
    args.out.parent.mkdir(parents=True, exist_ok=True)
    rows = [r for r in results if "error" not in r]
    with args.out.open("w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=FIELDS, delimiter="\t", extrasaction="ignore")
        w.writeheader()
        for r in sorted(rows, key=lambda x: x["id"]):
            r["speaker"], r["en"] = meta[r["id"]]
            w.writerow(r)
    by = {}
    for r in rows:
        by[r["class"]] = by.get(r["class"], 0) + 1
    print(f"{len(rows)} clips measured ({len(results) - len(rows)} errors) -> {args.out}; classes: {by}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
