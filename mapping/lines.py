"""Per-line dubbing table: one row per extracted voice file (README I.3 / I.4 / I.5).

Builds ``state/lines.tsv`` with one row for every file listed in
``mapping/manifest_audio.tsv``.  Each row binds the file to exactly one
speaker (``mapping.roster.classify``), to its translation row (if any), and to
a processing decision:

category  meaning
--------- --------------------------------------------
speech    the translation row contains at least one real word
nonspeech matches ``mapping/nonspeech_rules.tsv`` (or is an sfx file)
unknown   no translation row and no rule matched: listed, never guessed

rule      what phase I-VI do with the original file:
- ``copy``     install the original unchanged (all sfx files, unknown rows)
- ``rvc_only`` convert the voice only, no new text (pure vocalisations,
               robots)
- ``tts``      full Drama 3 TTS + RVC (everything with real words)

Owner review overrides: a line listed in ``mapping/speech_overrides.tsv`` is
always ``speech``/``tts`` (a real line the nonspeech rules misclassified);
``mapping/keep_original.tsv`` is always ``copy`` and beats the speech override.

``original_duration_sec`` is taken from the translation row when present,
otherwise it is measured from the extracted clip with ffprobe and rounded to
three decimals, so every row carries the timing budget for TTS (I.4).

Usage::

    python3 -m mapping.lines           # build the table, print the report
    python3 -m mapping.lines --check   # verify the table against its inputs
"""

from __future__ import annotations

import argparse
import csv
import fnmatch
import hashlib
import json
import re
import subprocess
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path

from common import paths
from mapping.roster import classify

MANIFEST = paths.ROOT / "mapping" / "manifest_audio.tsv"
TRANSLATION_DIR = paths.ROOT / "translation"
RULES = paths.ROOT / "mapping" / "nonspeech_rules.tsv"
KEEP_ORIGINAL = paths.ROOT / "mapping" / "keep_original.tsv"   # owner review: clips whose English original stays (rule=copy)
SPEECH_OVERRIDES = paths.ROOT / "mapping" / "speech_overrides.tsv"   # owner review: real lines the nonspeech rules misclassify (rule=tts)
ROSTER = paths.ROOT / "mapping" / "roster.py"
OUTPUT = paths.STATE / "lines.tsv"
META = paths.STATE / "lines.meta.json"
INPUT_ROOT = paths.INPUT   # manifest paths are relative to this (sound/vo/...)

HEADER = ("speaker", "path", "id", "hungarian", "tags",
          "original_duration_sec", "timing_risk", "tts_text",
          "category", "rule")

CATEGORIES = ("speech", "nonspeech", "unknown")
RULE_VALUES = ("copy", "rvc_only", "tts")
PATTERN_TYPES = ("hungarian_regex", "path_glob", "path_glob_untranslated",
                 "speaker")
# speaker rules are about the file itself, so they always beat text rules.
_TYPE_ORDER = ("speaker", "path_glob", "hungarian_regex")

AUDIO_EXTS = (".mp3", ".wav")


@dataclass
class TransRow:
    """One translation row, keyed by manifest path."""
    file: str            # translation file name (e.g. scout.tsv)
    id: str
    path: str            # relative to sound/vo/
    hungarian: str
    tags: str = ""
    duration: str = ""   # raw string from the file, may be empty
    timing_risk: str = ""
    tts_text: str = ""


@dataclass
class Rule:
    idx: int             # 1-based line number in the rules file
    pattern_type: str
    pattern: str
    rule: str
    note: str = ""
    regex: re.Pattern | None = None


@dataclass
class Report:
    rows: int = 0
    measured: int = 0
    per_speaker: dict[str, dict[str, int]] = field(default_factory=dict)
    no_translation: int = 0
    no_translation_by_speaker: dict[str, int] = field(default_factory=dict)
    orphans: list[str] = field(default_factory=list)
    duplicates: list[str] = field(default_factory=list)
    strays: int = 0
    stray_examples: list[str] = field(default_factory=list)
    total_duration: float = 0.0
    rule_hits: list[tuple[Rule, int]] = field(default_factory=list)
    speech_overrides_applied: int = 0
    speech_overrides_missing: list[str] = field(default_factory=list)
    unknown_paths: list[str] = field(default_factory=list)
    probe_failures: list[str] = field(default_factory=list)


