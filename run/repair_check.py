"""Repair round R1: the hard checks of the authoring files (what a new variant must satisfy before it may be rendered).

    python -m run.repair_check translation/repair_r1/engineer.tsv [more files ...]
    python -m run.repair_check --all                      # every file under translation/repair_r1/

A row is accepted only if (errors are hard, warnings are shown):
  10 unique variants (not only different in punctuation), no brackets / ellipses / ALL CAPS in the words;
  the same sentence count in every variant, tag groups of both sets in the Drama 3 vocabulary, the two sets different;
  at most 4.5 syllables per second of the ENGLISH original (the original LOW limit; a line that was already REVIEW keeps its own rate, max 5.5);
  none of the words Drama 3 missed in >= 8 of 10 old takes, none with pron_dictionary verdict SWAP (RISK only warns);
  no variant equals ANOTHER line of the same speaker (final, accepted or open), and no two authored lines of a speaker share their v1.
"""

from __future__ import annotations

import argparse
import collections
import csv
import re
import sys
from pathlib import Path

from run import repair_format as rf

LOW_LIMIT = 4.5          # syllables per second: the "LOW" timing risk of the translation tables
MAX_LIMIT = 5.5          # the highest "REVIEW" rate that was ever accepted
WSTATS_MIN = 20          # measured evidence: at least this many of our own takes contain the word
WSTATS_ERROR = 0.35      # heard in at most this share of them: the word is forbidden
WSTATS_WARN = 0.55       # ... a warning up to this share
MISSED_FORBIDDEN = 8     # a word missed in this many of the 10 planned takes is not used (Drama 3 cannot say it)
_TAGS = re.compile(r"\[[^\]]*\]")


def allowed_tags() -> set[str]:
    """Every square-bracket tag of the Drama 3 vocabulary and event list."""
    from pipeline import drama3_tags
    return {t for t, *_ in drama3_tags.VOCABULARY} | {t for t, _ in drama3_tags.EVENTS if t.startswith("[")}


def _is_name(entry) -> bool:
    """A character name (pron_dictionary evidence NAME): the ASR often mishears it even when Drama 3 says it right, so it is exempt."""
    return bool(entry) and len(entry) > 2 and entry[2] == "NAME"


def limit_for(current_rate: float | None) -> float:
    return LOW_LIMIT if not current_rate or current_rate <= LOW_LIMIT else min(current_rate, MAX_LIMIT)


