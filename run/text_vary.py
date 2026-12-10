"""Per-line text variety of the not-yet-generated v3 lines (owner 2026-12-10): the "ágyú" sentry gag and a reworded take of the lines
whose words repeat themselves (a repeated word is what the reviewer hears as machine-like).

    python -m run.text_vary prep     # state/review/vary/in.tsv (n, ids, english, text_a) of the lines that word-repeat or contain "ágyú"
    python -m run.text_vary apply    # reads state/review/vary/out.tsv, rewrites translation/*.tsv + mapping/emotion_alts.tsv

A decision file lists only the lines whose words change: ``n`` TAB ``segment 1 | segment 2`` - the words of the tag groups in order.
Rows that are not listed keep their words; every row then gets the sentry prefix on its "ágyú" words.
Lines of batches that already started (variants.json) are never touched.
"""
from __future__ import annotations

import argparse
import csv
import os
import re
from collections import Counter
from pathlib import Path

from common import paths
from run import emotion_alts

GROUP = re.compile(r"(?:\[[^\]]+\]\s*)+")            # one tag group = consecutive [tags] plus their trailing whitespace
MARKER = re.compile(r"<[^>]*>")
SUFFIX_MAX = 4                                        # a short remainder is an inflection ("ágyút", "ágyúmnál"), a long one a new compound part
INTERJECTIONS = frozenset("ha he hi ho hú hah haha hehe hihi hoho da la na ó á".split())
LETTER = "A-Za-zÁÉÍÓÖŐÚÜŰáéíóöőúüű"
AGYU = re.compile(rf"(?<![{LETTER}])([áÁ][gG][yY][úÚ])([{LETTER}]*)")


def _root() -> Path:
    return paths.STATE / "review" / "vary"


# ---------------------------------------------------------------- sentry
def sentry(text: str) -> str:
    """``ágyú`` -> ``őrgépágyú`` at the start of every word, case kept; ``ágyú`` inside a word (``gépágyú``) is left alone."""
    def repl(m: re.Match) -> str:
        core, rest = m.group(1), m.group(2)
        if core.isupper():
            prefix, core = "ŐRGÉP", "ÁGYÚ"
        elif core[0].isupper():
            prefix, core = "Őrgép", "ágyú"
        else:
            prefix, core = "őrgép", "ágyú"
        return prefix + core + ("-" + rest if len(rest) > SUFFIX_MAX else rest)
    return AGYU.sub(repl, text or "")


# ---------------------------------------------------------------- reword
def _words(text: str) -> str:
    return " ".join((text or "").split())


def _groups(text: str) -> list[re.Match]:
    return list(GROUP.finditer(text or ""))


def reword(text: str, segments: list[str]) -> str:
    """Replace the words of every tag group by ``segments[i]``; tags and speaker markers stay exactly. A text without tags takes one segment.
    Raises ValueError when the segment count does not fit the tag groups."""
    text = text or ""
    segs = [_words(s) for s in segments]
    groups = _groups(text)
    if not groups:
        if len(segs) != 1:
            raise ValueError(f"{len(segs)} segments for a text without tags")
        lead = re.match(rf"\s*(?:{MARKER.pattern}\s*)*", text).group(0)
        trail = text[len(text.rstrip()):]
        return lead + segs[0] + trail
    if len(segs) != len(groups):
        raise ValueError(f"{len(segs)} segments for {len(groups)} tag groups")
    out, last = [], 0
    for k, m in enumerate(groups):
        end = groups[k + 1].start() if k + 1 < len(groups) else len(text)
        words = text[m.end():end]
        body = words.rstrip()
        out.append(text[last:m.end()] + segs[k] + words[len(body):])
        last = end
    return "".join(out) + text[last:]


def plain(text: str) -> str:
    """The spoken line without [tags] (speaker markers kept), single spaces: the ``hungarian`` column."""
    return " ".join(re.sub(r"\[[^\]]*\]", " ", text or "").split())


# ---------------------------------------------------------------- repeated
def repeated(text: str) -> bool:
    """True when the spoken words contain the same word twice in a row or the same word three times (interjections ignored)."""
    spoken = re.sub(r"\[[^\]]*\]", " ", text or "")
    spoken = MARKER.sub(" ", spoken).lower()
    spoken = [w for w in re.sub(r"[^\w\s]", " ", spoken).split()]
    if any(a == b and a not in INTERJECTIONS for a, b in zip(spoken, spoken[1:])):
        return True
    return any(c >= 3 for w, c in Counter(x for x in spoken if x not in INTERJECTIONS).items())


def needs_vary(text: str) -> bool:
    return repeated(text) or sentry(text) != text


# ---------------------------------------------------------------- sources
def todo_texts() -> list[tuple[str, list[str], str]]:
    """[(text_a, [ids], english)] of the lines to vary in batches that have not started yet, in run order, one entry per distinct text."""
    from run import tag_intensity as ti, v3_main, v3_plan
    rows = v3_main._load_rows()
    src = ti.load_sources()
    done = paths.DATA / "v3" / "batches"
    found: dict[str, list] = {}
    for b in v3_plan.batches(list(rows.values())):
        if (done / b.id / "variants.json").is_file():
            continue
        for i in b.ids:
            text = rows[i]["text_a"]
            if needs_vary(text):
                found.setdefault(text, [[], src.get(i, "")])[0].append(i)
    return [(text, ids, english) for text, (ids, english) in found.items()]