# ---------------------------------------------------------------------------
# Inputs
# ---------------------------------------------------------------------------

def load_manifest(path: Path):
    """Return (rows, duplicates).  rows are (path, bytes, crc) in file order."""
    rows: list[tuple[str, str, str]] = []
    seen: set[str] = set()
    duplicates: list[str] = []
    with open(path, encoding="utf-8") as fh:
        header = fh.readline()
        if not header.startswith("path\t"):
            raise ValueError(f"{path}: expected header 'path\\tbytes\\tcrc32'")
        for line in fh:
            cells = line.rstrip("\n").split("\t")
            if len(cells) != 3 or not cells[0]:
                raise ValueError(f"{path}: malformed row: {line.rstrip()!r}")
            p, size, crc = cells
            if p in seen:
                duplicates.append(p)
                continue
            seen.add(p)
            rows.append((p, size, crc))
    return rows, duplicates


def load_translations(directory: Path):
    """Return (by_manifest_path, strays, stray_examples).

    A stray is a data line that is not a usable translation row: a stray
    header line (``id`` in the first cell), a short row, or a path that does
    not look like an audio path.  Strays are skipped and counted, never
    guessed.
    """
    by_path: dict[str, TransRow] = {}
    strays = 0
    examples: list[str] = []
    for f in sorted(directory.glob("*.tsv")):
        with open(f, encoding="utf-8") as fh:
            header_cells = fh.readline().rstrip("\n").split("\t")
            if header_cells[:2] != ["id", "path"]:
                raise ValueError(f"{f.name}: expected header 'id\\tpath'")
            col = {name: i for i, name in enumerate(header_cells)}
            for line in fh:
                cells = line.rstrip("\n").split("\t")
                if not cells or cells[0] == "id" or len(cells) < 3 \
                        or not cells[1].endswith(AUDIO_EXTS):
                    strays += 1
                    if len(examples) < 5:
                        examples.append(f"{f.name}: {line.rstrip()[:120]!r}")
                    continue
                path = cells[1]
                full = "sound/vo/" + path
                if full in by_path:
                    raise ValueError(f"duplicate translation path {full!r} "
                                     f"({by_path[full].file} and {f.name})")
                def get(name: str) -> str:
                    i = col.get(name)
                    return cells[i] if i is not None and i < len(cells) else ""
                by_path[full] = TransRow(
                    file=f.name, id=cells[0], path=path, hungarian=cells[2],
                    tags=get("tags"), duration=get("original_duration_sec"),
                    timing_risk=get("timing_risk"), tts_text=get("tts_text"))
    return by_path, strays, examples


def load_rules(path: Path) -> list[Rule]:
    rules: list[Rule] = []
    with open(path, encoding="utf-8") as fh:
        header = fh.readline().rstrip("\n").split("\t")
        if header[:4] != ["pattern_type", "pattern", "rule", "note"]:
            raise ValueError(f"{path}: expected header "
                             "'pattern_type\\tpattern\\trule\\tnote'")
        for lineno, line in enumerate(fh, start=2):
            if not line.strip():
                continue
            cells = line.rstrip("\n").split("\t")
            if len(cells) < 3:
                raise ValueError(f"{path}:{lineno}: need 3-4 columns")
            ptype, pattern, rule = cells[0], cells[1], cells[2]
            note = cells[3] if len(cells) > 3 else ""
            if ptype not in PATTERN_TYPES:
                raise ValueError(f"{path}:{lineno}: pattern_type {ptype!r} "
                                 f"not in {PATTERN_TYPES}")
            if rule not in RULE_VALUES:
                raise ValueError(f"{path}:{lineno}: rule {rule!r} not in "
                                 f"{RULE_VALUES}")
            regex = (re.compile(pattern, re.IGNORECASE)
                     if ptype == "hungarian_regex" else None)
            rules.append(Rule(idx=lineno, pattern_type=ptype, pattern=pattern,
                              rule=rule, note=note, regex=regex))
    return rules


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def input_hashes(manifest: Path, rules: Path, roster: Path,
                 translation_dir: Path, keep_original_path: Path | None = None,
                 speech_overrides_path: Path | None = None) -> dict:
    hashes = {
        "manifest_sha256": _sha256(manifest),
        "rules_sha256": _sha256(rules),
        "roster_sha256": _sha256(roster),
        "translations_sha256": {f.name: _sha256(f)
                                for f in sorted(translation_dir.glob("*.tsv"))},
    }
    for key, path in (("keep_original", keep_original_path),
                      ("speech_overrides", speech_overrides_path)):
        p = Path(path) if path is not None else None
        hashes[f"{key}_sha256"] = _sha256(p) if p is not None and p.is_file() else ""
    return hashes


