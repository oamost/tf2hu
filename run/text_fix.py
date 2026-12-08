"""Apply reviewed Hungarian wording fixes to ``translation/*.tsv`` without losing the Drama 3 pronunciation workarounds.

A fix maps the OLD ``hungarian`` text of a line to a NEW one (every row with that text changes).  The new ``tts_text`` is built from
the line's own first tag group (or an explicit override) plus the new words; words the translators respelled for the TTS
(``Pauling`` -> ``Póling``, learned from the rows where only a word differs) are respelled again, and ``pipeline.sentence_tags.fill``
gives every further sentence its tag group.  Two-voice rows (``<speaker>`` markers) are never touched here.

    python -m run.text_fix fixes.tsv [--apply]     # fixes.tsv: old_hu TAB new_hu [TAB tags]   (dry run by default)
"""
from __future__ import annotations

import argparse
import csv
import re
from pathlib import Path

from common import paths
from pipeline.sentence_tags import fill

_TAGS = re.compile(r"\[[^\]]+\]")
_WORD = re.compile(r"[\wÁÉÍÓÖŐÚÜŰáéíóöőúüű-]+")


def _plain(tts: str) -> str:
    return re.sub(r"\s+", " ", _TAGS.sub("", re.sub(r"<[a-z_]+>", "", tts))).strip()


def build_respell(rows: list[dict]) -> dict[str, str]:
    """{written word: respelled word}, learned from rows whose Hungarian and TTS texts have the same word count."""
    votes: dict[str, dict[str, int]] = {}
    for r in rows:
        a, b = _WORD.findall(r["hungarian"]), _WORD.findall(_plain(r["tts_text"]))
        if len(a) != len(b):
            continue
        for x, y in zip(a, b):
            if x != y and x.lower() != y.lower():
                votes.setdefault(x, {}).setdefault(y, 0)
                votes[x][y] += 1
    return {x: max(v, key=v.get) for x, v in votes.items()}


def respell(text: str, mapping: dict[str, str]) -> str:
    return _WORD.sub(lambda m: mapping.get(m.group(0), m.group(0)), text)


def new_tts(old_tts: str, new_hu: str, mapping: dict[str, str], tags: str | None = None) -> str:
    """Tag group of the old line (or ``tags``) + the respelled new words, every sentence tagged."""
    first = tags if tags else (_TAGS.match(old_tts.strip()) and re.match(r"(?:\[[^\]]+\])+", old_tts.strip()).group(0)) or ""
    body = respell(new_hu, mapping)
    return fill(f"{first} {body}".strip())


def apply_fixes(rows: list[dict], fixes: dict[str, tuple[str, str | None]], mapping: dict[str, str]) -> tuple[list[str], list[str]]:
    """Fix ``rows`` in place; returns (changed ids, old texts that matched no row)."""
    changed, hit = [], set()
    for r in rows:
        fx = fixes.get(r["hungarian"])
        if fx is None:
            continue
        hit.add(r["hungarian"])
        if re.search(r"<[a-z_]+>", r["tts_text"]):
            continue
        new_hu, tags = fx
        r["tts_text"] = new_tts(r["tts_text"], new_hu, mapping, tags)
        r["hungarian"] = new_hu
        changed.append(r["id"])
    return changed, [k for k in fixes if k not in hit]


def dictionary_report(fixes: dict[str, tuple[str, str | None]], dictionary: dict[str, dict] | None = None) -> dict[str, list[str]]:
    """Words of the NEW texts that the pronunciation dictionary (mapping/pron_dictionary.tsv) does not know / marks RISK without a swap.

    Drama 3 mispronounces some Hungarian words; the dictionary holds a measured verdict per word and the swap table gives F-J takes a
    replacement.  A rewrite should stay inside known OK words: ``unknown`` words have never been measured, ``risk`` ones were mispronounced."""
    if dictionary is None:
        with (paths.ROOT / "mapping" / "pron_dictionary.tsv").open(encoding="utf-8") as fh:
            dictionary = {r["word"]: r for r in csv.DictReader(fh, delimiter="\t")}
    unknown, risk = set(), set()
    for new_hu, _ in fixes.values():
        for w in _WORD.findall(new_hu.lower()):
            row = dictionary.get(w)
            if row is None:
                unknown.add(w)
            elif row["verdict"] == "RISK":
                risk.add(w)
    return {"unknown": sorted(unknown), "risk": sorted(risk)}


def load_fixes(path: Path) -> dict[str, tuple[str, str | None]]:
    out = {}
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        parts = line.split("\t")
        if len(parts) >= 2 and parts[0] and not line.startswith("#"):
            out[parts[0]] = (parts[1], parts[2] if len(parts) > 2 and parts[2] else None)
    return out


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("fixes")
    ap.add_argument("--apply", action="store_true")
    a = ap.parse_args()
    fixes = load_fixes(Path(a.fixes))
    files = {f: [ln.split("\t") for ln in f.read_text(encoding="utf-8").split("\n")] for f in sorted((paths.ROOT / "translation").glob("*.tsv"))}
    tables = {f: d for f, d in files.items() if "tts_text" in d[0]}
    dict_rows = {f: [dict(zip(d[0], p)) for p in d[1:] if len(p) == len(d[0])] for f, d in tables.items()}
    mapping = build_respell([r for rs in dict_rows.values() for r in rs])
    total, missing = 0, set(fixes)
    for f, rs in dict_rows.items():
        changed, miss = apply_fixes(rs, fixes, mapping)
        missing &= set(miss)
        total += len(changed)
        if a.apply and changed:
            d = tables[f]
            head = d[0]
            lookup = {r["id"]: r for r in rs}
            for p in d[1:]:
                if len(p) == len(head) and p[head.index("id")] in lookup:
                    r = lookup[p[head.index("id")]]
                    p[head.index("hungarian")], p[head.index("tts_text")] = r["hungarian"], r["tts_text"]
            f.write_text("\n".join("\t".join(p) for p in d), encoding="utf-8")
    print(f"{total} rows {'changed' if a.apply else 'would change'}; {len(missing)} old texts matched nothing")
    for m in sorted(missing):
        print("  no row:", m)
    rep = dictionary_report(fixes)
    print(f"dictionary: {len(rep['unknown'])} unmeasured new words {rep['unknown']}; RISK words reused {rep['risk']}")


if __name__ == "__main__":
    main()
