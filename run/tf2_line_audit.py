"""Mechanical EN/HU contradiction flags for the TF2 Hungarian dub.

The authoritative English of every voice sound comes from the game itself
(``state/tf2_phonemes_en.tsv``, see ``run.tf2_phonemes``); ``state/english.tsv``
is a Whisper transcript and must not be used here.  This module compares that
English against the Hungarian ``tts_text`` of each speech line and flags only
cheap, objective contradictions (numbers, negation, question mark, official
terminology), so a human or an LLM only has to read the shortlist.

    python -m run.tf2_line_audit [--out PATH]

The TSV (sorted by flag count, then id) goes to
``<state>/review/line_audit.tsv`` by default.  Every check is a pure function
of its two strings and unit-testable without files.
"""

from __future__ import annotations

import argparse
import csv
import re
import sys
from functools import lru_cache
from pathlib import Path
from typing import Iterable, Sequence

REPO = Path(__file__).resolve().parents[1]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from common import paths  # noqa: E402

GLOSSARY_PATH = REPO / "mapping" / "tf2_glossary_hu.tsv"

TAG_RE = re.compile(r"\[[^\]]*\]")
MARKER_RE = re.compile(r"<[^>]*>")
WORD_RE = re.compile(r"\d+|[a-záéíóöőúüű]+(?:'[a-z]+)?", re.IGNORECASE)

EN_NUMBERS = {
    "zero": 0,
    "none": 0,
    "one": 1,
    "two": 2,
    "three": 3,
    "four": 4,
    "five": 5,
    "six": 6,
    "seven": 7,
    "eight": 8,
    "nine": 9,
    "ten": 10,
    "eleven": 11,
    "twelve": 12,
    "thirteen": 13,
    "fourteen": 14,
    "fifteen": 15,
    "sixteen": 16,
    "seventeen": 17,
    "eighteen": 18,
    "nineteen": 19,
    "twenty": 20,
    "thirty": 30,
    "forty": 40,
    "fifty": 50,
    "sixty": 60,
    "seventy": 70,
    "eighty": 80,
    "ninety": 90,
    "hundred": 100,
    "thousand": 1000,
}
# Multipliers of "a" are not counted: "a pair"/"a couple" mean exactly two.
EN_NUMBER_EXTRAS = {
    "single": 1,
    "double": 2,
    "couple": 2,
    "once": 1,
    "twice": 2,
}

HU_NUMBERS = {
    "egy": 1,
    "kettő": 2,
    "két": 2,
    "három": 3,
    "négy": 4,
    "öt": 5,
    "hat": 6,
    "hét": 7,
    "nyolc": 8,
    "kilenc": 9,
    "tíz": 10,
    "tizenegy": 11,
    "tizenkettő": 12,
    "tizenkét": 12,
    "tizenhárom": 13,
    "tizennégy": 14,
    "tizenöt": 15,
    "tizenhat": 16,
    "tizenhét": 17,
    "tizennyolc": 18,
    "tizenkilenc": 19,
    "húsz": 20,
    "harminc": 30,
    "negyven": 40,
    "ötven": 50,
    "hatvan": 60,
    "hetven": 70,
    "nyolcvan": 80,
    "kilencven": 90,
    "száz": 100,
    "ezer": 1000,
    "millió": 1000000,
}
HU_HALF_PREFIXES = ("fél", "fel")
# Case/number suffixes a spelled-out Hungarian number may carry ("kettőt", "négyen").
HU_SUFFIXES = (
    "nak",
    "nek",
    "ban",
    "ben",
    "hoz",
    "hez",
    "höz",
    "tól",
    "től",
    "val",
    "vel",
    "ként",
    "kor",
    "ra",
    "re",
    "ig",
    "en",
    "an",
    "ön",
    "tal",
    "tel",
    "t",
    "n",
)

EN_NEGATORS = {
    "not",
    "no",
    "never",
    "nothing",
    "nobody",
    "none",
    "neither",
    "nor",
    "cannot",
}
HU_NEGATORS = {
    "nem",
    "ne",
    "nincs",
    "nincsen",
    "nincsenek",
    "soha",
    "semmi",
    "senki",
    "sehol",
    "sem",
    "se",
    "sincs",
}
VOWELS = "aáeéiíoóöőuúüű"


def strip_markup(text: str) -> str:
    """Drop ``[tags]`` and ``<markers>`` and collapse whitespace."""
    without_tags = TAG_RE.sub(" ", text)
    return " ".join(MARKER_RE.sub(" ", without_tags).split())


