"""Emotion alternatives for the pipeline v3 takes (owner: every unique Drama 3 line gets 2 alternative tag sets).

The words never change: only the emotion tags do, so the same take can be compared with a different reading of the line.
Loudness tags (``[shouting]``/``[screaming]``/``[emphasis]``) follow the ENGLISH waveform (run.tag_intensity), so they must
stay exactly as they are in an alternative.

    python -m run.emotion_alts prep   [--chunk 200]   # state/review/emotion_alts/in/chunk_NNN.tsv  (input for the LLM)
    python -m run.emotion_alts apply                  # in/ + out/ -> mapping/emotion_alts.tsv + rejected.tsv

A chunk row: key (sha1(text_a)[:12]), speaker, english (official line), hungarian, text_a (current tags), cue.
The LLM writes ``state/review/emotion_alts/out/chunk_NNN.tsv`` with ``key, alt1, alt2``; ``apply`` validates every
alternative against its ``text_a`` (run ``validate_alt``) and keeps only the valid ones.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import os
import re
from pathlib import Path

from common import paths
from pipeline.drama3_tags import EVENTS
from run.emotion_tags import ALLOWED, MAX_TAGS, cue_text

ROOT = paths.STATE / "review" / "emotion_alts"
TABLE = paths.ROOT / "mapping" / "emotion_alts.tsv"
LOUD_TAGS = {"shouting", "screaming", "emphasis"}   # delivery tags: they follow the English waveform, never rewritten here
EVENT_TAGS = {tag.strip("[]") for tag, _ in EVENTS}  # sounds (laughs, sighs ...): part of the content, never rewritten here
FIXED_TAGS = LOUD_TAGS | EVENT_TAGS
TAG = re.compile(r"\[([^\]]+)\]")
GROUP = re.compile(r"(?:\[[^\]]+\]\s*)+")
TOKEN = re.compile(r"\[[^\]]+\]|[^\[\]]+")


def key(text: str) -> str:
    """The table key of a Drama 3 text: sha1 of the exact text, 12 hex chars."""
    return hashlib.sha1((text or "").encode("utf-8")).hexdigest()[:12]


def _words(text: str) -> str:
    return " ".join((text or "").split())


# ---------------------------------------------------------------- segments and validation
def parse_segments(text: str) -> list[tuple[list[str], str]]:
    """``[angry][shouting] Maga gyilkos. [calm] Rendben.`` -> ``[(["angry","shouting"], "Maga gyilkos."), (["calm"], "Rendben.")]``.
    Speaker markers (``<blutarch>``) stay part of the words; text before the first tag group joins the first segment's words."""
    segments: list[tuple[list[str], str]] = []
    tags: list[str] = []
    prefix = ""
    for tok in TOKEN.findall(text or ""):
        if tok.startswith("["):
            tags.append(tok[1:-1].strip().lower())
            continue
        word = _words(tok)
        if not word:
            continue
        if not tags and not segments:            # leading words (a speaker marker) wait for the first tag group
            prefix = word
            continue
        segments.append((tags, _words(f"{prefix} {word}")))
        prefix, tags = "", []
    if tags:
        segments.append((tags, prefix))
    elif prefix:
        segments.append(([], prefix))
    return segments


def validate_alt(main: str, alt: str, others: list[str] = ()) -> str | None:
    """None when ``alt`` is a valid alternative of ``main``: same segment count and words, valid tags, identical loudness
    tags per segment, at least one emotion tag changed, and not equal to ``main`` or to any text in ``others``."""
    alt = (alt or "").strip()
    if not alt:
        return "empty alternative"
    if _words(alt) == _words(main):
        return "same as main"
    if any(_words(alt) == _words(o) for o in others if o):
        return "same as the other alternative"
    msegs, asegs = parse_segments(main), parse_segments(alt)
    if not msegs:
        return "no main text"
    if len(msegs) != len(asegs):
        return f"segment count {len(asegs)} != {len(msegs)}"
    changed = False
    for i, ((mtags, mwords), (atags, awords)) in enumerate(zip(msegs, asegs), start=1):
        if mwords != awords:
            return f"words differ in segment {i}"
        if len(atags) > MAX_TAGS:
            return f"too many tags in segment {i}"
        unknown = [t for t in atags if t not in ALLOWED]
        if unknown:
            return f"unknown tag [{unknown[0]}]"
        if sorted(t for t in atags if t in LOUD_TAGS) != sorted(t for t in mtags if t in LOUD_TAGS):
            return f"loudness tag differs in segment {i}"
        if sorted(t for t in atags if t in EVENT_TAGS) != sorted(t for t in mtags if t in EVENT_TAGS):
            return f"event tag differs in segment {i}"
        if sorted(t for t in atags if t not in FIXED_TAGS) != sorted(t for t in mtags if t not in FIXED_TAGS):
            changed = True
    return None if changed else "no emotion tag differs"