# ---------------------------------------------------------------------------
# Duration
# ---------------------------------------------------------------------------

def probe_duration_ffprobe(path: Path) -> float:
    """Duration of an audio file in seconds, rounded to 3 decimals."""
    result = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration",
         "-of", "csv=p=0", str(path)],
        capture_output=True, text=True)
    if result.returncode != 0:
        raise RuntimeError(f"ffprobe failed for {path}: {result.stderr.strip()}")
    text = result.stdout.strip()
    if not text:
        raise RuntimeError(f"ffprobe returned no duration for {path}")
    return round(float(text), 3)


def row_duration(manifest_path: str, trans: TransRow | None, probe,
                 input_root: Path, failures: list[str]) -> float:
    """Duration of one row: from the translation row, else the probe."""
    raw = trans.duration.strip() if trans is not None else ""
    if raw:
        try:
            return round(float(raw), 3)
        except ValueError as exc:
            failures.append(f"{manifest_path}: unparseable duration {raw!r}")
            raise
    try:
        return probe(input_root / manifest_path)
    except (RuntimeError, OSError, ValueError) as exc:
        failures.append(f"{manifest_path}: {exc}")
        raise


# ---------------------------------------------------------------------------
# Decision
# ---------------------------------------------------------------------------

def decide(speaker: str, rel_path: str, trans: TransRow | None,
           rules: list[Rule]) -> tuple[str, str, Rule | None]:
    """Return (category, rule_value, applied_rule) for one manifest file."""
    for ptype in _TYPE_ORDER:
        for rule in rules:
            if rule.pattern_type != ptype:
                continue
            if ptype == "speaker":
                if rule.pattern == speaker:
                    return "nonspeech", rule.rule, rule
            elif ptype == "path_glob":
                if fnmatch.fnmatch(rel_path, rule.pattern):
                    return "nonspeech", rule.rule, rule
            else:  # hungarian_regex
                if (trans is not None and trans.hungarian
                        and rule.regex is not None
                        and rule.regex.match(trans.hungarian)):
                    return "nonspeech", rule.rule, rule
    if trans is not None:
        return "speech", "tts", None
    # Only files with no translation row: a translated line is real speech
    # even when its file name says "laugh" or "pain".
    for rule in rules:
        if (rule.pattern_type == "path_glob_untranslated"
                and fnmatch.fnmatch(rel_path, rule.pattern)):
            return "nonspeech", rule.rule, rule
    return "unknown", "copy", None


# ---------------------------------------------------------------------------
# Build
# ---------------------------------------------------------------------------

def load_keep_original(path: Path | None) -> set[str]:
    """Paths (``sound/vo/...``) the owner decided to keep as the English original; absent file = none."""
    if path is None or not Path(path).is_file():
        return set()
    with Path(path).open(encoding="utf-8", newline="") as fh:
        return {row["path"].strip() for row in csv.DictReader(fh, delimiter="\t") if row.get("path")}


def load_speech_overrides(path: Path | None) -> set[str]:
    """Paths (``sound/vo/...``) the owner decided are real speech: synthesise
    the Hungarian take even when the nonspeech rules match; absent file = none."""
    if path is None or not Path(path).is_file():
        return set()
    with Path(path).open(encoding="utf-8", newline="") as fh:
        return {row["path"].strip() for row in csv.DictReader(fh, delimiter="\t") if row.get("path")}