# ---------------------------------------------------------------- prep / apply
def prep(root: Path | None = None) -> int:
    """Write ``<root>/in.tsv``: n, ids, english, text_a - one row per distinct text."""
    root = Path(root) if root is not None else _root()
    items = todo_texts()
    root.mkdir(parents=True, exist_ok=True)
    tmp = root / "in.tsv.tmp"
    with tmp.open("w", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh, delimiter="\t", lineterminator="\n")
        w.writerow(["n", "ids", "english", "text_a"])
        for n, (text, ids, english) in enumerate(items, start=1):
            w.writerow([n, " ".join(ids), english, text])
    os.replace(tmp, root / "in.tsv")
    return len(items)


def parse_out(path: Path) -> dict[int, list[str]]:
    """``n`` TAB ``segment 1 | segment 2`` -> {n: [segment 1, segment 2]}; a header, ``#`` comments and blank lines are skipped."""
    out: dict[int, list[str]] = {}
    if not Path(path).is_file():
        return out
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        line = re.sub(r"(^|\s)#.*", "", line).strip()
        if not line:
            continue
        head, _, body = line.partition("\t")
        if not head.strip().isdigit():
            continue
        out[int(head.strip())] = [_words(s) for s in body.split("|")]
    return out


def apply(root: Path | None = None, translation_dir: Path | None = None,
          alts_table: Path | None = None) -> dict[str, int]:
    """``in.tsv`` (lines) + ``out.tsv`` (new words per tag group) -> ``translation/*.tsv`` (tts_text, hungarian) and
    ``mapping/emotion_alts.tsv`` (an alternative of a changed text is reworded with the same segments)."""
    root = Path(root) if root is not None else _root()
    tdir = Path(translation_dir) if translation_dir is not None else paths.ROOT / "translation"
    atable = Path(alts_table) if alts_table is not None else paths.ROOT / "mapping" / "emotion_alts.tsv"
    in_path = root / "in.tsv"
    if not in_path.is_file():
        raise FileNotFoundError(f"{in_path} (run the prep step first)")
    decisions = parse_out(root / "out.tsv")
    counts = {"texts": 0, "reworded": 0, "sentried": 0, "ids": 0, "alts_added": 0, "alts_skipped": 0}
    plan: dict[str, str] = {}                        # id -> the new text
    changes: dict[str, tuple[str, list[str] | None]] = {}   # old text -> (new text, segments or None)
    with in_path.open(encoding="utf-8", newline="") as fh:
        for r in csv.DictReader(fh, delimiter="\t"):
            n = int(r["n"])
            old = r.get("text_a") or ""
            segs = decisions.get(n)
            counts["texts"] += 1
            new = reword(old, segs) if segs is not None else old
            if new != old:
                counts["reworded"] += 1
            fixed = sentry(new)
            if fixed != new:
                counts["sentried"] += 1
            new = fixed
            if new == old:
                continue
            changes[old] = (new, segs)
            for i in r["ids"].split():
                plan[i] = new
    # translation files (source of truth of tts_text and hungarian)
    for f in sorted(tdir.glob("*.tsv")):
        data = [ln.split("\t") for ln in f.read_text(encoding="utf-8").split("\n")]
        head = data[0]
        if "tts_text" not in head:
            continue
        ti_, ii = head.index("tts_text"), head.index("id")
        hi = head.index("hungarian") if "hungarian" in head else None
        dirty = False
        for p in data[1:]:
            new = plan.get(p[ii]) if len(p) > max(ti_, ii) else None
            if new is None:
                continue
            if p[ti_] != new:
                p[ti_], dirty = new, True
                counts["ids"] += 1
            if hi is not None and len(p) > hi:
                p[hi] = plain(new)
        if dirty:
            tmp = f.with_name(f.name + ".tmp")
            tmp.write_text("\n".join("\t".join(p) for p in data), encoding="utf-8")
            os.replace(tmp, f)
    # emotion alternatives are keyed by the exact text: the alternatives of a changed text get the same new words
    alts = emotion_alts.load_alts(atable)
    for old, (new, segs) in changes.items():
        if old not in alts:
            continue
        kept = []
        for alt in alts[old]:
            if not alt:
                kept.append("")
            elif segs is None:
                kept.append(sentry(alt))
            elif len(_groups(alt)) == len(segs):
                kept.append(sentry(reword(alt, segs)))
            else:
                counts["alts_skipped"] += 1
                kept.append("")
        alts[new] = (kept[0], kept[1])
        counts["alts_added"] += 1
    lines = ["text_a\talt1\talt2"] + [f"{t}\t{a}\t{b}" for t, (a, b) in sorted(alts.items())]
    tmp = atable.with_name(atable.name + ".tmp")
    tmp.write_text("\n".join(lines) + "\n", encoding="utf-8")
    os.replace(tmp, atable)
    return counts


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("step", choices=("prep", "apply"))
    a = ap.parse_args()
    print(prep() if a.step == "prep" else apply())
