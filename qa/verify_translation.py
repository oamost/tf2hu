"""Structural and performance-tag verification for the Hungarian corpora.

Every edit to `translation/<speaker>.tsv` has to be provable, not merely
plausible: the file must still describe exactly the package it belongs to, and
every tag must still be something the voice model actually documents.  This
module is that proof command, and it is deliberately split in two severities.

Errors stop the edit from being accepted:

* the header must start with exactly `id, path, hungarian, tags`; it may then
  carry the documented derived enrichment columns (measured timing, TTS text,
  shorter-text suggestions) but nothing else;
* the ids must be the package's ids, once each and in the package's order,
  because the corpus is keyed to the package and a reorder silently remaps
  every line;
* every `path` must match the package's `ids.tsv`;
* the Hungarian must be non-empty and must not carry square brackets, which the
  synthesiser would read out loud; an ellipsis is allowed (a natural pause);
* word-scoped tags must be balanced and must live in the Hungarian, not in the
  tag column;
* every tag must be a documented token.  A comma is part of a token
  (`[panicked, speaking fast]`), so `[panicked]` alone is an error even though
  both of its words exist elsewhere in the vocabulary.

Warnings are measurements, never rejections: a line over the syllable budget is
reported so the owner can listen to it, because the budget is an estimate and
the owner's ear outranks it.

Usage:

    qa/verify_translation.py                 # every corpus, one line each
    qa/verify_translation.py medic sniper    # just these, verbose
    qa/verify_translation.py --json          # machine-readable report
"""

from __future__ import annotations

import argparse
import csv
import json
import math
import re
import subprocess
import sys
from pathlib import Path

from mapping.ingest_translation import DERIVED_HEADER, HEADER, budget_table, syllables
from pipeline.drama3_tags import EVENTS, VOCABULARY
from qa.timing_budget import is_warning

ROOT = Path(__file__).resolve().parent.parent
CORPUS = ROOT / "translation"
PACKAGES = ROOT / "bin/staging/packages"

#: Every tag the model documents, compared as a whole token.
DOCUMENTED = frozenset(
    {tag.lower() for tag, _, _ in VOCABULARY}
    | {tag.lower() for tag, _ in EVENTS}
)

_BRACKET = re.compile(r"\[[^\]]*\]")
_SCOPED_NAMES = ("emphasis", "whisper", "slow", "fast")
_OPEN_SCOPED = re.compile(r"<(emphasis|whisper|slow|fast)>")
_FULL_SCOPED = re.compile(r"<(emphasis|whisper|slow|fast)>(.*?)</\1>", re.S)

# Frozen diagnostic dispositions, bound to exact authored text AND source path.
# These explain counter warnings; they neither rewrite spelling nor accept audio.
_STRETCHED_WARNINGS = {
    "HEAVY-0118": ("heavy_battlecry03.mp3", "Raaaaaaaaagh!"),
    "HEAVY-0120": ("heavy_battlecry05.mp3", "Yaaaaaaaaaaaagh!"),
    "HEAVY-0282": ("heavy_jeers02.mp3", "Aaaaaaagh!"),
    "HEAVY-0621": ("mvm/mght/heavy_mvm_m_battlecry03.mp3", "Raaaaaaaaagh!"),
    "HEAVY-0623": ("mvm/mght/heavy_mvm_m_battlecry05.mp3", "Yaaaaaaaaaaaagh!"),
    "HEAVY-0746": ("mvm/mght/heavy_mvm_m_jeers02.mp3", "Aaaaaaagh!"),
    "HEAVY-0961": ("mvm/norm/heavy_mvm_battlecry03.mp3", "Raaaaaaaaagh!"),
    "HEAVY-0963": ("mvm/norm/heavy_mvm_battlecry05.mp3", "Yaaaaaaaaaaaagh!"),
    "HEAVY-1086": ("mvm/norm/heavy_mvm_jeers02.mp3", "Aaaaaaagh!"),
    "MEDIC-0146": ("medic_jeers07.mp3", "Csapaaaat, csapaaaat!"),
    "MEDIC-0438": ("mvm/norm/medic_mvm_jeers07.mp3", "Csapaaaat, csapaaaat!"),
}
_SHORT_SLOT_WARNINGS = {
    "HEAVY-1275": ("taunts/heavy/heavy_taunt_chest_hit3.mp3", "Három"),
    "MEDIC-0605": ("taunts/medic/medic_taunt_rps_exert_24.mp3", "Három!"),
    "PAULI-0197": ("pauling/plng_give_contract_pyro_03.mp3", "Piró? Pauling."),
}


