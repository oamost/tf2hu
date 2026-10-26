"""CPU-only blind comparisons for existing RVC conversion outputs."""

from __future__ import annotations

import csv
import hashlib
import json
import math
from pathlib import Path
import statistics
import sys

from pipeline.rvc_convert import preservation_metrics

ROOT = Path(__file__).resolve().parent.parent
DRAMA_SPEAKERS = {
    "administrator", "blutarch", "bombinomicon", "bot_worker", "demoman",
    "engineer", "heavy", "mann_brothers", "medic", "merasmus", "pauling",
    "pyro", "redmond", "scout", "sniper", "soldier", "spy", "wheatley",
}


def _mean(rows, key):
    values = [float(row[key]) for row in rows if row.get(key) is not None and
              math.isfinite(float(row[key]))]
    return statistics.fmean(values) if values else None


def _write_tsv(path: Path, columns: tuple[str, ...], rows: list[tuple]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream, delimiter="\t", lineterminator="\n")
        writer.writerow(columns)
        writer.writerows(rows)


def evaluate(*, root: str | Path = ROOT, stimuli=None) -> dict:
    root = Path(root)
    if stimuli is None:
        from mapping.reference_set import spike_stimuli
        stimuli = spike_stimuli()
    drama_root = root / "bin/staging/spike_drama3"
    try:
        from run.spike_drama3 import analyze_wav_vs_reference
    except ImportError:
        from spike_drama3 import analyze_wav_vs_reference

    drama_rows, blind_rows, key = [], [], {}
    for stimulus in stimuli:
        speaker, line_id = stimulus.speaker, stimulus.line_id
        if speaker not in DRAMA_SPEAKERS:
            continue
        original = root / "input/sound/vo" / stimulus.clip_id
        stem = f"{line_id}_{stimulus.role}"
        paths = {"drama3": drama_root / "t39" / speaker / f"{stem}.wav",
                 "rvc": drama_root / "t39_rvc" / speaker / f"{stem}.wav"}
        if not all(path.is_file() for path in paths.values()):
            continue
        metrics = preservation_metrics(paths["drama3"], paths["rvc"])
        if not original.is_file():
            # Tests may supply a root-local clip path on the stimulus itself.
            candidate = Path(getattr(stimulus, "audio_path", ""))
            original = candidate if candidate.is_absolute() else root / candidate
        if not original.is_file():
            raise FileNotFoundError(f"English reference missing for {line_id}: {original}")
        drama_score = analyze_wav_vs_reference(paths["drama3"], original,
                                                stimulus.seconds)["spectral_cosine"]
        rvc_score = analyze_wav_vs_reference(paths["rvc"], original,
                                              stimulus.seconds)["spectral_cosine"]
        drama_rows.append({"speaker": speaker, **metrics,
                           "drama3_spectral_cosine": drama_score,
                           "rvc_spectral_cosine": rvc_score})
        order = "drama3_first" if int(hashlib.sha256(f"rvc_ab:{line_id}".encode()).hexdigest(), 16) % 2 == 0 else "rvc_first"
        key[line_id] = order
        a, b = ((paths["drama3"], paths["rvc"]) if order == "drama3_first"
                else (paths["rvc"], paths["drama3"]))
        blind_rows.append((speaker, line_id, getattr(stimulus, "role", ""),
                           str(a), str(b), metrics["duration_delta_s"],
                           metrics["envelope_correlation"]))

    manifest = root / "state/rvc_vs_drama3_ab.tsv"
    _write_tsv(manifest, ("speaker", "line_id", "role", "A", "B",
                          "duration_delta_s", "envelope_correlation"), blind_rows)
    speakers = {}
    for speaker in sorted({row["speaker"] for row in drama_rows}):
        subset = [row for row in drama_rows if row["speaker"] == speaker]
        speakers[speaker] = {"count": len(subset),
                             "mean_duration_delta_s": _mean(subset, "duration_delta_s"),
                             "mean_envelope_correlation": _mean(subset, "envelope_correlation"),
                             "mean_clipping_ratio": _mean(subset, "clipping_ratio")}
    t413 = {"count": len(drama_rows), "per_speaker": speakers,
            "mean_duration_delta_s": _mean(drama_rows, "duration_delta_s"),
            "mean_envelope_correlation": _mean(drama_rows, "envelope_correlation"),
            "mean_clipping_ratio": _mean(drama_rows, "clipping_ratio"),
            "drama3_mean_spectral_cosine": _mean(drama_rows, "drama3_spectral_cosine"),
            "rvc_mean_spectral_cosine": _mean(drama_rows, "rvc_spectral_cosine"),
            "problems_count": sum(bool(row["problems"]) for row in drama_rows),
            "blind_manifest_path": str(manifest), "key": key}

    accent_dir = drama_root / "accent_ab_rvc"
    accent_source = drama_root / "accent_ab"
    accent_rows, accent_manifest_rows = [], []
    if accent_dir.is_dir():
        for speaker_dir in sorted(path for path in accent_dir.iterdir() if path.is_dir()):
            for output in sorted(speaker_dir.glob("*_baseline.wav")):
                line_id, treatment_suffix = output.stem.rsplit("_", 1)
                treatment = speaker_dir / f"{line_id}_treatment.wav"
                if not treatment.is_file():
                    continue
                pair_metrics = []
                for arm, converted in (("baseline", output), ("treatment", treatment)):
                    source = accent_source / speaker_dir.name / converted.name
                    if not source.is_file():
                        raise FileNotFoundError(f"pre-RVC accent input missing: {source}")
                    pair_metrics.append(preservation_metrics(source, converted))
                    accent_rows.append(pair_metrics[-1])
                order = "baseline_first" if int(hashlib.sha256(line_id.encode()).hexdigest(), 16) % 2 == 0 else "treatment_first"
                first, second = ((output, treatment) if order == "baseline_first"
                                 else (treatment, output))
                accent_manifest_rows.append((speaker_dir.name, line_id, str(first), str(second)))
    accent_manifest = root / "state/accent_ab_post_rvc.tsv"
    _write_tsv(accent_manifest, ("speaker", "line_id", "A", "B"), accent_manifest_rows)
    t614 = {"paired_trials": len(accent_manifest_rows), "rvc_files": len(accent_rows),
            "mean_duration_delta_s": _mean(accent_rows, "duration_delta_s"),
            "mean_envelope_correlation": _mean(accent_rows, "envelope_correlation"),
            "problems_count": sum(bool(row["problems"]) for row in accent_rows),
            "blind_manifest_path": str(accent_manifest)}
    report = {"t413_drama3_vs_rvc": t413, "t614_accent_post_rvc": t614}
    report_path = root / "state/rvc_ab_report.json"
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(json.dumps(report, ensure_ascii=False, sort_keys=True,
                                      indent=2) + "\n", encoding="utf-8")
    return report


def main() -> int:
    try:
        report = evaluate()
    except (OSError, ValueError, RuntimeError) as exc:
        print(f"RVC A/B failed: {exc}", file=sys.stderr)
        return 1
    print(json.dumps({key: value.get("count", value.get("paired_trials"))
                      for key, value in report.items()}, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