def _words(text: str) -> list[str]:
    return [token.lower() for token in WORD_RE.findall(text)]


def _en_numbers(text: str) -> list[int]:
    lowered = re.sub(r"\ba\s+pair\b", " two ", text.lower())
    lowered = re.sub(r"\ba\s+couple\b", " two ", lowered)
    found: list[int] = []
    for token in WORD_RE.findall(lowered):
        if token.isdigit():
            found.append(int(token))
        elif token in EN_NUMBER_EXTRAS:
            found.append(EN_NUMBER_EXTRAS[token])
        elif token in EN_NUMBERS:
            found.append(EN_NUMBERS[token])
    return sorted(found)


def _hu_number(token: str) -> int | None:
    """Value of one Hungarian number word, tolerating a case suffix."""
    if token in HU_NUMBERS:
        return HU_NUMBERS[token]
    for suffix in HU_SUFFIXES:
        if token.endswith(suffix) and token[: -len(suffix)] in HU_NUMBERS:
            return HU_NUMBERS[token[: -len(suffix)]]
    return None


def _hu_numbers(text: str) -> list[int]:
    found: list[int] = []
    for token in WORD_RE.findall(text.lower()):
        if token.isdigit():
            found.append(int(token))
            continue
        if token in HU_HALF_PREFIXES:
            continue
        half = False
        for prefix in HU_HALF_PREFIXES:
            if token.startswith(prefix) and _hu_number(token[len(prefix):]) is not None:
                # "félhárom" is half past two, not three.
                half = True
                break
        if half:
            continue
        value = _hu_number(token)
        if value is not None:
            found.append(value)
    return sorted(found)


def numbers_mismatch(en: str, hu: str) -> str | None:
    """Flag when the multisets of EN and HU numbers differ.

    Digits and spelled-out numbers are compared by value, so "three"/"három"
    pass while "two"/"három" or a lone "one" against nothing flag.
    """
    en_text = strip_markup(en)
    hu_text = strip_markup(hu)
    en_numbers = _en_numbers(en_text)
    hu_numbers = _hu_numbers(hu_text)
    if 1 not in en_numbers and hu_numbers.count(1) == 1:
        # "egy" is also the indefinite article ("ott egy ágyú"); a lone HU 1
        # that the English side does not support is not a number mismatch.
        hu_numbers.remove(1)
    if en_numbers == hu_numbers:
        return None
    return f"en={en_numbers} hu={hu_numbers}"


def _en_negative(text: str) -> bool:
    for token in _words(text):
        if token in EN_NEGATORS or token.endswith("n't"):
            return True
    return False


def _hu_negative(text: str) -> bool:
    return any(token in HU_NEGATORS for token in _words(text))


def negation_mismatch(en: str, hu: str) -> str | None:
    """Flag when exactly one side carries negation ("No!" vs "Nem!" passes)."""
    en_text = strip_markup(en)
    hu_text = strip_markup(hu)
    en_neg = _en_negative(en_text)
    hu_neg = _hu_negative(hu_text)
    if en_neg == hu_neg:
        return None
    return f"en_neg={en_neg} hu_neg={hu_neg}"


def question_mismatch(en: str, hu: str) -> str | None:
    """Flag when only one side ends in a question mark."""
    en_q = strip_markup(en).rstrip().endswith("?")
    hu_q = strip_markup(hu).rstrip().endswith("?")
    if en_q == hu_q:
        return None
    return f"en_q={en_q} hu_q={hu_q}"


@lru_cache(maxsize=1)
def load_glossary(path: Path = GLOSSARY_PATH) -> tuple[tuple[str, str], ...]:
    """Read ``mapping/tf2_glossary_hu.tsv`` (english, hungarian, d3_safe, note)."""
    rows: list[tuple[str, str]] = []
    with path.open(encoding="utf-8", newline="") as handle:
        for row in csv.DictReader(handle, delimiter="\t"):
            english = (row.get("english") or "").strip()
            hungarian = (row.get("hungarian") or "").strip()
            if english and hungarian:
                rows.append((english, hungarian))
    return tuple(rows)


def term_mismatch(
    en: str,
    hu: str,
    glossary: Sequence[tuple[str, str]] | None = None,
) -> str | None:
    """Flag an official EN term whose mapped HU term is missing from the HU line."""
    en_text = strip_markup(en).lower()
    hu_text = strip_markup(hu).lower()
    rows = glossary if glossary is not None else load_glossary()
    for english, hungarian in rows:
        if not english or not hungarian:
            continue
        pattern = r"(?<!\w)" + re.escape(english.lower()) + r"(?!\w)"
        if not re.search(pattern, en_text):
            continue
        if hungarian.lower() not in hu_text:
            return f"{english} -> {hungarian}"
    return None


