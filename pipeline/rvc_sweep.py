"""Per-speaker RVC parameter sweep on the TTS clips (README IV.3).

    python -m pipeline.rvc_sweep --speaker heavy [--clips 40] [--keep-temp]

Run it with ``thirdparty/rvc_env/bin/python`` on a free GPU (< 8000 MiB used).

1. Pick N clips deterministically: speech/tts rows of the speaker whose TTS take is
   2..8 s long and ASR-clean in ``state/tts_verify/<speaker>.tsv`` (newest row of an
   id decides; without that table every clip is eligible), lowest ``sha256(id)`` first.
2. Estimate ``pitch`` (integer semitones, clamped to -4..4) from the median f0 of the
   speaker's original clips against the median f0 of the picked TTS clips.
3. Convert the clips with every grid point (index_rate {0.5, 0.75} x protect
   {0.2, 0.33} x rms_mix_rate {0.25, 0.75}, rmvpe, filter radius 3, the estimated
   pitch) through ``rvc_batch`` into a temporary root under ``paths.TMP``.
4. Score every point with the gate metrics of ``pipeline.rvc_gate`` and rank by
   (share of clips whose gate verdict is ok, mean sim_z - 2 * mean WER).
5. Write the winner to ``state/rvc_params/<speaker>.json`` (the previous file is kept
   as ``<speaker>.json.prev``) and the full table to ``state/rvc_sweep/<speaker>.tsv``.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import itertools
import json
import math
import os
import shutil
import sys
from pathlib import Path

import numpy as np

from common import paths
from pipeline import rvc_batch, rvc_gate
from run import tts_verify

SLUG = rvc_gate.SLUG
GRID = {"index_rate": (0.5, 0.75), "protect": (0.2, 0.33), "rms_mix_rate": (0.25, 0.75)}
DEFAULT_CLIPS = 40
CLIP_SECONDS = (2.0, 8.0)
PITCH_LIMIT = 4
REFERENCE_CLIPS = 40
WER_WEIGHT = 2.0
TABLE_COLUMNS = ("rank", "point", "index_rate", "protect", "rms_mix_rate", "pitch",
                 "clips", "converted", "ok_share", "mean_sim_z", "mean_wer", "key")


# ---------------------------------------------------------------------------
# Pure logic
# ---------------------------------------------------------------------------

def grid_points(pitch: int = 0) -> list[dict]:
    """The 8 grid points in a fixed order (index_rate, protect, rms_mix_rate)."""
    names = list(GRID)
    return [dict(zip(names, values), pitch=pitch, f0_method="rmvpe")
            for values in itertools.product(*(GRID[name] for name in names))]


def estimate_pitch(target_f0s, source_f0s) -> int:
    """Semitones to shift the TTS voice towards the original voice, clamped to +-4.

    ``target_f0s`` are f0 arrays of the original clips, ``source_f0s`` those of the
    TTS clips; the voiced frames of each group are pooled and their medians compared.
    """
    def median(arrays):
        voiced = [np.asarray(a, dtype=float).reshape(-1) for a in arrays]
        voiced = np.concatenate(voiced) if voiced else np.zeros(0)
        voiced = voiced[np.isfinite(voiced) & (voiced > 0)]
        return float(np.median(voiced)) if len(voiced) else None

    target, source = median(target_f0s), median(source_f0s)
    if not target or not source:
        return 0
    semitones = int(round(12.0 * math.log2(target / source)))
    return max(-PITCH_LIMIT, min(PITCH_LIMIT, semitones))


def pick_clips(candidates, count: int = DEFAULT_CLIPS):
    """The ``count`` candidates (``(id, ...)`` tuples) with the lowest sha256(id)."""
    ordered = sorted(candidates, key=lambda c: hashlib.sha256(c[0].encode("utf-8")).hexdigest())
    return ordered[:count]


def summarise_point(results, clip_count: int) -> dict:
    """Aggregates of one grid point; clips that were not converted count as failures."""
    ok = sum(row["verdict"] == rvc_gate.OK for row in results)
    mean_z = rvc_gate.mean_of(row["sim_z"] for row in results)
    mean_wer = rvc_gate.mean_of(row["plain_wer"] for row in results)
    ok_share = ok / clip_count if clip_count else 0.0
    key = (ok_share, (mean_z if mean_z is not None else -1e9) - WER_WEIGHT * (mean_wer or 0.0))
    return {"clips": clip_count, "converted": len(results), "ok_share": ok_share,
            "mean_sim_z": mean_z, "mean_wer": mean_wer, "key": key}


def rank_points(points) -> list[dict]:
    """Best first by ``key``; ties keep the grid order (stable sort)."""
    return sorted(points, key=lambda point: point["key"], reverse=True)


def params_document(point: dict) -> dict:
    """The winner as a ``state/rvc_params`` JSON (only fields ``rvc_batch`` accepts)."""
    return {"pitch": int(point["pitch"]), "f0_method": point.get("f0_method", "rmvpe"),
            "index_rate": point["index_rate"], "protect": point["protect"],
            "rms_mix_rate": point["rms_mix_rate"]}


def write_params(path: Path, point: dict) -> Path | None:
    """Write the winner; returns the path of the kept previous file (or None)."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    previous = None
    if path.is_file():
        previous = path.with_suffix(path.suffix + ".prev")
        shutil.copy2(path, previous)
    staging = path.with_suffix(path.suffix + ".tmp")
    staging.write_text(json.dumps(params_document(point), indent=2) + "\n", encoding="utf-8")
    os.replace(staging, path)
    return previous


