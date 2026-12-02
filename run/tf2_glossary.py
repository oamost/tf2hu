"""Official Hungarian TF2 terms, built from the game's own localization (``tf_english.txt`` / ``tf_hungarian.txt``).

The line review (``run.emotion_tags``) and every rewrite use these terms, so classes, weapons and buildings keep
the names the Hungarian game uses.  ``d3_safe`` is ``no`` when a word of the term has P(Drama 3 right) < 0.6 in
``state/review/d3_pronunciation.tsv`` (then the note names the word).

    python -m run.tf2_glossary   ->  mapping/tf2_glossary_hu.tsv  (english, hungarian, d3_safe, note)
"""
from __future__ import annotations

import csv
import os
import re
import tempfile
from pathlib import Path

from common import paths

PREFIXES = ("tf_class_name_", "tf_weapon_", "tf_object_", "tf_gamemode_", "tf_halloween_", "tf_mvm_", "tf_ubercharge", "tf_sapper")
MAX_LEN = 40
OUT = paths.ROOT / "mapping" / "tf2_glossary_hu.tsv"
PAIR = re.compile(r'^\s*"([^"]+)"\s+"((?:[^"\\]|\\.)*)"', re.M)
WORD = re.compile(r"[a-záéíóöőúüű]+")


def parse(text: str) -> dict[str, str]:
    """``"key" "value"`` pairs of a Source localization file, keys lowercased."""
    return {m.group(1).lower(): m.group(2) for m in PAIR.finditer(text)}


def read(path: Path) -> str:
    raw = Path(path).read_bytes()
    return raw.decode("utf-16" if raw[:2] in (b"\xff\xfe", b"\xfe\xff") else "utf-8", errors="replace")


def build(en: dict[str, str], hu: dict[str, str], p_map: dict[str, float]) -> list[dict[str, str]]:
    rows: dict[str, dict[str, str]] = {}
    for key, english in en.items():
        hungarian = hu.get(key)
        if not hungarian or not key.startswith(PREFIXES) or len(english) > MAX_LEN or "%" in english or "\\" in english:
            continue
        if english in rows or english.lower() == hungarian.lower():
            continue
        risky = [f"{w} {round(100 * p_map[w])}%" for w in WORD.findall(hungarian.lower()) if p_map.get(w, 1.0) < 0.6]
        rows[english] = {"english": english, "hungarian": hungarian, "d3_safe": "no" if risky else "yes",
                         "note": "; ".join(risky)}
    return sorted(rows.values(), key=lambda r: r["english"].lower())


def main() -> int:
    from run import d3_lexicon
    res = Path("/game/Steam/steamapps/common/Team Fortress 2/tf/resource")
    try:
        res = paths.game_root() / "tf" / "resource"
    except Exception:
        pass
    rows = build(parse(read(res / "tf_english.txt")), parse(read(res / "tf_hungarian.txt")), d3_lexicon.load())
    fd, tmp = tempfile.mkstemp(dir=OUT.parent, suffix=".tmp")
    with os.fdopen(fd, "w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=("english", "hungarian", "d3_safe", "note"), delimiter="\t", lineterminator="\n")
        w.writeheader()
        w.writerows(rows)
    os.replace(tmp, OUT)
    print(f"glossary: {len(rows)} terms ({sum(r['d3_safe'] == 'no' for r in rows)} risky) -> {OUT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
