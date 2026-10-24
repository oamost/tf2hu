"""Generate the per-speaker translation packages.

One package per voice owner.  A package is two Markdown files plus a join table:

``prompt.md``  pasted into the translation chat.
``lines.md``   uploaded to the chat; carries brief, glossary and every line.
``ids.tsv``    package id -> corpus path, so a returned file can be verified and
               joined back deterministically.

Ids are short and local to a speaker (``SCOUT-0001``) instead of full paths:
a package for 1,700 lines would otherwise spend tens of thousands of tokens
repeating directory names the translator does not need.
"""

from __future__ import annotations

import collections
import os
import sys

from mapping import glossary, roster
from mapping.glossary import GLOSSARY, NEVER_TRANSLATE
from pipeline import drama3_tags
from pipeline.package_writer import Line, Package, render_data, render_prompt

LINES = "bin/staging/lines.tsv"
OUT_DIR = "bin/staging/packages"

#: Syllables per second each character can plausibly deliver at their natural
#: pace.  The budget handed to the translator is duration x pace, so a line is
#: written to fit its slot rather than trimmed afterwards.
PACE = {
    "scout": 5.2, "soldier": 4.9, "pyro": 4.0, "demoman": 4.5, "heavy": 3.5,
    "engineer": 3.8, "medic": 4.4, "sniper": 3.9, "spy": 4.1,
    "administrator": 4.3, "pauling": 4.9, "merasmus": 4.2,
    "bombinomicon": 4.8, "redmond": 3.9, "blutarch": 4.0,
    "mann_brothers": 4.0, "wheatley": 5.0, "hhh": 3.0, "bot_worker": 3.0,
    "monoculus": 3.0,
}

REGISTER_TEXT = {
    "tegezés": (
        "**Tegezés.** This character addresses everyone informally (te, neked, "
        "téged). Hold that in every line, including taunts and threats: "
        "familiarity is part of the voice, not a lack of respect."
    ),
    "magázás": (
        "**Magázás.** This character addresses others formally (ön, magának), "
        "even when insulting them. Hold that in every line. The formality is the "
        "threat: the ruder the sentiment, the more correct the grammar."
    ),
}

PROFANITY_NOTE = (
    "Profanity: keep the aggression and the colour, but use mild, timeless "
    "Hungarian expletives (a fene, az istenit, francba, pokol). Do not import "
    "modern internet slang into a character who would not know it."
)


def load_rows() -> list[dict]:
    with open(LINES, encoding="utf-8") as handle:
        header = handle.readline().rstrip("\n").split("\t")
        rows = []
        for line in handle:
            values = line.rstrip("\n").split("\t")
            rows.append(dict(zip(header, values)))
    return rows


def _syllables(seconds: float, pace: float) -> int:
    return max(1, round(seconds * pace))


def _prefix(speaker: str) -> str:
    words = speaker.split("_")
    if len(words) > 1:
        return "".join(w[0] for w in words).upper()
    return speaker[:5].upper()


def build_package(speaker: str, rows: list[dict]) -> tuple[Package, list[tuple[str, str]]]:
    profile = roster.PROFILES[speaker]
    pace = PACE.get(speaker, 4.2)
    prefix = _prefix(speaker)

    translatable = [r for r in rows
                    if r["speaker"] == speaker and r["verdict"] in ("translate", "check")]
    carried = sum(1 for r in rows
                  if r["speaker"] == speaker and r["verdict"] == "carry")

    lines: list[Line] = []
    index: list[tuple[str, str]] = []
    for number, row in enumerate(translatable, 1):
        seconds = float(row["seconds"])
        line_id = f"{prefix}-{number:04d}"
        delivery = row["delivery"]
        situation = row["situation"]
        if row["verdict"] == "check" and row.get("text_source") == "asr":
            situation = ("English is a machine transcript of this exact clip, so "
                         "the wording may be misheard; the situation is the truth, "
                         "translate what the clip is doing and keep it short. "
                         + situation)
        elif row["verdict"] == "check":
            situation = ("source text is a phonetic fragment, not a transcript; "
                         "translate the intent and keep it very short. " + situation)
        lines.append(Line(
            id=line_id,
            seconds=seconds,
            syllables=_syllables(seconds, pace),
            english=row["english"],
            delivery=delivery,
            situation=situation,
        ))
        index.append((line_id, row["id"]))

    notes = list(profile.notes)
    if profile.non_verbal:
        notes.append(
            "Most of this character's audio cannot be translated; only the "
            "worded lines appear here."
        )

    package = Package(
        speaker=profile.name,
        register=REGISTER_TEXT.get(profile.register, profile.register)
                  + "\n\n" + PROFANITY_NOTE,
        brief=profile.voice,
        habits=profile.habits,
        pace_note=(
            f"Pace: about {pace:g} Hungarian syllables per second at this "
            "character's natural speed. Each line's `syll` column is the budget "
            "that fills its slot at that pace."
        ),
        lines=lines,
        glossary=glossary.table_rows(),
        never_translate=NEVER_TRANSLATE,
        tag_vocabulary=drama3_tags.vocabulary_table(),
        tag_events=drama3_tags.event_table(),
        tag_scoped=drama3_tags.scoped_table(),
        tag_rules=drama3_tags.RULES,
        carried=carried,
        notes=notes,
    )
    return package, index


def main(argv: list[str]) -> int:
    rows = load_rows()
    only = set(argv) if argv else None
    os.makedirs(OUT_DIR, exist_ok=True)

    produced = 0
    for speaker in roster.all_speakers():
        subset = [r for r in rows if r["speaker"] == speaker]
        if not subset:
            continue
        if only and speaker not in only:
            continue
        package, index = build_package(speaker, rows)
        if not package.lines:
            continue
        target = os.path.join(OUT_DIR, speaker)
        os.makedirs(target, exist_ok=True)
        with open(os.path.join(target, "prompt.md"), "w", encoding="utf-8") as handle:
            handle.write(render_prompt(package))
        with open(os.path.join(target, "lines.md"), "w", encoding="utf-8") as handle:
            handle.write(render_data(package))
        with open(os.path.join(target, "ids.tsv"), "w", encoding="utf-8") as handle:
            handle.write("id\tpath\n")
            for line_id, path in index:
                handle.write(f"{line_id}\t{path}\n")
        produced += 1
        size = os.path.getsize(os.path.join(target, "lines.md"))
        print(f"{speaker:16s} {package.count:5d} lines  "
              f"{package.total_seconds:6.0f}s  {size/1024:6.0f} KiB  "
              f"carried {package.carried:3d}")

    print(f"\npackages written: {produced} -> {OUT_DIR}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
