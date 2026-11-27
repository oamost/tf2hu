"""Re-evaluate the stored Whisper-gate rows with the current ``run.tts_verify.evaluate`` rules (no audio, no GPU).

    python -m run.reeval_verify [--dry-run]

Only the verdict-related columns of rows that CHANGE are rewritten (a ``bad`` row whose letters are identical to
the reference apart from word boundaries becomes ``ok`` / metric ``nospace``).  The original table is not
touched when --dry-run is given; back it up before a real run (the files are derived data).
"""

from __future__ import annotations

import argparse
import csv
from pathlib import Path

from common import paths
from run import tts_verify as verify


def reevaluate(table: Path, dry_run: bool = False) -> tuple[int, int]:
    with table.open(encoding="utf-8", newline="") as fh:
        reader = csv.DictReader(fh, delimiter="\t")
        columns, rows = reader.fieldnames, list(reader)
    changed = 0
    for row in rows:
        result = verify.evaluate(row.get("ref_text", ""), row.get("hyp_text", ""))
        if result["verdict"] != row.get("verdict"):
            row["verdict"], row["metric"] = result["verdict"], result["metric"]
            row["wer"], row["limit"] = f"{result['wer']:.4f}", result["limit"]
            changed += 1
    if changed and not dry_run:
        tmp = table.with_name(table.name + ".tmp")
        with tmp.open("w", encoding="utf-8", newline="") as fh:
            writer = csv.DictWriter(fh, fieldnames=columns, delimiter="\t", lineterminator="\n")
            writer.writeheader()
            writer.writerows(rows)
        tmp.replace(table)
    return changed, len(rows)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)
    total = 0
    for table in sorted((paths.STATE / "tts_verify").glob("*.tsv")):
        changed, rows = reevaluate(table, args.dry_run)
        total += changed
        print(f"{table.stem:<14} rows={rows:>6} changed={changed:>4}")
    print(f"total changed: {total}{' (dry run)' if args.dry_run else ''}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