def check_row(row: dict, ctx: dict) -> list[str]:
    """Hard errors of one authoring row; ``ctx`` = dur, current_rate, missed {word: n}, other_texts {norm}, dict {word: (verdict, p)},
    allowed_tags, and optionally allow = the owner-mandated words exempt from the per-word errors."""
    errs: list[str] = []
    allow = ctx.get("allow") or ()
    variants = row.get("variants", [])
    if len(variants) != rf.VARIANTS:
        errs.append(f"need exactly 10 variants (got {len(variants)})")
    norms = [rf.norm(v) for v in variants]
    if len(set(norms)) != len(norms) or "" in norms:
        errs.append("variants must be unique (compared by their words, not punctuation)")
    for i, v in enumerate(variants, 1):
        if "[" in v or "]" in v:
            errs.append(f"variant {i} contains a bracket (tags go to tags1/tags2)")
        if "…" in v or "..." in v:
            errs.append(f"variant {i} contains an ellipsis")
        for w in re.findall(r"[A-Za-zÁÉÍÓÖŐÚÜŰáéíóöőúüű]+", v):
            if len(w) > 2 and w.isupper():
                errs.append(f"variant {i} uses ALL CAPS ('{w}'); use [shouting]")
    counts = {len(rf.sentences(v)) for v in variants}
    if len(counts) > 1:
        errs.append(f"variants have different sentence counts {sorted(counts)}")
    n = counts.pop() if len(counts) == 1 else None
    for key in ("tags1", "tags2"):
        groups = row.get(key, [])
        if n is not None and len(groups) != n:
            errs.append(f"{key} has {len(groups)} groups but the variants have {n} sentence(s)")
        for g in groups:
            found = _TAGS.findall(g)
            if re.sub(r"\[[^\]]*\]", "", g).strip():
                errs.append(f"{key}: '{g}' holds text outside the brackets")
            for t in found:
                if t not in ctx["allowed_tags"]:
                    errs.append(f"{key}: unknown tag {t}")
            if len(found) > 3:
                errs.append(f"{key}: more than 3 tags in one group ('{g}')")
    if row.get("tags1") == row.get("tags2"):
        errs.append("tags1 and tags2 must differ")
    dur = ctx.get("dur")
    if dur:
        limit = limit_for(ctx.get("current_rate"))
        if ctx.get("max_rate"):                                     # --max-rate only relaxes the limit, never tightens it
            limit = max(limit, float(ctx["max_rate"]))
        for i, v in enumerate(variants, 1):
            rate = rf.syllables(v) / dur
            if rate > limit:
                errs.append(f"variant {i}: {rate:.2f} syllables/s > {limit:.1f} (original {dur:.2f} s)")
    for i, v in enumerate(variants, 1):
        for w in dict.fromkeys(rf.norm(v).split()):
            if w in allow:                                          # the owner mandated the word: warn, never error
                continue
            if ctx["missed"].get(w, 0) >= MISSED_FORBIDDEN and not _is_name(ctx["dict"].get(w)):
                errs.append(f"variant {i}: word '{w}' was missed in {ctx['missed'][w]}/10 old takes (Drama 3 cannot say it)")
            n, h = ctx.get("wstats", {}).get(w, (0, 0))
            if n >= WSTATS_MIN and h / n <= WSTATS_ERROR and not _is_name(ctx["dict"].get(w)):
                errs.append(f"variant {i}: word '{w}' was heard in only {h}/{n} of OUR takes ({h / n:.0%}): Drama 3 cannot say it")
            if (ctx["dict"].get(w) or ("",))[0] == "SWAP" and not (n >= 50 and h / n >= 0.7):      # our own measurement over 50+ takes beats the old verdict
                errs.append(f"variant {i}: word '{w}' has pron_dictionary verdict SWAP")
        if norms[i - 1] in ctx["other_texts"]:
            errs.append(f"variant {i} repeats another line of the speaker")
    return errs


def warnings(row: dict, ctx: dict) -> list[str]:
    out = []
    for i, v in enumerate(row.get("variants", []), 1):
        for w in dict.fromkeys(rf.norm(v).split()):
            verdict = ctx["dict"].get(w)
            if verdict and verdict[0] == "RISK":
                out.append(f"variant {i}: word '{w}' is RISK (p={verdict[1]})")
            n, h = ctx.get("wstats", {}).get(w, (0, 0))
            if n >= WSTATS_MIN and WSTATS_ERROR < h / n <= WSTATS_WARN:
                out.append(f"variant {i}: word '{w}' was heard in {h}/{n} of our takes ({h / n:.0%}): unreliable")
    if not row.get("note"):
        out.append("no note (why these variants / tags)")
    return out


def _load_dict(path: Path) -> dict[str, tuple[str, str]]:
    out = {}
    if Path(path).is_file():
        for r in csv.DictReader(Path(path).open(encoding="utf-8"), delimiter="\t"):
            out[r["word"].strip().lower()] = (r.get("verdict", ""), r.get("p_measured", ""), r.get("evidence", ""))
    return out


def contexts(rows_by_id: dict, speaker_texts: dict, dossier: dict, dictionary: dict, tags: set, wstats: dict | None = None,
             allow=frozenset(), max_rate: float | None = None) -> dict[str, dict]:
    """{id: ctx} for every authored id: the dossier facts plus the texts of all OTHER lines of the same speaker."""
    out = {}
    for cid, d in dossier.items():
        dur = float(d["dur"]) if d.get("dur") else None
        cur = rf.syllables(d.get("hu", "")) / dur if dur else None
        missed = {}
        for part in (d.get("missed") or "").split(";"):
            if ":" in part:
                w, n = part.rsplit(":", 1)
                missed[w] = int(n)
        own = rf.norm(d.get("hu", ""))
        others = {t for t, ids in speaker_texts.get(d["speaker"], {}).items() if t and (t != own or len(ids) > 1) and any(i != cid for i in ids)}
        out[cid] = {"dur": dur, "current_rate": cur, "missed": missed, "other_texts": others, "dict": dictionary, "allowed_tags": tags,
                    "wstats": wstats or {}, "allow": allow, "max_rate": max_rate}
    return out


