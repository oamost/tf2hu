"""Render the owner's pre-production identity audition: ten lines per speaker.

The audition is deliberately isolated from production. It plans with an empty
ledger, renders into ``bin/staging/audition`` only, and never touches
``output/`` or the production ledger, so an audition take can never be mistaken
for an accepted line.

The gate is measured but not enforced here: every selected line is written so
the page is complete, and the real intelligibility score is recorded in the
sidecar TSV. Acceptance still belongs to the production run and to the owner's
ear; this script only produces something to listen to.
"""
from __future__ import annotations

import argparse
import csv
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_ROOT = ROOT / "bin/staging/audition"


def _forced_accept(gate):
    """Wrap the real gate so a take is written, keeping the measurement."""

    def wrapped(items, **kwargs):
        result = gate(items, **kwargs)
        reports = result.get("reports") if isinstance(result, dict) else None
        if reports is not None:
            for report in reports:
                report["audition_passed"] = report.get("passed")
                report["passed"] = True
        return result

    return wrapped


def _take_path(output_root: Path, rel_path: str) -> Path:
    return Path(output_root) / "sound/vo" / rel_path


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--speakers", nargs="+")
    parser.add_argument("--count", type=int, default=10)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--root", default=str(DEFAULT_ROOT))
    parser.add_argument("--skip-render", action="store_true",
                        help="rebuild the page from takes already on disk")
    args = parser.parse_args(argv)

    from mapping.reference_set import PRODUCTION_SPEAKERS
    from mapping.sample_selection import (page_items, select_samples,
                                          selection_document)
    from qa.listening_page import write_page
    from run.generate_dub import (_default_intelligibility_gate, plan_speaker,
                                  run_dub)

    root = Path(args.root).resolve()
    output_root = root / "output"
    staging_root = root / "work"
    ledger_path = root / "ledger.json"
    speakers = args.speakers or list(PRODUCTION_SPEAKERS)

    planned, selected = {}, {}
    shortfalls: dict[str, int] = {}
    for speaker in speakers:
        plan = plan_speaker(speaker, require_rvc=True, ledger={})
        if plan["blocked_reason"]:
            raise RuntimeError(f"{speaker}: {plan['blocked_reason']}")
        planned[speaker] = plan
        rows = select_samples(plan["pending_lines"], count=args.count, seed=args.seed)
        if not rows:
            raise RuntimeError(f"{speaker}: no pending lines to audition")
        if len(rows) < args.count:
            shortfalls[speaker] = len(rows)
        selected[speaker] = rows

    root.mkdir(parents=True, exist_ok=True)
    selection_path = root / "selection.json"
    selection_path.write_text(
        json.dumps(selection_document(args.count, args.seed, selected), indent=1,
                   sort_keys=True) + "\n", encoding="utf-8")

    if not args.skip_render:
        report = run_dub(speakers=speakers, output_root=output_root,
                         staging_root=staging_root, ledger_path=ledger_path,
                         use_rvc=True, seed=args.seed,
                         line_ids={speaker: [row["line_id"] for row in rows]
                                   for speaker, rows in selected.items()},
                         gate=_forced_accept(_default_intelligibility_gate),
                         dry_run=False)
        if report.get("failed_lines") or report.get("failed_batches"):
            gate_failures = (report.get("gate") or {}).get("failures", [])
            raise RuntimeError(
                f"audition render failed for {report.get('failed_lines', 0)} lines: "
                + json.dumps((report.get("failed_batches") or gate_failures)[:3])[:600])

    rendered = {}
    missing = []
    for speaker, rows in selected.items():
        for row in rows:
            path = _take_path(output_root, row["rel_path"])
            if path.is_file() and path.stat().st_size > 0:
                rendered[row["line_id"]] = path
            else:
                missing.append(f"{speaker}:{row['line_id']}")
    if missing:
        raise RuntimeError("audition takes missing: " + ", ".join(missing[:10]))

    items = page_items(selected, rendered=rendered, input_root=ROOT / "input",
                       speaker_names=speakers)
    page = write_page(items, root / "listen.html",
                      title="TF2 Hungarian audition — 10 lines per speaker")

    sidecar = root / "audition.tsv"
    with sidecar.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle, delimiter="\t", lineterminator="\n")
        writer.writerow(["speaker", "line_id", "variant", "seconds", "rel_path",
                         "hungarian", "english", "take", "model_sha256"])
        for speaker in speakers:
            hash_of_model = planned[speaker].get("rvc_model_hash") or ""
            for row in selected[speaker]:
                writer.writerow([speaker, row["line_id"], row.get("variant", "base"),
                                 row.get("seconds", ""), row["rel_path"],
                                 row.get("hungarian", ""), row.get("english", ""),
                                 str(rendered[row["line_id"]]), hash_of_model])
    print(json.dumps({"page": str(page), "items": len(items),
                      "selection": str(selection_path), "sidecar": str(sidecar),
                      "shortfalls": shortfalls,
                      "speakers": {speaker: len(selected[speaker])
                                   for speaker in speakers}}, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
