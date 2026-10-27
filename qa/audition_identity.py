"""Measure audition voice identity against staged, held-out speaker recordings.

Scores are ECAPA cosine similarities, not probabilities or acceptance verdicts.
The split-half ceiling uses only holdout clips, never the RVC training set.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
from pathlib import Path
import statistics
import subprocess

from qa.identity_check import calibrate, centroid, embed_audio, score


REPO = Path(__file__).resolve().parents[1]
HOLDOUT_ROOT = REPO / "bin/staging/rvc/dataset"
AUDIO_SUFFIXES = {".wav", ".mp3", ".flac", ".ogg"}


def _checked_embedding(path: Path, embedder):
    if not path.is_file():
        raise FileNotFoundError(f"missing audio file: {path}")
    probe = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration",
         "-of", "default=noprint_wrappers=1:nokey=1", str(path)],
        capture_output=True, text=True, check=False,
    )
    if probe.returncode:
        raise ValueError(f"unreadable audio file: {path}")
    try:
        duration = float(probe.stdout.strip())
    except ValueError as exc:
        raise ValueError(f"unreadable audio duration: {path}") from exc
    if not math.isfinite(duration):
        raise ValueError(f"unreadable audio duration: {path}")
    if duration < 0.5:
        raise ValueError(f"clip shorter than 0.5s: {path}")
    return embedder(path)


def leave_one_out_ceiling(vectors) -> float | None:
    """Mean similarity of each reference clip to the centroid of the others.

    ``qa.identity_check.calibrate`` measures the mean clip-to-clip cosine across
    two halves. A take, by contrast, is scored against a centroid of *all* the
    references, and averaging suppresses variance, so a centroid score is
    systematically higher than a pairwise mean. That makes the split-half value
    an unfair bar for a take: measured on Medic's held-out clips, genuine
    same-voice takes reached 1.2-2.1x the split-half value. Holding one clip out
    at a time reproduces the construction used for the takes, so a genuine take
    of the same voice lands near 1.0x this value.
    """
    paths = sorted(vectors, key=str)
    if len(paths) < 2:
        return None
    values = []
    for path in paths:
        others = [other for other in paths if other != path]
        center = centroid(others, embedder=vectors.__getitem__)
        values.append(score(center, path, embedder=lambda _: vectors[path]))
    return statistics.fmean(values)


def score_takes(takes, references, *, embedder=None):
    """Return a deterministic JSON-ready document for take rows and reference paths.

    Each take has speaker, line_id, path, and optional model_sha256/voice_donor.
    references maps speaker to an iterable of held-out audio paths. Item errors
    leave scores null; fewer than two usable references leaves the speaker unscorable.
    """
    active = embedder or embed_audio
    ordered = sorted(takes, key=lambda row: (row["speaker"], row["line_id"], str(row["path"])))
    speakers = {}
    results = []
    for speaker in sorted({row["speaker"] for row in ordered}):
        rows = [row for row in ordered if row["speaker"] == speaker]
        report = {"model_sha256": rows[0].get("model_sha256", ""),
                  "donor": rows[0].get("voice_donor", ""),
                  "ceiling": None, "ceiling_leave_one_out": None,
                  "median": None, "min": None, "n": 0,
                  "reference_errors": []}
        speakers[speaker] = report
        vectors = {}
        for path in sorted((Path(p) for p in references.get(speaker, ())), key=str):
            try:
                vectors[path] = _checked_embedding(path, active)
            except (OSError, ValueError, subprocess.SubprocessError, RuntimeError) as exc:
                report["reference_errors"].append({"path": str(path), "error": str(exc)})

        center = None
        if len(vectors) < 2:
            report["error"] = "fewer than 2 usable holdout reference clips"
        else:
            try:
                center = centroid(vectors, embedder=vectors.__getitem__)
                report["ceiling"] = calibrate(vectors, embedder=vectors.__getitem__)
                if not math.isfinite(report["ceiling"]):
                    raise ValueError("non-finite calibration ceiling")
                loo = leave_one_out_ceiling(vectors)
                if loo is not None and not math.isfinite(loo):
                    raise ValueError("non-finite leave-one-out ceiling")
                report["ceiling_leave_one_out"] = loo
            except (ValueError, RuntimeError) as exc:
                report["error"] = f"reference embedding error: {exc}"
                report["ceiling"] = None
                report["ceiling_leave_one_out"] = None
                center = None

        # Takes are scored against a centroid, so the like-for-like bar is the
        # leave-one-out ceiling, not the clip-to-clip split-half value.
        bar = report["ceiling_leave_one_out"]
        measured = []
        for row in rows:
            path = Path(row["path"])
            item = {"line_id": row["line_id"], "speaker": speaker, "score": None,
                    "model_sha256": row.get("model_sha256", ""),
                    "audio_sha256": None,
                    "ceiling": bar, "ratio_to_ceiling": None}
            try:
                item["audio_sha256"] = hashlib.sha256(path.read_bytes()).hexdigest()
                vector = _checked_embedding(path, active)
                if center is None:
                    item["error"] = report["error"]
                else:
                    value = score(center, path, embedder=lambda _: vector)
                    if not math.isfinite(value):
                        raise ValueError("non-finite identity score")
                    item["score"] = value
                    if bar is not None and bar > 0:
                        item["ratio_to_ceiling"] = value / bar
                    measured.append(value)
            except (OSError, ValueError, subprocess.SubprocessError, RuntimeError) as exc:
                item["error"] = str(exc)
            results.append(item)
        report["n"] = len(measured)
        if measured:
            report["median"] = statistics.median(measured)
            report["min"] = min(measured)
    return {"schema": 1, "speakers": speakers, "takes": results}


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)
    rows = []
    with (args.root / "audition.tsv").open(encoding="utf-8", newline="") as stream:
        for row in csv.DictReader(stream, delimiter="\t"):
            # The mirrored rel_path is authoritative; the sidecar's take path
            # can depend on the rendering process's working directory.
            rows.append({"speaker": row["speaker"], "line_id": row["line_id"],
                         "path": args.root / "output/sound/vo" / row["rel_path"],
                         "model_sha256": row["model_sha256"],
                         "voice_donor": row["voice_donor"]})
    references = {
        speaker: sorted(path for path in (HOLDOUT_ROOT / speaker / "holdout").glob("*")
                        if path.suffix.lower() in AUDIO_SUFFIXES)
        for speaker in {row["speaker"] for row in rows}
    }
    document = score_takes(rows, references)
    args.out.write_text(json.dumps(document, sort_keys=True, indent=2, allow_nan=False)
                        + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