def build(manifest: Path, translation_dir: Path, rules_path: Path,
          roster_path: Path, input_root: Path, output: Path, meta_out: Path,
          probe=probe_duration_ffprobe, keep_original_path: Path | None = None,
          speech_overrides_path: Path | None = None) -> Report:
    manifest_rows, duplicates = load_manifest(manifest)
    trans_by_path, strays, stray_examples = load_translations(translation_dir)
    rules = load_rules(rules_path)
    keep_original = load_keep_original(keep_original_path)
    speech_overrides = load_speech_overrides(speech_overrides_path)

    known = {p for p, _, _ in manifest_rows}
    orphans = sorted(set(trans_by_path) - known)

    report = Report(rows=len(manifest_rows), orphans=orphans,
                    duplicates=sorted(set(duplicates)), strays=strays,
                    stray_examples=stray_examples)
    failures: list[str] = []
    lines = ["\t".join(HEADER)]
    for full, _size, _crc in manifest_rows:
        rel = full[len("sound/vo/"):] if full.startswith("sound/vo/") else full
        speaker = classify(rel)
        trans = trans_by_path.get(full)
        category, rule_value, applied = decide(speaker, rel, trans, rules)
        tags = trans.tags if trans else ""
        if full in speech_overrides and full not in keep_original:
            # owner review override: a real line the nonspeech rules misclassified
            category, rule_value, applied = "speech", "tts", None
            report.speech_overrides_applied += 1
        if full in keep_original:
            rule_value = "copy"   # owner review override: the clip is delivered as the English original
            if "[EN]" not in tags:
                tags = "[EN] " + tags if tags else "[EN]"
        if applied is not None:
            for i, (rule, count) in enumerate(report.rule_hits):
                if rule is applied:
                    report.rule_hits[i] = (rule, count + 1)
                    break
            else:
                report.rule_hits.append((applied, 1))
        if trans is None:
            report.no_translation += 1
            report.no_translation_by_speaker[speaker] = \
                report.no_translation_by_speaker.get(speaker, 0) + 1
        duration = row_duration(full, trans, probe, input_root, failures)
        report.total_duration += duration
        if trans is None:
            report.measured += 1
        elif not trans.duration.strip():
            report.measured += 1
        if category == "unknown":
            report.unknown_paths.append(full)
        cells = (speaker, full,
                 trans.id if trans else "",
                 trans.hungarian if trans else "",
                 tags,
                 f"{duration:.3f}",
                 trans.timing_risk if trans else "",
                 trans.tts_text if trans else "",
                 category, rule_value)
        for name, cell in zip(HEADER, cells):
            if "\t" in cell or "\n" in cell or "\r" in cell:
                raise ValueError(f"field {name!r} of {full} contains a line "
                                 f"break or tab: {cell!r}")
        lines.append("\t".join(cells))
        per = report.per_speaker.setdefault(
            speaker, {c: 0 for c in CATEGORIES})
        per[category] += 1
    report.total_duration = round(report.total_duration, 3)
    report.speech_overrides_missing = sorted(speech_overrides - known)
    report.probe_failures = failures
    if failures:
        raise RuntimeError("duration probe failures: " + "; ".join(failures))

    output.parent.mkdir(parents=True, exist_ok=True)
    tmp = output.with_suffix(output.suffix + ".tmp")
    tmp.write_text("\n".join(lines) + "\n", encoding="utf-8")
    tmp.replace(output)
    meta = {
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "row_count": report.rows,
        "total_duration_sec": report.total_duration,
        "inputs": input_hashes(manifest, rules_path, roster_path, translation_dir,
                               keep_original_path, speech_overrides_path),
    }
    meta_out.write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8")
    return report


# ---------------------------------------------------------------------------
# Check
# ---------------------------------------------------------------------------

