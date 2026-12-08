"""UTMOSv2 MOS ranking for the review candidates (CPU only; a ranker, not a gate).

UTMOSv2 (sarulab-speech, SLT 2024, arXiv 2409.09305) is a naturalness-MOS
predictor.  Published MOS models degrade on non-read, stylized and shouted
speech, which is exactly what a large part of the TF2 corpus is, so the scores
here must be calibrated against our own data and used to *rank* takes only.
Never turn a UTMOSv2 number into a pass/fail gate.

The model runs in ``thirdparty/gate_env`` (torch CPU); the project venv has no
torch.  The checkpoint is declared in ``run.bootstrap`` and read from
``thirdparty/utmosv2/fold0_s42_best_model.pth``.

``take_a``/``take_b``/``take_c`` are the candidate labels A/B/C from
``state/review/candidates.json`` (the installed take is A); the JSON labels map
to the raw ``d3_a15*.wav`` seeds in a per-clip order.

Usage::

    /data/project/tf2hu/thirdparty/gate_env/bin/python -m run.mos_utmos \
        --sample 40 --seed 0 --out /data/project/tf2hu/state/review/mos_utmos.tsv
"""

from __future__ import annotations

import argparse
import csv
import json
import math
import random
import sys
import warnings
from pathlib import Path

from common import paths

SAMPLE_RATE = 16_000
MIN_SECONDS = 0.5
WEIGHT_NAME = "utmosv2_fold0"
WEIGHT_PATH = paths.THIRDPARTY / "utmosv2" / "fold0_s42_best_model.pth"
LABELS = ("A", "B", "C")
ROUND2 = "31"
DEFAULT_ASR = paths.DATA / "state" / "review" / "asr_alt_sample.tsv"
DEFAULT_OUT = paths.DATA / "state" / "review" / "mos_utmos.tsv"


def _average_ranks(values: list[float]) -> list[float]:
    """One-based ranks with ties sharing their average rank."""
    order = sorted(range(len(values)), key=lambda index: values[index])
    ranks = [0.0] * len(values)
    position = 0
    while position < len(order):
        end = position
        while end + 1 < len(order) and values[order[end + 1]] == values[order[position]]:
            end += 1
        rank = (position + end) / 2.0 + 1.0
        for index in range(position, end + 1):
            ranks[order[index]] = rank
        position = end + 1
    return ranks


def rank_correlation(a, b) -> float | None:
    """Spearman rank correlation of two sequences, ignoring ``None`` pairs.

    Implemented with ranks only, so the project venv needs no scipy.  Returns
    ``None`` when fewer than two pairs remain or one side is constant.
    """
    pairs = [(x, y) for x, y in zip(a, b) if x is not None and y is not None]
    if len(pairs) < 2:
        return None
    xs = [pair[0] for pair in pairs]
    ys = [pair[1] for pair in pairs]
    rx = _average_ranks(xs)
    ry = _average_ranks(ys)
    mean_x = sum(rx) / len(rx)
    mean_y = sum(ry) / len(ry)
    numerator = sum((x - mean_x) * (y - mean_y) for x, y in zip(rx, ry))
    dev_x = math.sqrt(sum((x - mean_x) ** 2 for x in rx))
    dev_y = math.sqrt(sum((y - mean_y) ** 2 for y in ry))
    if dev_x == 0.0 or dev_y == 0.0:
        return None
    return numerator / (dev_x * dev_y)


def summarize(scores_by_group) -> dict:
    """``{group: {count, mean, std}}`` over non-``None`` scores (population std)."""
    summary = {}
    for group, scores in scores_by_group.items():
        values = [float(score) for score in scores if score is not None]
        if not values:
            summary[group] = {"count": 0, "mean": None, "std": None}
            continue
        mean = sum(values) / len(values)
        std = math.sqrt(sum((value - mean) ** 2 for value in values) / len(values))
        summary[group] = {"count": len(values), "mean": mean, "std": std}
    return summary


def best_label(scores: dict) -> str:
    """Label with the highest score; ties keep the first (A, B, C) order."""
    available = {label: score for label, score in scores.items() if score is not None}
    if not available:
        return ""
    return max(available, key=available.get)  # type: ignore[arg-type]


