"""Render a per-speaker translation package.

Game-agnostic: this module knows how a translation package is shaped, not what
Team Fortress 2 is.  Everything specific - who the character is, how long each
line runs, what the glossary says - arrives in the ``Package`` value.

Two documents are produced:

``prompt``  pasted into the translator chat, short and imperative.
``data``    uploaded as a file, carrying the character brief, the glossary, the
            tag vocabulary and one row per source line.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Sequence

OUTPUT_COLUMNS = "id|hungarian|tags"


@dataclass(frozen=True)
class Line:
    id: str
    seconds: float
    syllables: int
    english: str
    delivery: str
    situation: str


@dataclass(frozen=True)
class Package:
    speaker: str
    register: str
    brief: str
    habits: str
    pace_note: str
    lines: Sequence[Line]
    glossary: Sequence[tuple[str, str, str]]
    never_translate: Sequence[str]
    tag_vocabulary: Sequence[tuple[str, str, str]]
    tag_events: Sequence[tuple[str, str]]
    tag_scoped: Sequence[tuple[str, str]]
    tag_rules: Sequence[str]
    carried: int = 0
    notes: Sequence[str] = field(default_factory=tuple)

    @property
    def count(self) -> int:
        return len(self.lines)

    @property
    def total_seconds(self) -> float:
        return sum(line.seconds for line in self.lines)


def _clean(text: str) -> str:
    return " ".join(text.replace("|", "/").replace("\t", " ").split())


def render_prompt(package: Package) -> str:
    prefix = package.lines[0].id.split("-")[0] if package.lines else "LINE"
    lines = [
        f"You are dubbing Team Fortress 2 into Hungarian. The attached file is "
        f"the complete set of **{package.count} voice lines** spoken by "
        f"**{package.speaker}**.",
        "",
        "Translate every line into natural, spoken Hungarian for a voice actor, "
        "and direct the performance as you go.",
        "",
        "## Output",
        "",
        "Return exactly one line per input id, in the same order, in a fenced "
        "code block, in this format:",
        "",
        "```",
        OUTPUT_COLUMNS,
        f"{prefix}-0001|Jönnek!|[panicked, speaking fast]",
        f"{prefix}-0002|Megvan.|",
        "```",
        "",
        "- Never skip, merge, split or renumber an id. Every input id appears "
        "exactly once.",
        "- Never invent an id. Use only the ids that appear in the attached "
        "file; an id that is not in the file is a defect.",
        "- The third field is optional and may be empty. Do not put anything "
        "after it.",
        "- Rows that are identical in all six fields are the same recording, "
        "reused by the game in another place. Give them the same Hungarian and "
        "the same tags; do not vary them for variety's sake.",
        "- No prose, no headings, no explanation, no notes - only the block.",
        "",
        "## If the set does not fit in one reply",
        "",
        "Write as many complete lines as you can, then stop after a finished "
        "line. I will reply `continue` and you will carry on from the next "
        "unwritten id in a new code block, without repeating anything and "
        "without renumbering. The same applies for as many replies as it takes.",
        "",
        "## Hard rules",
        "",
        "1. Natural Hungarian first. Keep the joke, the attitude and the timing; "
        "sacrifice literal accuracy instead of rhythm.",
        "2. Stay inside the syllable budget given per line. A line that does not "
        "fit its slot is a defect even if it is beautiful. When a faithful "
        "Hungarian sentence cannot fit, cut information rather than speed: say "
        "the one thing the line most needs to say, in the fewest natural "
        "syllables. Never pad a short slot with filler and never leave a line "
        "untranslated to avoid the problem; on a very short slot a single "
        "interjection that lands the joke is the correct answer.",
        "3. Use the glossary exactly. Names marked as never translated stay "
        "English, in Latin script, unchanged.",
        "4. Use only the performance tags defined in the attached file. Square "
        "brackets are control syntax. Hungarian text must never contain a "
        "bracketed word.",
        "5. Tag only where the performance deviates from how this character "
        "normally speaks. An empty tags field is the correct choice most of the "
        "time.",
        "6. Never use ellipses, and never add [pause] except where the file "
        "explicitly says the beat is essential.",
        "7. Do not add or remove information to make a line funnier; find the "
        "Hungarian that is already funny.",
        "",
        "The attached file contains the character brief, the Hungarian register "
        "decision, the glossary and every line with its duration, syllable "
        "budget, delivery and situation.",
    ]
    return "\n".join(lines)


def render_data(package: Package) -> str:
    out: list[str] = []
    out.append(f"# {package.speaker} - Hungarian dubbing package")
    out.append("")
    out.append(f"{package.count} lines, {package.total_seconds:.0f} seconds of "
               f"original audio in total.")
    if package.carried:
        out.append(f"A further {package.carried} {package.speaker} lines are "
                   "untranslatable non-verbal performance (screams, laughter, "
                   "grunts); they are not in this file because the original "
                   "audio is reused unchanged.")
    out.append("")
    out.append("## 1. The character")
    out.append("")
    out.append(package.brief.strip())
    out.append("")
    out.append("How this character actually talks:")
    out.append("")
    out.append(package.habits.strip())
    out.append("")
    if package.notes:
        out.append("Production notes:")
        out.append("")
        for note in package.notes:
            out.append(f"- {note.strip()}")
        out.append("")
    out.append("## 2. Hungarian register")
    out.append("")
    out.append(package.register.strip())
    out.append("")
    out.append(package.pace_note.strip())
    out.append("")
    out.append("## 3. Glossary - use these exact forms")
    out.append("")
    out.append("| English | Hungarian | Note |")
    out.append("|---|---|---|")
    for english, hungarian, note in package.glossary:
        out.append(f"| {_clean(english)} | {_clean(hungarian)} | {_clean(note)} |")
    out.append("")
    out.append("Never translate, never transliterate, never re-case: "
               + ", ".join(package.never_translate) + ".")
    out.append("")
    out.append("## 4. Drama 3 performance tags")
    out.append("")
    out.append("Put square-bracket directions in the **tags** field, never "
               "inside the Hungarian sentence. Use only these:")
    out.append("")
    out.append("| Tag | Meaning | Example |")
    out.append("|---|---|---|")
    for tag, meaning, example in package.tag_vocabulary:
        out.append(f"| `{tag}` | {_clean(meaning)} | {_clean(example)} |")
    out.append("")
    out.append("Point events, placed in the tags field:")
    out.append("")
    for tag, meaning in package.tag_events:
        out.append(f"- `{tag}` - {_clean(meaning)}")
    out.append("")
    out.append("An event in the tags field belongs to the whole line and the "
               "performer places it naturally: a laugh lands where the laugh "
               "would go, not mechanically at the start. Do not try to encode "
               "an exact mid-sentence position; if a specific word or phrase "
               "has to change pace or volume, that is what the word-scoped tags "
               "below are for.")
    out.append("")
    out.append("Word-scoped tags are the one exception: they are written "
               "**inside** the Hungarian sentence, around the affected words, "
               "because they attach to those words and nothing else. Square "
               "brackets stay in the tags field; angle brackets go in the "
               "sentence. Never mix the two up:")
    out.append("")
    for tag, meaning in package.tag_scoped:
        out.append(f"- `{tag}` - {_clean(meaning)}")
    out.append("")
    out.append("Authoring rules:")
    out.append("")
    for index, rule in enumerate(package.tag_rules, 1):
        out.append(f"{index}. {_clean(rule)}")
    out.append("")
    out.append("## 5. How to read a line")
    out.append("")
    out.append("```")
    out.append("id | sec | syll | english | delivery | situation")
    out.append("```")
    out.append("")
    out.append("- `sec` - the exact length of the original audio. The dub must "
               "fit the same slot.")
    out.append("- `syll` - the Hungarian syllable budget for that slot: speech "
               "at this character's pace that fills `sec` seconds. Staying "
               "within about 20% of it is fine; exceeding it means the line "
               "will not fit the game.")
    out.append("- `delivery` - how the original is performed.")
    out.append("- `situation` - when the line plays. Translate the meaning that "
               "fits the situation, not the words in isolation.")
    out.append("")
    out.append("## 6. Lines")
    out.append("")
    out.append("```")
    out.append("id | sec | syll | english | delivery | situation")
    for line in package.lines:
        out.append(
            f"{line.id} | {line.seconds:.1f} | {line.syllables} | "
            f"{_clean(line.english)} | {_clean(line.delivery)} | "
            f"{_clean(line.situation)}"
        )
    out.append("```")
    out.append("")
    return "\n".join(out)