def check(manifest: Path, translation_dir: Path, rules_path: Path,
          roster_path: Path, output: Path, meta_out: Path,
          keep_original_path: Path | None = None,
          speech_overrides_path: Path | None = None):
    """Return (ok, list of report lines, list of problems)."""
    problems: list[str] = []
    out_lines: list[str] = []
    manifest_rows, duplicates = load_manifest(manifest)
    trans_by_path, strays, _ = load_translations(translation_dir)
    known = {p for p, _, _ in manifest_rows}
    orphans = sorted(set(trans_by_path) - known)
    out_lines.append(f"manifest rows: {len(manifest_rows)}, "
                     f"translation rows: {len(trans_by_path)}")
    if duplicates:
        problems.append(f"duplicate manifest paths: {len(duplicates)} "
                        + ", ".join(duplicates[:10]))
    else:
        out_lines.append("duplicate manifest paths: 0")
    if orphans:
        problems.append(f"orphan translation paths (not in manifest): "
                        f"{len(orphans)}: " + ", ".join(orphans[:10])
                        + (" ..." if len(orphans) > 10 else ""))
    else:
        out_lines.append("orphan translation rows: 0")

    if not meta_out.is_file():
        problems.append(f"missing meta file {meta_out}")
    elif not output.is_file():
        problems.append(f"missing table {output}")
    else:
        meta = json.loads(meta_out.read_text(encoding="utf-8"))
        current = input_hashes(manifest, rules_path, roster_path,
                               translation_dir, keep_original_path,
                               speech_overrides_path)
        if meta.get("inputs") != current:
            problems.append("stale table: input hashes do not match "
                            "(manifest, rules, roster, translation or "
                            "override file changed)")
        else:
            out_lines.append("input hashes: OK")
        with open(output, encoding="utf-8") as fh:
            header = fh.readline().rstrip("\n").split("\t")
            if header != list(HEADER):
                problems.append(f"table header mismatch: {header}")
            data = [line.rstrip("\n").split("\t")
                    for line in fh if line.strip()]
        if meta.get("row_count") != len(manifest_rows):
            problems.append(f"row count mismatch: table/meta "
                            f"{meta.get('row_count')} vs manifest "
                            f"{len(manifest_rows)}")
        if len(data) != len(manifest_rows):
            problems.append(f"table rows {len(data)} != manifest rows "
                            f"{len(manifest_rows)}")
        empty_dur = sum(1 for r in data if len(r) < 6 or not r[5].strip())
        if empty_dur:
            problems.append(f"{empty_dur} rows without a duration")
        else:
            out_lines.append(f"table rows: {len(data)} (all durations present)")
    return (not problems), out_lines, problems


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def print_report(report: Report, output: Path) -> None:
    print(f"table: {report.rows} rows -> {output}")
    print(f"durations measured with ffprobe: {report.measured}")
    print("rows per speaker (speech / nonspeech / unknown):")
    for speaker in sorted(report.per_speaker):
        per = report.per_speaker[speaker]
        print(f"  {speaker:<16} {per['speech']:>6} / {per['nonspeech']:>6} / "
              f"{per['unknown']:>6}")
    print(f"manifest files without a translation row: {report.no_translation}"
          + ("  " + ", ".join(f"{k}={v}" for k, v in
                              sorted(report.no_translation_by_speaker.items()))
             if report.no_translation_by_speaker else ""))
    print(f"speech overrides applied: {report.speech_overrides_applied}")
    if report.speech_overrides_missing:
        print("unknown speech override paths (typo?): "
              + ", ".join(report.speech_overrides_missing))
    print(f"orphan translation rows (path not in manifest): {len(report.orphans)}")
    for p in report.orphans[:10]:
        print(f"  {p}")
    if len(report.orphans) > 10:
        print(f"  ... and {len(report.orphans) - 10} more")
    print(f"duplicate manifest paths: {len(report.duplicates)}")
    print(f"stray translation lines skipped: {report.strays}")
    for ex in report.stray_examples:
        print(f"  {ex}")
    print(f"total original duration: {report.total_duration:.3f} s")
    print("rule hits (applied):")
    for rule, count in sorted(report.rule_hits, key=lambda kv: kv[0].idx):
        print(f"  [{rule.idx}] {rule.pattern_type} {rule.pattern[:60]}... "
              f"-> {rule.rule}: {count}")
    if report.unknown_paths:
        print(f"unknown rows (no translation, no rule): {len(report.unknown_paths)}; "
              "listed in the table, never guessed")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="mapping.lines",
                                     description=__doc__.splitlines()[0])
    parser.add_argument("--check", action="store_true",
                        help="verify the existing table against its inputs; "
                             "exit 1 if stale, missing or inconsistent")
    args = parser.parse_args(argv)

    if args.check:
        ok, out_lines, problems = check(MANIFEST, TRANSLATION_DIR, RULES,
                                        ROSTER, OUTPUT, META,
                                        keep_original_path=KEEP_ORIGINAL,
                                        speech_overrides_path=SPEECH_OVERRIDES)
        for line in out_lines:
            print(f"check: {line}")
        if problems:
            for p in problems:
                print(f"PROBLEM: {p}")
            return 1
        print("check: OK")
        return 0

    report = build(MANIFEST, TRANSLATION_DIR, RULES, ROSTER, INPUT_ROOT,
                   OUTPUT, META, keep_original_path=KEEP_ORIGINAL,
                   speech_overrides_path=SPEECH_OVERRIDES)
    print_report(report, OUTPUT)
    return 0


if __name__ == "__main__":
    sys.exit(main())