def write_table(path: Path, ranked) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    staging = path.with_suffix(path.suffix + ".tmp")
    with staging.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream, delimiter="\t", lineterminator="\n")
        writer.writerow(TABLE_COLUMNS)
        for rank, point in enumerate(ranked, 1):
            writer.writerow([rank, point["point"], point["index_rate"], point["protect"],
                             point["rms_mix_rate"], point["pitch"], point["clips"],
                             point["converted"], f"{point['ok_share']:.4f}",
                             rvc_gate._fmt(point["mean_sim_z"]),
                             rvc_gate._fmt(point["mean_wer"]),
                             f"{point['key'][0]:.4f}/{point['key'][1]:.4f}"])
    os.replace(staging, path)


# ---------------------------------------------------------------------------
# Selection
# ---------------------------------------------------------------------------

def asr_clean_ids(speaker: str, state: Path) -> set | None:
    """Ids whose newest ``tts_verify`` row is ok; None when there is no table."""
    table = Path(state) / "tts_verify" / f"{speaker}.tsv"
    if not table.is_file():
        return None
    newest = {}
    with table.open(encoding="utf-8", newline="") as stream:
        for row in csv.DictReader(stream, delimiter="\t"):
            newest[row["id"]] = row.get("verdict")
    return {row_id for row_id, verdict in newest.items() if verdict == "ok"}


def candidate_clips(table, speaker: str, *, tts_root, clean, duration_fn,
                    low: float = CLIP_SECONDS[0], high: float = CLIP_SECONDS[1]):
    """``(id, row, wav)`` of speech/tts rows with an existing take of 2..8 s."""
    found = []
    clips, _missing = rvc_batch.select_clips(table, speaker, tts_root=tts_root)
    by_id = {}
    for row in table:
        by_id.setdefault((row.get("id") or "").strip(), row)
    for clip in clips:
        row = by_id.get(clip.row_id, {})
        if (row.get("category") or "speech").strip() != "speech":
            continue
        if clean is not None and clip.row_id not in clean:
            continue
        if low <= duration_fn(clip.source) <= high:
            found.append((clip.row_id, row, clip.source))
    return found


def reference_f0s(table, speaker: str, *, input_root, f0_fn, count: int = REFERENCE_CLIPS):
    """f0 arrays of up to ``count`` original speech clips of the speaker (sha order)."""
    base = Path(input_root) if input_root is not None else Path(paths.INPUT)
    rows = []
    for row in table:
        if (row.get("speaker") or "").strip() != speaker:
            continue
        if (row.get("category") or "").strip() != "speech" or not row.get("id"):
            continue
        path = base / row["path"]
        if path.is_file():
            rows.append((row["id"], path))
    return [f0_fn(path) for _id, path in pick_clips(rows, count)]


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