def read_audio(path) -> "object":
    """Mono float32 samples at 16 kHz (soundfile decodes wav/mp3/flac)."""
    import numpy as np
    import soundfile as sf
    from scipy.signal import resample_poly

    audio, rate = sf.read(str(path), dtype="float32", always_2d=True)
    mono = audio.mean(axis=1)
    if rate != SAMPLE_RATE:
        divisor = math.gcd(int(rate), SAMPLE_RATE)
        mono = resample_poly(mono, SAMPLE_RATE // divisor, int(rate) // divisor)
    return np.ascontiguousarray(mono, dtype=np.float32)


def utmos_scorer(threads: int = 4):
    """Load UTMOSv2 once on the CPU and return ``scorer(paths) -> list[float|None]``.

    Clips shorter than :data:`MIN_SECONDS` yield ``None`` (the model needs a
    usable frame); everything else is read at 16 kHz and scored one by one.
    """
    import numpy as np
    import torch
    import utmosv2

    torch.set_num_threads(max(1, int(threads)))
    checkpoint = WEIGHT_PATH
    if not checkpoint.is_file():
        from run import bootstrap

        artifact = next(item for item in bootstrap.DECLARED_ARTIFACTS if item.name == WEIGHT_NAME)
        checkpoint = bootstrap.download_artifact(artifact, offline=False)
    model = utmosv2.create_model(pretrained=True, fold=0, checkpoint_path=str(checkpoint), device="cpu")

    def scorer(clip_paths: list) -> list[float | None]:
        scores: list[float | None] = []
        for clip_path in clip_paths:
            audio = read_audio(clip_path)
            if len(audio) / SAMPLE_RATE < MIN_SECONDS:
                scores.append(None)
                continue
            with warnings.catch_warnings():
                # torch.cuda.amp.autocast warns once per call without CUDA; harmless here.
                warnings.simplefilter("ignore", UserWarning)
                prediction = model.predict(data=np.asarray(audio, dtype=np.float32), sr=SAMPLE_RATE,
                                           device="cpu", verbose=False)
            scores.append(float(prediction[0]))
        return scores

    return scorer


def load_lines() -> dict:
    """``clip id -> sound path`` from ``state/lines.tsv`` (rows without an id skipped)."""
    lines = {}
    with (paths.DATA / "state" / "lines.tsv").open(newline="", encoding="utf-8") as stream:
        for row in csv.DictReader(stream, delimiter="\t"):
            clip_id = (row.get("id") or "").strip()
            if clip_id:
                lines[clip_id] = row["path"]
    return lines


def load_asr() -> dict:
    """``clip id -> row`` from the optional ASR sample verdict table."""
    if not DEFAULT_ASR.is_file():
        return {}
    with DEFAULT_ASR.open(newline="", encoding="utf-8") as stream:
        return {row["id"]: row for row in csv.DictReader(stream, delimiter="\t")}


def round2_clips(candidates: dict, lines: dict, sample: int, seed: int) -> list[tuple]:
    """Deterministically pick round-2 clips that have all three raw takes and an EN original."""
    identified = []
    for clip_id in sorted(candidates):
        record = candidates[clip_id]
        if str(record.get("round")) != ROUND2:
            continue
        takes = {take.get("label"): take for take in record.get("takes") or []}
        if not all(label in takes for label in LABELS):
            continue
        candidate_dir = paths.DATA / "state" / "review" / "fix_work" / "cands" / clip_id
        take_paths = [candidate_dir / takes[label]["file"] for label in LABELS]
        if not all(take_path.is_file() for take_path in take_paths):
            continue
        relative = lines.get(clip_id)
        if not relative:
            continue
        original = paths.INPUT / relative
        if not original.is_file():
            continue
        identified.append((clip_id, original, take_paths, record))
    return random.Random(seed).sample(identified, min(sample, len(identified)))


def _format(value) -> str:
    return "" if value is None else f"{value:.4f}"


def run(sample: int, seed: int, out_path: Path) -> int:
    candidates = json.loads((paths.DATA / "state" / "review" / "candidates.json").read_text(encoding="utf-8"))
    lines = load_lines()
    asr = load_asr()
    clips = round2_clips(candidates, lines, sample, seed)
    if not clips:
        print("no eligible round-2 clips found", file=sys.stderr)
        return 1

    scorer = utmos_scorer(threads=4)
    rows = []
    en_scores = []
    take_scores = {"A": [], "B": [], "C": []}
    mos_and_neg_wer = []
    asr_mos: list = []
    asr_neg_wer: list = []
    for clip_id, original, take_paths, record in clips:
        en_mos = scorer([original])[0]
        takes = scorer(take_paths)
        by_label = dict(zip(LABELS, takes))
        row = {"id": clip_id, "en_mos": _format(en_mos),
               "take_a": _format(by_label["A"]), "take_b": _format(by_label["B"]),
               "take_c": _format(by_label["C"]), "best_label": best_label(by_label)}
        verdict = asr.get(clip_id)
        row["whisper_verdict"] = (verdict or {}).get("whisper_verdict", "")
        row["buzz_verdict"] = (verdict or {}).get("buzz_verdict", "")
        rows.append(row)

        en_scores.append(en_mos)
        take_records = {take.get("label"): take for take in record.get("takes") or []}
        for label, score in by_label.items():
            take_scores[label].append(score)
            wer = (take_records.get(label) or {}).get("wer")
            if wer is not None:
                mos_and_neg_wer.append((score, -float(wer)))
        if verdict:
            whisper_wer = verdict.get("whisper_wer")
            try:
                whisper_wer = float(whisper_wer) if whisper_wer not in (None, "") else None
            except ValueError:
                whisper_wer = None
            if whisper_wer is not None:
                asr_mos.append(by_label["A"])
                asr_neg_wer.append(-whisper_wer)

    out_path.parent.mkdir(parents=True, exist_ok=True)
    columns = ["id", "en_mos", "take_a", "take_b", "take_c", "best_label", "whisper_verdict", "buzz_verdict"]
    with out_path.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=columns, delimiter="\t")
        writer.writeheader()
        writer.writerows(rows)

    summary = summarize({"en": en_scores, "A": take_scores["A"], "B": take_scores["B"],
                         "C": take_scores["C"], "hu": sum(take_scores.values(), [])})
    differs = sum(1 for row in rows if row["best_label"] and row["best_label"] != "A")
    take_level = rank_correlation([pair[0] for pair in mos_and_neg_wer],
                                  [pair[1] for pair in mos_and_neg_wer])
    asr_level = rank_correlation(asr_mos, asr_neg_wer)
    lowest = sorted((row for row in rows if row["en_mos"]), key=lambda row: float(row["en_mos"]))[:5]

    print(f"UTMOSv2 MOS ranking (rank-only signal, never an absolute gate)")
    print(f"clips: n={len(rows)} (round {ROUND2}, seed={seed})")
    if summary["en"]["mean"] is not None and summary["hu"]["mean"] is not None:
        gap = summary["en"]["mean"] - summary["hu"]["mean"]
        print(f"EN originals: n={summary['en']['count']} mean={summary['en']['mean']:.4f} "
              f"std={summary['en']['std']:.4f}")
        print(f"raw Hungarian takes: n={summary['hu']['count']} mean={summary['hu']['mean']:.4f} "
              f"std={summary['hu']['std']:.4f}  gap(EN-HU)={gap:+.4f}")
        print("  by take: " + "  ".join(
            f"{label} {summary[label]['mean']:.4f}" for label in LABELS if summary[label]["mean"] is not None))
    print(f"best take differs from A: {differs}/{len(rows)} ({100.0 * differs / len(rows):.1f}%)")
    if take_level is not None:
        print(f"Spearman MOS vs -WER (take level): r={take_level:.4f} (n={len(mos_and_neg_wer)})")
    if asr_level is not None:
        print(f"Spearman take-A MOS vs -whisper WER (asr overlap): r={asr_level:.4f} (n={len(asr_mos)})")
    print("lowest-MOS EN originals (predictor is least reliable here: shouted/stylized lines):")
    for row in lowest:
        print(f"  {row['id']}  {row['en_mos']}")
    print(f"wrote {out_path}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--sample", type=int, default=40, help="number of round-2 clips")
    parser.add_argument("--seed", type=int, default=0, help="sampling seed")
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT, help="output TSV")
    args = parser.parse_args(argv)
    return run(args.sample, args.seed, args.out)


if __name__ == "__main__":
    raise SystemExit(main())