def _timing_class(row: dict[str, str]) -> str:
    identity = (row["path"], row["hungarian"])
    if _STRETCHED_WARNINGS.get(row["id"]) == identity:
        return "stretched_text_counter_artifact"
    if _SHORT_SLOT_WARNINGS.get(row["id"]) == identity:
        return "short_spoken_slot_risk"
    return "unclassified_timing_warning"


def _source_slot_seconds(path: str) -> float | None:
    """Measure an original short-slot budget; unavailable evidence stays unknown."""
    try:
        result = subprocess.run(
            ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "json",
             str(ROOT / "input/sound/vo" / path)],
            check=True, capture_output=True, text=True, timeout=10)
        duration = json.loads(result.stdout)["format"]["duration"]
        if isinstance(duration, bool):
            return None
        seconds = float(duration)
        return seconds if math.isfinite(seconds) and seconds > 0 else None
    except (OSError, subprocess.SubprocessError, ValueError, KeyError, TypeError):
        return None


def tag_groups(tags: str) -> list[str]:
    """Split a tag cell into normalised whole tokens.

    Whitespace between two adjacent tags is optional in the corpus, so the cell
    is parsed as bracket groups rather than as a split on spaces.
    """
    return ["[" + re.sub(r"\s+", " ", body).strip().lower() + "]"
            for body in re.findall(r"\[([^\]]*)\]", tags)]


def read_ids(ids_path: Path) -> list[tuple[str, str]]:
    rows: list[tuple[str, str]] = []
    with ids_path.open(encoding="utf-8", newline="") as handle:
        for line in handle:
            line = line.rstrip("\n")
            if not line or line.startswith("id\t"):
                continue
            line_id, path = line.split("\t")
            rows.append((line_id, path))
    return rows


def verify_corpus(corpus: Path, ids_path: Path,
                  budgets: dict[str, tuple[str, int, float]] | None = None
                  ) -> dict:
    """Check one corpus against its package.  Returns a report, never raises."""
    speaker = corpus.stem
    report: dict = {"speaker": speaker, "rows": 0, "errors": [], "warnings": []}

    if not ids_path.is_file():
        report["errors"].append(f"missing package index: {ids_path}")
        return report
    expected = read_ids(ids_path)

    with corpus.open(encoding="utf-8", newline="") as handle:
        reader = csv.DictReader(handle, delimiter="\t")
        fields = tuple(reader.fieldnames or ())
        if fields[:len(HEADER)] != HEADER:
            report["errors"].append(
                f"header is {list(fields)!r}, expected the canonical prefix "
                f"{list(HEADER)!r}")
            return report
        unknown = [name for name in fields[len(HEADER):] if name not in DERIVED_HEADER]
        if unknown:
            report["errors"].append(
                f"unknown trailing column(s): {', '.join(unknown)}; derived "
                f"columns must be one of {list(DERIVED_HEADER)!r}")
        rows = list(reader)

    report["rows"] = len(rows)
    seen: set[str] = set()
    for index, row in enumerate(rows):
        line_id = row["id"]
        where = f"{line_id or f'row {index + 2}'}"
        if line_id in seen:
            report["errors"].append(f"{where}: duplicate id")
        seen.add(line_id)
        if index < len(expected):
            want_id, want_path = expected[index]
            if line_id != want_id:
                report["errors"].append(
                    f"{where}: id out of package order, expected {want_id}")
            if row["path"] != want_path:
                report["errors"].append(
                    f"{where}: path {row['path']!r}, expected {want_path!r}")

        hungarian = row["hungarian"]
        if not hungarian.strip():
            report["errors"].append(f"{where}: empty Hungarian")
        if _BRACKET.search(hungarian):
            report["errors"].append(f"{where}: square bracket inside the Hungarian")
        if len(_OPEN_SCOPED.findall(hungarian)) != len(_FULL_SCOPED.findall(hungarian)):
            report["errors"].append(f"{where}: unclosed word-scoped tag")

        tags = row["tags"]
        if _OPEN_SCOPED.search(tags):
            report["errors"].append(f"{where}: word-scoped tag in the tag column")
        for group in tag_groups(tags):
            if group not in DOCUMENTED:
                report["errors"].append(
                    f"{where}: undocumented tag {group}")

    if len(rows) != len(expected):
        report["errors"].append(
            f"{len(rows)} rows but the package has {len(expected)} ids")
    else:
        missing = [line_id for line_id, _ in expected if line_id not in seen]
        if missing:
            report["errors"].append(
                f"{len(missing)} package ids missing, first {missing[0]}")

    if budgets is not None:
        for row in rows:
            entry = budgets.get(row["id"])
            if not entry:
                continue
            budget = entry[1]
            used = syllables(row["hungarian"])
            if is_warning(used, budget):
                report["warnings"].append(
                     {"id": row["id"], "used": used, "budget": budget,
                      "ratio": round(used / budget, 2) if budget else None,
                      "timing_class": _timing_class(row),
                      "source_seconds": None,
                      "spoken_fit": "unreviewed"})
    return report