def run(*, speaker: str, clips: int = DEFAULT_CLIPS, lines=None, state_root=None,
        tts_root=None, input_root=None, tmp_root=None, model_root=None,
        keep_temp: bool = False, calibration=None, convert=None, converter=None,
        transcribe=None, sim_scorer=None, p5_provider=None, f0_fn=None,
        duration_fn=None, rms_fn=None, gpu_sampler=None) -> int:
    if not SLUG.match(speaker or ""):
        raise ValueError("speaker must be a lowercase slug")
    if clips < 1:
        raise ValueError("clips must be positive")
    state = Path(state_root) if state_root is not None else Path(paths.STATE)
    source_table = Path(lines) if lines is not None else state / "lines.tsv"
    if not source_table.is_file():
        raise FileNotFoundError(f"lines table not found: {source_table}")
    table = rvc_batch._read_table(source_table)
    f0_fn = f0_fn or rvc_gate.pyin_f0
    duration_fn = duration_fn or rvc_gate.audio_duration
    rms_fn = rms_fn or rvc_gate.envelope_correlation

    clean = asr_clean_ids(speaker, state)
    candidates = candidate_clips(table, speaker, tts_root=tts_root, clean=clean,
                                 duration_fn=duration_fn)
    chosen = pick_clips(candidates, clips)
    print(f"speaker={speaker} candidates={len(candidates)} chosen={len(chosen)} "
          f"asr_filter={'on' if clean is not None else 'off (no tts_verify table)'}")
    if not chosen:
        print("nothing to sweep: no eligible clips")
        return 2
    if convert is None:
        used = rvc_gate.gpu_busy(sampler=gpu_sampler)
        if used is not None:
            print(f"GPU busy, real run not done ({used} MiB used, limit {rvc_gate.GPU_LIMIT_MIB} MiB)")
            return 3

    tmp = (Path(tmp_root) if tmp_root is not None else Path(paths.TMP)) / "rvc_sweep" / speaker
    shutil.rmtree(tmp, ignore_errors=True)
    tmp.mkdir(parents=True)
    try:
        subset = [row for _id, row, _wav in chosen]
        header = list(table[0].keys())
        subset_table = tmp / "lines.tsv"
        with subset_table.open("w", encoding="utf-8", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=header, delimiter="\t",
                                    lineterminator="\n", extrasaction="ignore")
            writer.writeheader()
            writer.writerows(subset)

        pitch = estimate_pitch(
            reference_f0s(table, speaker, input_root=input_root, f0_fn=f0_fn),
            [f0_fn(wav) for _id, _row, wav in chosen])
        print(f"pitch estimate: {pitch:+d} semitones")

        provider = p5_provider or (lambda name: rvc_gate.percentile_subprocess(
            name, calibration=calibration))
        p5 = provider(speaker)["p5"]
        scorer = sim_scorer or (lambda name, files: rvc_gate.sim_subprocess(
            name, files, calibration=calibration))
        engine = transcribe or tts_verify.whisper_transcriber()
        do_convert = convert or rvc_batch.run

        points = []
        for number, grid in enumerate(grid_points(pitch)):
            point_dir = tmp / f"point{number}"
            params_file = tmp / f"point{number}.json"
            params_file.write_text(json.dumps(params_document(grid)), encoding="utf-8")
            code = do_convert(speaker=speaker, lines=subset_table,
                              params_file=params_file, out_root=point_dir,
                              tts_root=tts_root, input_root=input_root,
                              state_root=tmp / f"state{number}", tmp_root=tmp,
                              model_root=model_root, converter=converter)
            items, _unconverted, _missing = rvc_gate.build_items(
                subset, speaker, tts_root=tts_root, input_root=input_root,
                converted_root=point_dir)
            sim = scorer(speaker, [item.target for item in items])
            texts = engine([item.target for item in items]) if items else []
            hyps = {item.row_id: text for item, text in zip(items, texts)}
            results = rvc_gate.score_items(items, sim=sim, p5=p5, hyps=hyps, f0_fn=f0_fn,
                                           duration_fn=duration_fn, rms_fn=rms_fn)
            summary = summarise_point(results, len(chosen))
            summary.update(grid, point=number)
            points.append(summary)
            print(f"point {number} index_rate={grid['index_rate']} protect={grid['protect']} "
                  f"rms_mix_rate={grid['rms_mix_rate']}: converted={summary['converted']}/"
                  f"{len(chosen)} ok_share={summary['ok_share']:.3f} "
                  f"mean_z={rvc_gate._fmt(summary['mean_sim_z'], 3) or 'n/a'} (rc={code})")
            shutil.rmtree(point_dir, ignore_errors=True)
    finally:
        if not keep_temp:
            shutil.rmtree(tmp, ignore_errors=True)

    ranked = rank_points(points)
    write_table(state / "rvc_sweep" / f"{speaker}.tsv", ranked)
    # a point whose conversion mostly failed (CUDA OOM, crashed RVC call) must never win: its 0 ok_share would tie with real results
    complete = [p for p in ranked if p["converted"] >= 0.9 * len(chosen)]
    if not complete:
        print(f"sweep FAILED: no grid point converted >= 90 % of the {len(chosen)} clips (CUDA OOM?); "
              f"state/rvc_params/{speaker}.json is NOT written")
        return 3
    winner = complete[0]
    previous = write_params(state / "rvc_params" / f"{speaker}.json", winner)
    # the file must be loadable by the batch converter
    rvc_batch.load_params(speaker, params_root=state / "rvc_params")
    print(f"winner: point {winner['point']} index_rate={winner['index_rate']} "
          f"protect={winner['protect']} rms_mix_rate={winner['rms_mix_rate']} "
          f"pitch={winner['pitch']:+d} ok_share={winner['ok_share']:.3f}"
          + (f" (previous kept as {previous.name})" if previous else ""))
    return 0


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--speaker", required=True, help="speaker slug")
    parser.add_argument("--clips", type=int, default=DEFAULT_CLIPS,
                        help=f"clips per grid point (default {DEFAULT_CLIPS})")
    parser.add_argument("--lines", type=Path, default=None,
                        help="lines table (default: state/lines.tsv)")
    parser.add_argument("--keep-temp", action="store_true",
                        help="keep the temporary conversion root")
    parser.add_argument("--calibration", type=Path, default=None)
    args = parser.parse_args(argv)
    if not SLUG.match(args.speaker):
        parser.error("speaker must be a lowercase slug")
    if args.clips < 1:
        parser.error("--clips must be positive")
    if args.lines is not None and not args.lines.is_file():
        parser.error(f"lines table not found: {args.lines}")
    return run(speaker=args.speaker, clips=args.clips, lines=args.lines,
               keep_temp=args.keep_temp, calibration=args.calibration)


if __name__ == "__main__":
    sys.exit(main())