def rebuild(main: str, spec: str) -> str | None:
    """The compact form of an alternative -> the full text.  ``spec`` lists the emotion tags per segment: segments split by ``;``,
    tags inside a segment by ``,``, ``-`` keeps the emotion tags of the main text (``upset;sad``, ``-;worried,confused``).  The words,
    speaker markers, loudness tags and sound tags of ``main`` stay exactly as they are.  None: wrong segment count / no tag groups."""
    groups = list(GROUP.finditer(main or ""))
    parts = [p.strip() for p in (spec or "").split(";")]
    if not groups or len(groups) != len(parts) or len(groups) != len(parse_segments(main)):
        return None
    out, last = [], 0
    for m, part in zip(groups, parts):
        tags = TAG.findall(m.group(0))
        fixed = [t for t in tags if t.strip().lower() in FIXED_TAGS]
        emotions = [t for t in tags if t.strip().lower() not in FIXED_TAGS] if part in ("", "-") else [x.strip() for x in part.split(",") if x.strip()]
        lead = m.group(0)[len(m.group(0).rstrip()):]        # the whitespace after the tag group
        out.append(main[last:m.start()] + "".join(f"[{t}]" for t in emotions + fixed) + lead)
        last = m.end()
    return "".join(out) + main[last:]


# ---------------------------------------------------------------- sources
def load_rows() -> dict[str, dict]:
    """The v3 line table, keyed by row id: the same rows run.v3_main._load_rows builds (speech + rule tts, text_a current)."""
    from run.tts_batch import read_rows, row_key
    from run.v3_plan import load_swaps, merge_texts, select_rows
    rows = select_rows(read_rows(paths.STATE / "lines.tsv"))
    merged = merge_texts(rows, load_swaps(paths.ROOT / "mapping" / "pron_swaps.tsv"))
    return {row_key(r): {**r, "id": row_key(r)} for r in merged}


def load_official() -> dict[str, str]:
    """path -> official English (state/tf2_phonemes_en.tsv); missing table -> {}."""
    from run.tts_batch import read_rows
    table = paths.STATE / "tf2_phonemes_en.tsv"
    if not table.is_file():
        return {}
    return {(r.get("path") or "").strip(): (r.get("english") or "").strip() for r in read_rows(table) if r.get("path")}


def load_cues() -> dict[str, dict]:
    """id -> emotion cue row (state/review/emotion_cues.tsv); missing table -> {}."""
    from run.tts_batch import read_rows
    table = paths.STATE / "review" / "emotion_cues.tsv"
    return {r["id"]: r for r in read_rows(table)} if table.is_file() else {}


# ---------------------------------------------------------------- prep / apply
def prep(out_dir: Path, chunk: int = 200) -> int:
    """Write ``<out_dir>/in/chunk_NNN.tsv``: one row per unique text_a (normal and MvM lines), speakers alphabetical."""
    rows = load_rows()
    from run.v3_plan import mvm_sources
    twins = set(mvm_sources(list(rows.values())))        # MvM lines with a normal twin are derived, never synthesised: no alternatives needed
    rows = {k: r for k, r in rows.items() if r.get("id") not in twins}
    official, cues = load_official(), load_cues()
    ordered = sorted(rows.values(), key=lambda r: ((r.get("speaker") or ""), (r.get("id") or "")))
    unique: dict[str, list] = {}                 # text_a -> [speaker, english, hungarian, cue]
    for r in ordered:
        text = (r.get("text_a") or r.get("tts_text") or "").strip()
        if not text:
            continue
        rec = unique.setdefault(text, [r.get("speaker") or "", "", r.get("hungarian") or "", ""])
        if not rec[1]:
            rec[1] = official.get((r.get("path") or "").strip(), "")
        if not rec[3] and r.get("id") in cues:
            rec[3] = cue_text(cues[r["id"]])
    out = Path(out_dir) / "in"
    out.mkdir(parents=True, exist_ok=True)
    for old in out.glob("chunk_*.tsv"):
        old.unlink()
    rows_out = [[key(text), rec[0], rec[1], rec[2], text, rec[3]] for text, rec in unique.items()]
    n = 0
    for c in range(0, len(rows_out), chunk):
        tmp = out / f"chunk_{c // chunk:03d}.tsv.tmp"
        with tmp.open("w", encoding="utf-8", newline="") as fh:
            w = csv.writer(fh, delimiter="\t", lineterminator="\n")
            w.writerow(["key", "speaker", "english", "hungarian", "text_a", "cue"])
            w.writerows(rows_out[c:c + chunk])
        os.replace(tmp, out / f"chunk_{c // chunk:03d}.tsv")
        n += 1
    return n