def length_delta(en: str, hu: str) -> float:
    """Syllable proxy ratio (HU/EN vowel count); a measurement, never a flag."""
    en_vowels = sum(1 for char in strip_markup(en).lower() if char in VOWELS)
    hu_vowels = sum(1 for char in strip_markup(hu).lower() if char in VOWELS)
    if not en_vowels:
        return 0.0
    return round(hu_vowels / en_vowels, 2)


def audit(en: str, hu: str, glossary: Sequence[tuple[str, str]] | None = None) -> dict:
    """Run every check; ``flags`` holds the failing check names in a fixed order."""
    checks = {
        "number": numbers_mismatch(en, hu),
        "negation": negation_mismatch(en, hu),
        "question": question_mismatch(en, hu),
        "term": term_mismatch(en, hu, glossary),
    }
    flags = [name for name, detail in checks.items() if detail]
    return {"flags": flags, "details": checks, "syl_ratio": length_delta(en, hu)}


def load_rows(
    lines_path: Path | None = None,
    phonemes_path: Path | None = None,
) -> list[dict]:
    """Join the speech ``tts`` rows of ``lines.tsv`` with the authoritative English."""
    lines_path = lines_path or (paths.STATE / "lines.tsv")
    phonemes_path = phonemes_path or (paths.STATE / "tf2_phonemes_en.tsv")
    english: dict[str, str] = {}
    with phonemes_path.open(encoding="utf-8", newline="") as handle:
        for row in csv.DictReader(handle, delimiter="\t"):
            path = (row.get("path") or "").strip()
            text = (row.get("english") or "").strip()
            if path and text:
                english[path] = text
    rows: list[dict] = []
    with lines_path.open(encoding="utf-8", newline="") as handle:
        for row in csv.DictReader(handle, delimiter="\t"):
            if (row.get("rule") or "").strip() != "tts":
                continue
            if (row.get("category") or "").strip() != "speech":
                continue
            sound = (row.get("path") or "").strip()
            en = english.get(sound)
            if not en or not strip_markup(en):
                continue
            rows.append(
                {
                    "id": (row.get("id") or "").strip(),
                    "speaker": (row.get("speaker") or "").strip(),
                    "path": sound,
                    "en": strip_markup(en),
                    "hu": strip_markup(row.get("tts_text") or ""),
                }
            )
    return rows


HEADER = (
    "id",
    "speaker",
    "flags",
    "number",
    "negation",
    "question",
    "term",
    "syl_ratio",
    "en",
    "hu",
)


def audit_rows(rows: Iterable[dict], glossary: Sequence[tuple[str, str]]) -> list[dict]:
    """Audit loaded rows and sort by flag count (desc), then id."""
    result: list[dict] = []
    for row in rows:
        outcome = audit(row["en"], row["hu"], glossary)
        details = outcome["details"]
        result.append(
            {
                **row,
                "flags": outcome["flags"],
                "details": details,
                "syl_ratio": outcome["syl_ratio"],
            }
        )
    result.sort(key=lambda item: (-len(item["flags"]), item["id"]))
    return result


def write_tsv(rows: Sequence[dict], out: Path) -> int:
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle, delimiter="\t", lineterminator="\n")
        writer.writerow(HEADER)
        for row in rows:
            details = row["details"]
            writer.writerow(
                [
                    row["id"],
                    row["speaker"],
                    ",".join(row["flags"]) or "-",
                    details["number"] or "",
                    details["negation"] or "",
                    details["question"] or "",
                    details["term"] or "",
                    f"{row['syl_ratio']:.2f}",
                    row["en"],
                    row["hu"],
                ]
            )
    return len(rows)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--out",
        type=Path,
        default=None,
        help="output TSV (default: <state>/review/line_audit.tsv)",
    )
    args = parser.parse_args(argv)
    out = args.out or (paths.STATE / "review" / "line_audit.tsv")
    glossary = load_glossary()
    audited = audit_rows(load_rows(), glossary)
    write_tsv(audited, out)
    flagged = sum(1 for row in audited if row["flags"])
    print(f"rows={len(audited)} flagged={flagged}")
    counts = {name: 0 for name in ("number", "negation", "question", "term")}
    for row in audited:
        for name in row["flags"]:
            counts[name] += 1
    print(" ".join(f"{name}={count}" for name, count in counts.items()))
    print(out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
