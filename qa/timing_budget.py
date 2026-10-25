"""Deterministic syllable-budget QA report for imported translations."""

from __future__ import annotations

import argparse
import csv
import json
from pathlib import Path

from mapping.ingest_translation import budget_table, syllables


ROOT = Path(__file__).resolve().parent.parent
CORPUS = ROOT / "translation"


def is_warning(used: int, budget: int) -> bool:
    """Return whether usage strictly exceeds the existing 1.2x limit."""
    return budget > 0 and used > budget * 1.2


def build_report(speaker_filter: str | None = None) -> dict:
    budgets = budget_table()
    speakers = []
    warnings = []
    for corpus in sorted(CORPUS.glob("*.tsv"), key=lambda path: path.stem):
        speaker = corpus.stem
        if speaker_filter and speaker != speaker_filter:
            continue
        row_count = 0
        speaker_warnings = []
        with corpus.open(encoding="utf-8", newline="") as handle:
            reader = csv.DictReader(handle, delimiter="\t")
            required = {"id", "path", "hungarian", "tags"}
            if not reader.fieldnames or not required.issubset(reader.fieldnames):
                raise ValueError(f"invalid translation header: {corpus}")
            for row in reader:
                row_count += 1
                line_id = row["id"]
                if line_id not in budgets:
                    raise ValueError(f"missing package budget for {line_id}")
                package_path, budget, seconds = budgets[line_id]
                if package_path != row["path"]:
                    raise ValueError(f"package path mismatch for {line_id}")
                used = syllables(row["hungarian"])
                if is_warning(used, budget):
                    speaker_warnings.append({
                        "id": line_id,
                        "speaker": speaker,
                        "path": row["path"],
                        "seconds": seconds,
                        "budget": budget,
                        "allowed_syllables": budget * 1.2,
                        "used_syllables": used,
                        "overrun_ratio": used / budget,
                        "hungarian": row["hungarian"],
                    })
        speaker_warnings.sort(key=lambda item: item["id"])
        worst = max((warning["overrun_ratio"] for warning in speaker_warnings),
                    default=0.0)
        speakers.append({
            "speaker": speaker,
            "rows": row_count,
            "warning_count": len(speaker_warnings),
            "worst_overrun": worst,
        })
        warnings.extend(speaker_warnings)
    return {"speakers": speakers, "warnings": warnings}


def render_table(report: dict) -> str:
    lines = ["SPEAKER             ROWS WARNINGS WORST OVERRUN",
             "------------------- ---- -------- -------------"]
    for item in report["speakers"]:
        lines.append(f"{item['speaker']:<19} {item['rows']:>4} "
                     f"{item['warning_count']:>8} "
                     f"{item['worst_overrun']:>13.3f}")
    lines.append(f"Total warnings: {len(report['warnings'])}")
    lines.append("")
    lines.append("ID          SPEAKER       SECONDS BUDGET ALLOWED USED RATIO  HUNGARIAN")
    for item in report["warnings"]:
        lines.append(f"{item['id']:<11} {item['speaker']:<13} "
                     f"{item['seconds']:>7.2f} {item['budget']:>6} "
                     f"{item['allowed_syllables']:>7.1f} "
                     f"{item['used_syllables']:>4} "
                     f"{item['overrun_ratio']:>5.2f}  {item['hungarian']}")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json", action="store_true", dest="as_json")
    parser.add_argument("--speaker")
    options = parser.parse_args(argv)
    try:
        report = build_report(options.speaker)
    except (OSError, ValueError, KeyError) as error:
        parser.exit(1, f"timing-budget report error: {error}\n")
    if options.as_json:
        print(json.dumps(report, ensure_ascii=False, sort_keys=True, indent=2))
    else:
        print(render_table(report))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