def build_report(speakers: list[str] | None = None) -> list[dict]:
    budgets = budget_table()
    reports: list[dict] = []
    for corpus in sorted(CORPUS.glob("*.tsv"), key=lambda path: path.stem):
        if speakers and corpus.stem not in speakers:
            continue
        reports.append(verify_corpus(
            corpus, PACKAGES / corpus.stem / "ids.tsv", budgets))
    # Package and manifest durations are rounded. Probe only the three known
    # current short-slot risks, without treating any duration as spoken fit.
    for report in reports:
        for warning in report["warnings"]:
            if warning["timing_class"] == "short_spoken_slot_risk":
                path = _SHORT_SLOT_WARNINGS[warning["id"]][0]
                warning["source_seconds"] = _source_slot_seconds(path)
    return reports


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("speakers", nargs="*")
    parser.add_argument("--json", action="store_true", dest="as_json")
    parser.add_argument("--verbose", "-v", action="store_true")
    options = parser.parse_args(argv)

    unknown = set(options.speakers) - {path.stem for path in CORPUS.glob("*.tsv")}
    if unknown:
        parser.exit(1, f"unknown speaker(s): {', '.join(sorted(unknown))}\n")

    reports = build_report(options.speakers or None)
    if options.as_json:
        print(json.dumps(reports, ensure_ascii=False, sort_keys=True, indent=2))
    else:
        for report in reports:
            print(f"{report['speaker']:<16} rows={report['rows']:>5} "
                  f"errors={len(report['errors']):>3} "
                  f"warnings={len(report['warnings']):>3}")
            if options.verbose or report["errors"]:
                for problem in report["errors"]:
                    print(f"  FAIL {problem}")
            if options.verbose:
                for warning in report["warnings"]:
                    seconds = warning["source_seconds"]
                    source = "unknown" if seconds is None else f"{seconds:.6f}s"
                    print(f"  warn {warning['id']} {warning['used']}"
                          f"/{warning['budget']} syllables "
                          f"[{warning['timing_class']}; source={source}; "
                          f"spoken-fit={warning['spoken_fit']}]")
        total_errors = sum(len(report["errors"]) for report in reports)
        total_warnings = sum(len(report["warnings"]) for report in reports)
        print(f"total: {len(reports)} corpora, {total_errors} errors, "
              f"{total_warnings} syllable warnings")

    return 0 if all(not report["errors"] for report in reports) else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