def check_files(files: list[Path], dossier_dir: Path, lines_tsv: Path, dict_path: Path, allow=frozenset(),
                max_rate: float | None = None) -> tuple[int, int, int]:
    """Check the files against the real data; prints problems; returns (rows, errors, warnings).
    ``allow`` = the words the owner mandated (exempt from the per-word errors, the warnings stay).
    ``max_rate`` = the owner's syllable-rate ceiling (relaxes LOW_LIMIT for every row when it is higher)."""
    dossier = {}
    for f in Path(dossier_dir).glob("*.tsv"):
        for r in csv.DictReader(f.open(encoding="utf-8"), delimiter="\t"):
            dossier[r["id"]] = r
    from run.tts_batch import read_rows, row_key
    speaker_texts: dict[str, dict[str, list[str]]] = collections.defaultdict(lambda: collections.defaultdict(list))
    for r in read_rows(lines_tsv):
        k = row_key(r)
        if k and r.get("rule") == "tts" and r.get("category") == "speech":
            speaker_texts[r["speaker"]][rf.norm(r.get("hungarian", ""))].append(k)
    from run import repair_wordstats
    ctxs = contexts({}, speaker_texts, dossier, _load_dict(dict_path), allowed_tags(),
                    repair_wordstats.load(Path(dossier_dir).parent / "word_stats.tsv"), allow=allow, max_rate=max_rate)
    n_rows = n_err = n_warn = 0
    firsts: dict[tuple[str, str], str] = {}
    seen: set[str] = set()
    for f in files:
        for row in rf.read(f):
            n_rows += 1
            cid = row["id"]
            problems = []
            if cid not in ctxs:
                problems.append("id is not an open reject in the dossier")
            else:
                problems += check_row(row, ctxs[cid])
                key = (dossier[cid]["speaker"], rf.norm(row["variants"][0]) if row["variants"] else "")
                if key[1] and key in firsts and firsts[key] != cid:
                    problems.append(f"v1 repeats the v1 of {firsts[key]}")
                firsts.setdefault(key, cid)
            if cid in seen:
                problems.append("id authored twice")
            seen.add(cid)
            for p in problems:
                n_err += 1
                print(f"ERROR {f.name} {cid}: {p}")
            if cid in ctxs:
                for w in warnings(row, ctxs[cid]):
                    n_warn += 1
                    print(f"warn  {f.name} {cid}: {w}")
    return n_rows, n_err, n_warn


def main(argv=None) -> int:
    from common import paths
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("files", nargs="*", type=Path)
    ap.add_argument("--all", action="store_true")
    ap.add_argument("--dossier", type=Path, default=paths.STATE / "repair" / "r1" / "dossier")
    ap.add_argument("--dict", type=Path, default=Path(__file__).resolve().parents[1] / "mapping" / "pron_dictionary.tsv",
                    help="the pronunciation dictionary to check against (the r1 authoring texts use a frozen copy)")
    ap.add_argument("--allow", action="append", default=[], metavar="WORD[,WORD...]",
                    help="owner-mandated words exempt from the per-word errors (comma separated, may be given several times)")
    ap.add_argument("--max-rate", type=float, default=None, metavar="X",
                    help="syllables per second: relax the per-variant limit to at least X (never tightens it)")
    args = ap.parse_args(argv)
    files = list(args.files)
    if args.all:
        files += sorted((Path(__file__).resolve().parents[1] / "translation" / "repair_r1").glob("*.tsv"))
    allow = {w for group in args.allow for w in (rf.norm(part) for part in group.split(",")) if w}
    rows, errs, warns = check_files(files, args.dossier, paths.STATE / "lines.tsv", args.dict, allow, max_rate=args.max_rate)
    print(f"{rows} rows, {errs} errors, {warns} warnings")
    return 1 if errs else 0


if __name__ == "__main__":
    sys.exit(main())
