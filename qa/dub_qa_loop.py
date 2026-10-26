"""Per-line dubbing QA, file-inventory coverage, and retake feedback.

Coverage proves file availability and mapping disposition, not final subjective
or automated QA acceptance.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import time

from mapping import path_map as tf2_path_map
from qa import audio_qa


def _entries(path_map=None):
    return list(tf2_path_map.build_path_map() if path_map is None else path_map)


def _get(entry, name, default=None):
    return getattr(entry, name, default) if not isinstance(entry, dict) else entry.get(name, default)


def _identity(entry):
    return {"line_id": _get(entry, "line_id", ""), "rel_path": str(_get(entry, "rel_path", "")),
            "speaker": str(_get(entry, "speaker", ""))}


def _usable_regular_output(path: Path) -> bool:
    try:
        info = path.lstat()
    except OSError:
        return False
    return info.st_size > 0 and path.is_file() and not path.is_symlink()


def _classify(entry, *, now: float, grace_seconds: float) -> str:
    verdict = _get(entry, "verdict")
    if verdict == "drop":
        return "dropped"
    if verdict not in {"translate", "carry"}:
        return "pending"
    path = Path(_get(entry, "output_path"))
    try:
        info = path.lstat()
    except OSError:
        return "pending"
    if not (info.st_size > 0 and path.is_file() and not path.is_symlink()):
        return "pending"
    if now - info.st_mtime < grace_seconds:
        return "pending"
    return "carried" if verdict == "carry" else "synthesized"


def scan_outputs(path_map=None, *, grace_seconds: float = 120.0,
                 now: float | None = None) -> dict:
    entries = _entries(path_map)
    current = time.time() if now is None else now
    dropped = sum(_get(entry, "verdict") == "drop" for entry in entries)
    result = {"total": len(entries) - dropped, "dropped": dropped,
              "carried": 0, "synthesized": 0, "pending": 0,
              "by_speaker": {}}
    for entry in entries:
        category = _classify(entry, now=current, grace_seconds=grace_seconds)
        if category == "dropped":
            continue
        result[category] += 1
        counts = result["by_speaker"].setdefault(str(_get(entry, "speaker", "")),
                                                {"total": 0, "carried": 0, "synthesized": 0, "pending": 0})
        counts["total"] += 1
        counts[category] += 1
    return result


def _score_one(entry, runner):
    metrics = audio_qa.inspect_audio_file(
        _get(entry, "output_path"), target_seconds=_get(entry, "seconds"),
        expected_container=_get(entry, "container"), reference_audio_path=_get(entry, "input_path"),
        runner=runner)
    scored = audio_qa.score_take(metrics)
    return metrics, scored


def score_corpus(path_map=None, *, speakers=None, limit=None, runner=subprocess.run,
                 grace_seconds: float = 120.0) -> dict:
    selected = set(speakers) if speakers is not None else None
    current = time.time()
    entries = [entry for entry in _entries(path_map)
               if _classify(entry, now=current, grace_seconds=grace_seconds) == "synthesized"
               and (selected is None or _get(entry, "speaker") in selected)]
    entries.sort(key=lambda entry: (str(_get(entry, "speaker", "")), str(_get(entry, "rel_path", ""))))
    if limit is not None:
        entries = entries[:max(0, limit)]
    report = {"scanned": 0, "pass": 0, "review": 0, "fail": 0, "mean_score": 0.0,
              "by_speaker": {}, "failures": [], "results": []}
    score_values = []
    for entry in entries:
        identity = _identity(entry)
        try:
            metrics, scored = _score_one(entry, runner)
        except Exception as error:  # one damaged file must not stop the corpus
            metrics = {"error": str(error), "readable": False}
            scored = {"score": 0.0, "verdict": "fail", "failures": [str(error)], "warnings": []}
        verdict = scored["verdict"]
        score = scored["score"]
        issues = list(scored.get("failures", [])) + list(scored.get("warnings", []))
        if metrics.get("error") and metrics["error"] not in issues:
            issues.append(metrics["error"])
        result = {**identity, "verdict": verdict, "score": score, "issues": issues,
                  "metrics": metrics, "failures": list(scored.get("failures", [])),
                  "warnings": list(scored.get("warnings", []))}
        report["results"].append(result)
        report["scanned"] += 1
        report[verdict] += 1
        score_values.append(score)
        speaker = report["by_speaker"].setdefault(identity["speaker"],
                   {"scanned": 0, "pass": 0, "review": 0, "fail": 0, "mean_score": 0.0})
        speaker["scanned"] += 1
        speaker[verdict] += 1
        speaker.setdefault("_scores", []).append(score)
        if verdict != "pass" and len(report["failures"]) < 200:
            report["failures"].append(result)
    report["mean_score"] = round(sum(score_values) / len(score_values), 2) if score_values else 0.0
    for speaker in report["by_speaker"].values():
        scores = speaker.pop("_scores")
        speaker["mean_score"] = round(sum(scores) / len(scores), 2) if scores else 0.0
    return report


def build_retake_manifest(score_report) -> list[dict]:
    rows = []
    for result in score_report.get("results", score_report.get("failures", [])):
        if result.get("verdict") not in {"fail", "review"}:
            continue
        issues = result.get("issues", [])
        verdict_info = {"verdict": result["verdict"], "metrics": result.get("metrics", {}),
                        "failures": result.get("failures", []),
                        "warnings": result.get("warnings", [])}
        rows.append({"line_id": result.get("line_id", ""), "rel_path": result.get("rel_path", ""),
                     "speaker": result.get("speaker", ""), "verdict": result["verdict"],
                     "score": result.get("score", 0.0), "issues": issues,
                     "adjustments": audio_qa.recommend_adjustments(verdict_info)})
    return sorted(rows, key=lambda row: (row["speaker"], row["rel_path"]))


def write_retake_tsv(rows, path) -> None:
    destination = Path(path)
    staging = destination.with_name(destination.name + ".staging")
    destination.parent.mkdir(parents=True, exist_ok=True)
    fields = ["line_id", "rel_path", "speaker", "verdict", "score", "issues", "adjustments"]
    try:
        with staging.open("w", encoding="utf-8", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=fields, delimiter="\t", lineterminator="\n")
            writer.writeheader()
            for row in rows:
                writer.writerow({**row,
                    "issues": json.dumps(row.get("issues", []), ensure_ascii=False, separators=(",", ":")),
                    "adjustments": json.dumps(row.get("adjustments", {}), ensure_ascii=False,
                                               separators=(",", ":"))})
        os.replace(staging, destination)
    finally:
        try:
            staging.unlink()
        except FileNotFoundError:
            pass


def load_retake_tsv(path) -> list[dict]:
    with Path(path).open(encoding="utf-8", newline="") as handle:
        rows = []
        for row in csv.DictReader(handle, delimiter="\t"):
            rows.append({"line_id": row["line_id"], "rel_path": row["rel_path"],
                         "speaker": row["speaker"], "verdict": row["verdict"],
                         "score": float(row["score"]), "issues": json.loads(row["issues"]),
                         "adjustments": json.loads(row["adjustments"])})
        return rows


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def coverage_proof(path_map=None, *, grace_seconds: float = 120.0) -> dict:
    entries = _entries(path_map)
    current = time.time()
    counts = scan_outputs(entries, grace_seconds=grace_seconds, now=current)
    missing_synthesized, pending_paths, carried_mismatch, dropped_present = [], [], [], []
    for entry in entries:
        kind = _classify(entry, now=current, grace_seconds=grace_seconds)
        rel_path = str(_get(entry, "rel_path", ""))
        if kind == "dropped":
            if Path(_get(entry, "output_path")).is_file():
                dropped_present.append(rel_path)
            continue
        if (_get(entry, "verdict") == "translate"
                and not _usable_regular_output(Path(_get(entry, "output_path")))):
            missing_synthesized.append(rel_path)
        if kind == "pending":
            pending_paths.append(rel_path)
        elif kind == "carried":
            try:
                if _sha256(Path(_get(entry, "input_path"))) != _sha256(Path(_get(entry, "output_path"))):
                    carried_mismatch.append(rel_path)
            except OSError:
                carried_mismatch.append(rel_path)
    return {**counts, "missing_synthesized": missing_synthesized,
             "pending_rel_paths": pending_paths, "carried_mismatch": carried_mismatch,
             "dropped_present": dropped_present,
              "complete": counts["pending"] == 0 and not missing_synthesized and
                        not dropped_present and not carried_mismatch and
                        counts["carried"] + counts["synthesized"] + counts["pending"] == counts["total"]}


def speaker_continuity_report(path_map=None, *, speakers=None, max_rms_spread_db=6.0,
                              min_spectral_cosine=0.92) -> dict:
    selected = set(speakers) if speakers is not None else None
    current = time.time()
    groups = {}
    for entry in _entries(path_map):
        speaker = str(_get(entry, "speaker", ""))
        if (selected is None or speaker in selected) and _classify(
                entry, now=current, grace_seconds=120.0) == "synthesized":
            groups.setdefault(speaker, []).append(Path(_get(entry, "output_path")))
    result = {speaker: audio_qa.check_speaker_continuity(
        paths, max_rms_spread_db=max_rms_spread_db, min_spectral_cosine=min_spectral_cosine)
        for speaker, paths in sorted(groups.items())}
    return {"passed": all(item["passed"] for item in result.values()), "by_speaker": result}


def _speaker_arg(value):
    return [speaker.strip() for speaker in value.split(",") if speaker.strip()] if value else None


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--speakers")
    parser.add_argument("--limit", type=int)
    parser.add_argument("--retakes", type=Path)
    parser.add_argument("--coverage", action="store_true")
    parser.add_argument("--continuity", action="store_true")
    args = parser.parse_args(argv)
    speakers = _speaker_arg(args.speakers)
    coverage = coverage_proof()
    scores = ({"scanned": 0, "pass": 0, "review": 0, "fail": 0, "mean_score": 0.0,
               "by_speaker": {}, "failures": [], "results": []}
              if args.coverage else score_corpus(speakers=speakers, limit=args.limit))
    result = {"coverage": coverage, "scores": scores}
    if args.continuity:
        result["continuity"] = speaker_continuity_report(speakers=speakers)
    retakes = build_retake_manifest(scores)
    if args.retakes:
        write_retake_tsv(retakes, args.retakes)
    if args.json:
        print(json.dumps(result, ensure_ascii=False, sort_keys=True))
    else:
        top = sorted(scores["by_speaker"].items(), key=lambda pair: (-pair[1]["fail"], pair[0]))[:5]
        top_text = ", ".join(f"{speaker} ({stats['fail']})" for speaker, stats in top) or "none"
        print(f"Coverage: {coverage['dropped']} dropped, {coverage['carried']} carried, "
              f"{coverage['synthesized']} synthesized, "
              f"{coverage['pending']} pending / {coverage['total']}; "
              f"pass {scores['pass']}, review {scores['review']}, fail {scores['fail']}; "
              f"mean score {scores['mean_score']:.2f}; top failing speakers: {top_text}")
    return 0 if coverage["complete"] and scores["fail"] == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
