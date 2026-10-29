"""Ingest a returned translation block into the Hungarian corpus.

The owner translates one package at a time in web ChatGPT and pastes the result
back.  That block is the most expensive artifact in the project, so it is
validated before it is stored and never silently reshaped.

Validation is deliberately strict about identity and deliberately forgiving
about prose:

* every id must belong to the package it claims to, exactly once;
* missing ids are reported, never filled in;
* an existing translation is only replaced when revisions are explicitly
  accepted, because the corpus is append-only by contract;
* performance tags must come from the agreed vocabulary, square brackets must
  not appear in the Hungarian text, and word-scoped tags must be closed;
* the syllable budget is a warning, not a rejection: the owner's ear outranks
  the estimate.

Usage:

    mapping/ingest_translation.py scout path/to/answer.txt
    mapping/ingest_translation.py scout answer1.txt answer2.txt   # 'continue' blocks
    mapping/ingest_translation.py scout answer.txt --accept-revisions
"""

from __future__ import annotations

import argparse
import collections
import os
import re
import sys

from pipeline.drama3_tags import EVENTS, VOCABULARY

PACKAGES = "bin/staging/packages"
CORPUS = "translation"

#: Canonical authored corpus columns. A corpus must always carry exactly these,
#: in this order; they are the reviewable translation record.
HEADER = ("id", "path", "hungarian", "tags")

#: Optional trailing enrichment a corpus may carry after the canonical columns,
#: in this order: measured timing analysis, the composed synthesis text, and
#: shorter-text suggestions. These are derived, never re-authored here, so a
#: parser must tolerate them and a writer must preserve them, not treat the
#: corpus as malformed or silently drop the cells.
DERIVED_HEADER = (
    "original_duration_sec",
    "estimated_hu_syllables",
    "required_syllables_per_second",
    "timing_risk",
    "tts_text",
    "suggested_shorter_hungarian",
    "suggested_syllables_per_second",
)

#: Any line the translator could have produced, with or without the code fence.
_ROW = re.compile(r"^([A-Z]+-\d{4})\s*\|\s*(.*?)\s*\|\s*(.*?)\s*$")

#: Hungarian vowels.  One syllable per vowel character, which is exact for
#: Hungarian orthography and needs no dictionary.
_VOWELS = set("aáeéiíoóöőuúüű")

_TAG = re.compile(r"\[[^\]]*\]")
_SCOPED = re.compile(r"<(emphasis|whisper|slow|fast)>(.*?)</\1>", re.S)
_OPEN_SCOPED = re.compile(r"<(emphasis|whisper|slow|fast)>")


def syllables(text: str) -> int:
    lowered = text.lower()
    return sum(1 for char in lowered if char in _VOWELS)


def budget_table() -> dict[str, tuple[str, int, float]]:
    """id -> (path, syllable budget, seconds) from the generated packages."""
    budgets: dict[str, tuple[str, int, float]] = {}
    for speaker in sorted(os.listdir(PACKAGES)):
        lines_md = os.path.join(PACKAGES, speaker, "lines.md")
        ids_tsv = os.path.join(PACKAGES, speaker, "ids.tsv")
        if not (os.path.exists(lines_md) and os.path.exists(ids_tsv)):
            continue
        with open(ids_tsv, encoding="utf-8") as handle:
            for line in handle:
                if line.startswith("id\t") or not line.strip():
                    continue
                line_id, path = line.rstrip("\n").split("\t")
                budgets[line_id] = (path, 0, 0.0)
        with open(lines_md, encoding="utf-8") as handle:
            for line in handle:
                match = _ROW.match(line.strip())
                if not match:
                    continue
                line_id = match.group(1)
                fields = [f.strip() for f in line.split("|")]
                if len(fields) != 6:
                    continue
                path, _budget, _seconds = budgets.get(line_id, ("", 0, 0.0))
                try:
                    budgets[line_id] = (path, int(fields[2]), float(fields[1]))
                except ValueError:
                    budgets[line_id] = (path, 0, 0.0)
    return budgets


def read_block(paths: list[str]) -> list[tuple[str, str, str]]:
    rows: list[tuple[str, str, str]] = []
    for path in paths:
        with open(path, encoding="utf-8", errors="replace") as handle:
            for raw in handle:
                match = _ROW.match(raw.strip())
                if match:
                    rows.append((match.group(1), match.group(2), match.group(3)))
    return rows


def load_existing(speaker: str) -> dict[str, list[str]]:
    """Read an existing corpus as id -> full row, keeping any trailing derived
    columns so a re-ingest never silently drops them.

    A row is kept when it carries the four canonical cells; the extra cells are
    the enrichment columns and are preserved verbatim, in file order.
    """
    path = os.path.join(CORPUS, f"{speaker}.tsv")
    if not os.path.exists(path):
        return {}
    out: dict[str, list[str]] = {}
    with open(path, encoding="utf-8") as handle:
        next(handle, None)
        for line in handle:
            parts = line.rstrip("\n").split("\t")
            if len(parts) >= 4:
                out[parts[0]] = parts
    return out


def check_tags(tags: str) -> list[str]:
    problems: list[str] = []
    for tag in _TAG.findall(tags):
        body = tag[1:-1].strip().lower()
        if not body:
            problems.append("empty [] tag")
        elif body not in ALLOWED:
            problems.append(f"tag outside the vocabulary: {tag}")
    return problems