def apply(in_dir: Path, out_dir: Path, table_path: Path) -> dict[str, int]:
    """``<in_dir>/chunk_*.tsv`` (keys) + ``<out_dir>/out/chunk_*.tsv`` (key, alt1, alt2) -> ``table_path`` (text_a, alt1, alt2)
    with the valid alternatives only, and ``<out_dir>/rejected.tsv`` (key, text_a, alt, reason)."""
    from run.tts_batch import read_rows
    texts: dict[str, str] = {}
    by_chunk: dict[str, list[str]] = {}
    for f in sorted(Path(in_dir).glob("chunk_*.tsv")):
        by_chunk[f.name] = []
        for r in read_rows(f):
            if (r.get("key") or "").strip():
                texts.setdefault(r["key"].strip(), r.get("text_a") or "")
                by_chunk[f.name].append(r["key"].strip())
    props: dict[str, tuple[str, str]] = {}

    def expand(k: str, alt: str) -> str:
        """A compact alternative (no tag brackets: ``upset;sad``) -> the full text; a full text stays."""
        alt = (alt or "").strip()
        if alt and "[" not in alt:
            return rebuild(texts.get(k, ""), alt) or f"(bad compact form: {alt})"
        return alt

    for f in sorted((Path(out_dir) / "out").glob("chunk_*.tsv")):
        for r in read_rows(f):
            k = (r.get("key") or "").strip()
            if not k and (r.get("n") or "").strip().isdigit():          # the LLM names a line by its number inside the chunk
                keys = by_chunk.get(f.name, [])
                n = int(r["n"].strip())
                k = keys[n - 1] if 1 <= n <= len(keys) else ""
            if k:
                props.setdefault(k, (expand(k, r.get("alt1")), expand(k, r.get("alt2"))))
    counts = {"ok": 0, "partial": 0, "rejected": 0, "missing": 0}
    good: dict[str, tuple[str, str]] = {}
    rejected: list[list[str]] = []

    def check(k: str, text_a: str, which: str, alt: str, others: list[str]) -> str | None:
        reason = validate_alt(text_a, alt, others)
        if reason:
            rejected.append([k, text_a, which, reason])
        return reason

    for k, text_a in texts.items():
        if k not in props:
            counts["missing"] += 1
            continue
        alt1, alt2 = props[k]
        valid = []
        if alt1 and check(k, text_a, "alt1", alt1, []) is None:
            valid.append(alt1)
        if alt2 and check(k, text_a, "alt2", alt2, [alt1] if alt1 else []) is None:
            valid.append(alt2)
        if len(valid) == 2:
            counts["ok"] += 1
            good[text_a] = (valid[0], valid[1])
        elif len(valid) == 1:
            counts["partial"] += 1
            good[text_a] = (valid[0], "")
        else:
            counts["rejected"] += 1
            if not alt1 and not alt2:
                rejected.append([k, text_a, "", "empty alternative"])
    table_path = Path(table_path)
    table_path.parent.mkdir(parents=True, exist_ok=True)
    lines = ["text_a\talt1\talt2"] + [f"{t}\t{a1}\t{a2}" for t, (a1, a2) in sorted(good.items())]
    tmp = table_path.with_name(table_path.name + ".tmp")
    tmp.write_text("\n".join(lines) + "\n", encoding="utf-8")
    os.replace(tmp, table_path)
    rej = Path(out_dir) / "rejected.tsv"
    with rej.open("w", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh, delimiter="\t", lineterminator="\n")
        w.writerow(["key", "text_a", "alt", "reason"])
        w.writerows(rejected)
    return counts


def coverage(rows: dict, alts: dict) -> tuple[int, int, list[str]]:
    """(texts that have both alternatives or cannot carry any, unique texts that get a Drama 3 take, up to 20 missing examples).
    MvM lines with a normal twin are derived, not synthesised: they do not count (same rule as ``prep``)."""
    from run.v3_plan import mvm_sources
    twins = set(mvm_sources(list(rows.values())))
    texts = sorted({(r.get("text_a") or r.get("tts_text") or "").strip() for r in rows.values() if r.get("id") not in twins} - {""})
    missing = []
    for t in texts:
        a = alts.get(t)
        if GROUP.search(t) and not (a and a[0] and a[1]):
            missing.append(t)
    return len(texts) - len(missing), len(texts), missing[:20]


def load_alts(table_path: Path) -> dict[str, tuple[str, str]]:
    """text_a -> (alt1, alt2); missing entries are empty strings, a missing table gives {}."""
    from run.tts_batch import read_rows
    if not Path(table_path).is_file():
        return {}
    return {(r.get("text_a") or ""): ((r.get("alt1") or ""), (r.get("alt2") or "")) for r in read_rows(table_path)}


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("step", choices=("prep", "apply"))
    parser.add_argument("--chunk", type=int, default=200)
    args = parser.parse_args(argv)
    if args.step == "prep":
        print(f"chunks: {prep(ROOT, args.chunk)} -> {ROOT / 'in'}")
        return 0
    counts = apply(ROOT / "in", ROOT, TABLE)
    print(f"table {TABLE}: {counts}")
    return 1 if counts["rejected"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
