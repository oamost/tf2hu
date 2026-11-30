"""Closed-loop RVC pitch tuning per speaker (and per human / robot model): convert a fixed trial set, measure, correct.

``run.pitch_plan`` guesses the transpose from original-vs-TTS medians of different clip sets; the model's own pull and the
set mismatch leave residual offsets of several semitones (Heavy -5 st).  This script converts ``--clips`` fixed lines per
voice with the CURRENT models and parameters into a scratch root (the project's converted/ and sidecars are untouched),
measures the per-clip RMVPE median f0 of the converted take against the English original of the SAME line, and moves
``pitch`` by the rounded median offset while it is >= ``--tolerance`` semitones (at most ``--rounds`` corrections).

    thirdparty/rvc_env/bin/python -m run.pitch_tune [--speaker X] [--clips 40] [--rounds 3] [--tolerance 0.75]

Voices: ``<speaker>`` (all lines, or the human lines when ``rvc/models/<speaker>_human|_robot`` exist) and
``<speaker>_robot`` (the MvM robot lines, ``state/rvc_params/<speaker>_robot.json``).  The first change keeps the
old file as ``<voice>.json.pretune``.  Writes ``state/review/pitch_tune.tsv`` and the converted-vs-original offsets to
``state/review/pitch_offsets.json`` (read by run.review_ready).  Needs the GPU (RVC) for the trial conversions.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import os
import shutil
import subprocess
import sys
import tempfile
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

from common import paths  # noqa: E402
from pipeline.rvc_batch import ROBOT_DIRS, split_models  # noqa: E402
from run.pitch_plan import _f0  # noqa: E402
from run.tts_batch import output_path, read_rows, relative_clip, row_key  # noqa: E402

LIMIT = 12


def is_robot(row: dict) -> bool:
    return any(d in "/" + row["path"] for d in ROBOT_DIRS)


def trial_rows(table: list[dict], speaker: str, robot: bool, n: int) -> list[dict]:
    """``n`` speech lines of one voice with an English original and a TTS take, spread by a stable hash."""
    rows = [r for r in table if r["speaker"] == speaker and r.get("rule") == "tts" and is_robot(r) == robot
            and (paths.INPUT / r["path"]).is_file() and output_path(speaker, r["path"]).is_file()]
    rows.sort(key=lambda r: hashlib.sha1(row_key(r).encode()).hexdigest())
    return rows[:n]


def offset(pool, pairs: list[tuple[str, str]]) -> tuple[float | None, int]:
    """Median over clips of 12*log2(f0_original / f0_converted) (per-clip median f0), and the clip count used."""
    import numpy as np
    files = [f for pair in pairs for f in pair]
    f0 = dict(zip(files, pool.map(_f0, files)))
    deltas = []
    for en, conv in pairs:
        a, b = f0[en], f0[conv]
        if len(a) >= 10 and len(b) >= 10:
            deltas.append(12 * math.log2(float(np.median(a)) / float(np.median(b))))
    return (float(np.median(deltas)) if deltas else None), len(deltas)


def convert(speaker: str, rows: list[dict], header: list[str], scratch: Path) -> Path:
    shutil.rmtree(scratch, ignore_errors=True)
    (scratch / "state").mkdir(parents=True)
    table = scratch / "lines.tsv"
    with table.open("w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=header, delimiter="\t", lineterminator="\n")
        w.writeheader()
        w.writerows(rows)
    out = scratch / "converted"
    cmd = [sys.executable, "-m", "pipeline.rvc_batch", "--speaker", speaker, "--lines", str(table),
           "--out-root", str(out), "--state-root", str(scratch / "state")]
    rc = subprocess.run(cmd, cwd=REPO, check=False).returncode
    if rc != 0:
        rc = subprocess.run(cmd + ["--chunk-size", "2"], cwd=REPO, check=False).returncode
    if rc != 0:
        raise SystemExit(f"pitch_tune: trial conversion of {speaker} failed (rc={rc})")
    return out


def set_pitch(voice: str, pitch: int) -> None:
    f = paths.STATE / "rvc_params" / f"{voice}.json"
    params = json.loads(f.read_text(encoding="utf-8"))
    keep = f.with_suffix(".json.pretune")
    if not keep.exists():
        shutil.copy2(f, keep)
    params["pitch"] = pitch
    tmp = f.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(params, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, f)


def get_pitch(voice: str) -> int:
    f = paths.STATE / "rvc_params" / f"{voice}.json"
    return int(json.loads(f.read_text(encoding="utf-8")).get("pitch", 0)) if f.is_file() else 0


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--speaker", action="append")
    parser.add_argument("--clips", type=int, default=40)
    parser.add_argument("--rounds", type=int, default=3)
    parser.add_argument("--tolerance", type=float, default=0.75)
    parser.add_argument("--jobs", type=int, default=6)
    args = parser.parse_args(argv)
    table = read_rows(paths.STATE / "lines.tsv")
    header = list(table[0].keys())
    speakers = args.speaker or sorted({r["speaker"] for r in table if r.get("rule") == "tts"})
    scratch_root = Path(paths.TMP) / "pitch_tune"
    results = []
    with ProcessPoolExecutor(args.jobs) as pool:
        for spk in speakers:
            split = split_models(paths.RVC_MODELS, spk)
            voices = {spk: trial_rows(table, spk, False, args.clips)} if split else \
                {spk: [r for r in table if r["speaker"] == spk and r.get("rule") == "tts"
                       and (paths.INPUT / r["path"]).is_file() and output_path(spk, r["path"]).is_file()]}
            if not split:   # one model for every line of the speaker
                voices[spk].sort(key=lambda r: hashlib.sha1(row_key(r).encode()).hexdigest())
                voices[spk] = voices[spk][:args.clips]
            if split and (paths.STATE / "rvc_params" / f"{spk}_robot.json").is_file():
                voices[f"{spk}_robot"] = trial_rows(table, spk, True, args.clips)
            voices = {v: rows for v, rows in voices.items() if rows}
            history = {v: [] for v in voices}
            final = {}
            for rnd in range(args.rounds + 1):
                rows = [r for rs in voices.values() for r in rs]
                out = convert(spk, rows, header, scratch_root / spk)
                changed = False
                for voice, vrows in voices.items():
                    pairs = [(str(paths.INPUT / r["path"]), str(out / spk / (relative_clip(r["path"]) + ".wav"))) for r in vrows]
                    pairs = [p for p in pairs if Path(p[1]).is_file()]
                    off, n = offset(pool, pairs)
                    now = get_pitch(voice)
                    history[voice].append((now, off))
                    final[voice] = (now, off, n)
                    print(f"{voice:18s} round {rnd}: pitch {now:+d}  converted vs original {off if off is not None else float('nan'):+5.2f} st"
                          f"  ({n} clips)", flush=True)
                    if off is None or abs(off) < args.tolerance or rnd == args.rounds:
                        continue
                    new = max(-LIMIT, min(LIMIT, now + int(round(off))))
                    if new != now and all(p != new for p, _ in history[voice]):   # never oscillate back to a tried value
                        set_pitch(voice, new)
                        changed = True
                if not changed:
                    break
            shutil.rmtree(scratch_root / spk, ignore_errors=True)
            for voice, (pitch, off, n) in final.items():
                results.append((voice, pitch, off, n, " ".join(f"{p:+d}:{o:+.2f}" for p, o in history[voice] if o is not None)))
    review = paths.STATE / "review"
    handle, name = tempfile.mkstemp(dir=review, suffix=".tmp")
    with os.fdopen(handle, "w", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh, delimiter="\t", lineterminator="\n")
        w.writerow(("voice", "pitch", "offset_st", "clips", "history"))
        w.writerows((v, p, "" if o is None else f"{o:.2f}", n, h) for v, p, o, n, h in results)
    os.replace(name, review / "pitch_tune.tsv")
    offsets_file = review / "pitch_offsets.json"
    offsets = json.loads(offsets_file.read_text(encoding="utf-8")) if offsets_file.is_file() else {}
    offsets.update({v: round(-o, 1) for v, _p, o, _n, _h in results if o is not None})   # converted minus original
    offsets["_note"] = "converted-vs-original median f0 (RMVPE, same lines; run.pitch_tune)"
    offsets_file.write_text(json.dumps(offsets, ensure_ascii=False, indent=1), encoding="utf-8")
    bad = [v for v, _p, o, _n, _h in results if o is None or abs(o) > 1.5]
    print("pitch_tune: " + ("all voices within 1.5 st" if not bad else f"STILL OFF > 1.5 st: {', '.join(bad)}"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