def check_scoped(hungarian: str) -> list[str]:
    problems: list[str] = []
    opened = _OPEN_SCOPED.findall(hungarian)
    closed = _SCOPED.findall(hungarian)
    if len(opened) != len(closed):
        problems.append("unclosed word-scoped tag")
    if _TAG.search(hungarian):
        problems.append("square bracket inside the Hungarian text")
    return problems


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("speaker")
    parser.add_argument("files", nargs="+")
    parser.add_argument("--accept-revisions", action="store_true",
                        help="replace translations that already exist")
    options = parser.parse_args(argv)

    budgets = budget_table()
    package_dir = os.path.join(PACKAGES, options.speaker)
    ids_file = os.path.join(package_dir, "ids.tsv")
    if (not re.fullmatch(r"[a-z][a-z0-9]*(?:_[a-z0-9]+)*", options.speaker)
            or not os.path.isfile(ids_file)
            or not os.path.isfile(os.path.join(package_dir, "lines.md"))):
        print(f"unknown speaker package: {options.speaker}")
        return 1
    with open(ids_file, encoding="utf-8") as handle:
        package = {line.split("\t", 1)[0] for line in handle
                   if line.strip() and not line.startswith("id\t")}
    if not package or not package <= budgets.keys():
        print(f"unknown speaker package: {options.speaker}")
        return 1
    existing = load_existing(options.speaker)
    rows = read_block(options.files)

    counts = collections.Counter()
    problems: list[str] = []
    warnings: list[str] = []
    merged = dict(existing)

    for line_id, hungarian, tags in rows:
        if line_id not in budgets:
            problems.append(f"{line_id}: not an id of any package")
            continue
        if line_id not in package:
            problems.append(f"{line_id}: not an id of {options.speaker} package")
            continue
        counts["read"] += 1
        issues = check_scoped(hungarian) + check_tags(tags)
        if not hungarian.strip():
            issues.append("empty Hungarian")
        if issues:
            # Never store a defective line: a bracketed phrase would be read
            # aloud and nobody would notice until listening.
            problems.extend(f"{line_id}: {issue}" for issue in issues)
            continue

        path, budget, seconds = budgets[line_id]
        used = syllables(hungarian)
        if budget and used > budget * 1.2:
            warnings.append(
                f"{line_id}: {used} syllables for a {budget}-syllable slot "
                f"({seconds:.1f}s)")

        if line_id in merged:
            if tuple(merged[line_id][2:4]) == (hungarian, tags):
                counts["unchanged"] += 1
                continue
            if not options.accept_revisions:
                problems.append(
                    f"{line_id}: already translated, differs "
                    f"(use --accept-revisions to revise)")
                continue
            counts["revised"] += 1
            # Revise the text cells in place, keeping any derived enrichment so
            # the row stays well-formed; the analysis step recomputes them.
            merged[line_id][2] = hungarian
            merged[line_id][3] = tags
        else:
            counts["new"] += 1
            merged[line_id] = [line_id, path, hungarian, tags]

    duplicates = [i for i, n in collections.Counter(r[0] for r in rows).items()
                  if n > 1]
    for line_id in duplicates:
        problems.append(f"{line_id}: repeated in the returned block")

    missing = sorted(package - merged.keys())

    if not merged:
        print("nothing to write")
        for problem in problems:
            print(f"  FAIL {problem}")
        return 1

    os.makedirs(CORPUS, exist_ok=True)
    target = os.path.join(CORPUS, f"{options.speaker}.tsv")
    # The header must describe the widest row: a plain corpus stays four
    # columns, while an enriched one (e.g. spy) keeps its derived columns.
    width = max(len(row) for row in merged.values())
    header_cols = HEADER + DERIVED_HEADER[:max(0, width - len(HEADER))]
    with open(target, "w", encoding="utf-8") as handle:
        handle.write("\t".join(header_cols) + "\n")
        for line_id in sorted(merged):
            handle.write("\t".join(merged[line_id]) + "\n")

    print(f"speaker: {options.speaker}")
    print(f"rows in the returned block: {len(rows)}")
    for key in ("read", "new", "unchanged", "revised"):
        print(f"  {key}: {counts[key]}")
    print(f"stored: {len(merged)} lines -> {target}")
    if missing:
        print(f"package lines not answered yet: {len(missing)} of {len(package)} "
              f"(first unanswered: {missing[0]})")
    if warnings:
        print(f"\nsyllable budget warnings ({len(warnings)}):")
        for warning in warnings[:40]:
            print(f"  {warning}")
        if len(warnings) > 40:
            print(f"  ... {len(warnings) - 40} more")
    if problems:
        print(f"\nproblems ({len(problems)}):")
        for problem in problems[:60]:
            print(f"  FAIL {problem}")
        if len(problems) > 60:
            print(f"  ... {len(problems) - 60} more")
    return 0 if not problems else 1


ALLOWED = {
    "mocking", "angry", "excited", "panicked", "speaking fast", "shouting",
    "whispering", "tired", "sad", "singing", "laughs", "sighs",
    "shaky breath",
} | {row[0][1:-1].lower() for row in (*VOCABULARY, *EVENTS)}


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
