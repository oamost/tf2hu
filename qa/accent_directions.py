"""Per-speaker accent direction for Drama 3 — a QA artifact, never a corpus edit.

Team Fortress 2 is a cast of national types: the Medic is German, the Heavy is
Russian, the Spy is French, the Sniper is Australian.  A Hungarian dub keeps
the voices and replaces the language, which raises a question the text alone
cannot answer: where does the national colour go?

**It does not go into the Hungarian.**  Hungarian orthography is phonemic, so
respelling could technically bend the pronunciation, and that is exactly the
trap.  Eye-dialect would corrupt the only artifact a human can review, fight
the model's training distribution (unknown spellings are normalised or garbled
unpredictably), shift the syllable counts the timing budgets are built on, and
could not be applied consistently across 12,006 lines.  Rejected.

**It does not come from RVC either.**  The v2 conversion path uses 768-dim
ContentVec features plus F0 and F0-non-periodic, so it replaces timbre while
preserving the source phonemes and prosody.  An accent that is not in Drama 3's
output cannot be added afterwards; it can only be measured after conversion.

**It goes into the direction channel.**  Drama 3's controls are free natural
language in square brackets (technical report, Table 10 / Appendix C): point
tags act at a position, scoped tags act on enclosed words, and a *style prefix*
sets the delivery of the whole line.  The report states the wording is free, so
a style prefix is the correct, zero-corpus-cost place for an accent.  It is
composed at synthesis time from this table and never written back.

What is documented and what is not, stated plainly: the report's examples are
emotion and pacing directions, and the word "accent" appears nowhere in its
evaluation.  An accent prefix is therefore *legal by construction but
unmeasured*, which is why this module also carries an experiment manifest
rather than pretending the question is settled.  The prefix strength is the
variable under test; `EXPERIMENT` describes the paired A/B that decides it.

Two failure modes the taxonomy is built to avoid:

* **Caricature.**  A heavy accent direction can slide into mockery, and must
  stay stable across takes or the character drifts line to line. Strength and
  stability remain open pending owner listening to raw Drama 3 output.
* **Making a native a foreigner.**  An Australian accent on the Sniper would
  not make him Australian in Hungarian, it would make him a foreigner.  Only
  characters who *are* foreigners in the fiction get an accent prefix; the
  regional English speakers keep their colour in Hungarian register, which the
  frozen corpus already carries.

Speakers absent from the table are absent deliberately: `hhh` and `monoculus`
own only wordless lines, which are carried from the game rather than
synthesised, so there is no voice to direct.

Read-only by contract: this module composes strings and audits them.  It never
writes `translation/`, and `corpus_leaks()` proves the corpus is still clean.
"""

from __future__ import annotations

import argparse
import csv
import re
import sys
from dataclasses import dataclass
from pathlib import Path

from mapping.ingest_translation import budget_table
from qa.verify_translation import DOCUMENTED

ROOT = Path(__file__).resolve().parent.parent
CORPUS = ROOT / "translation"

#: The language hint is documented, conditions the output and is never spoken.
#: It is emitted last, matching the report's `... [language: en]` example.
LANGUAGE_HINT = "[language: hu]"

#: Accent strength.  The single tunable the experiment is meant to settle: a
#: stronger wording may read as caricature, a weaker one may do nothing at all.
STRENGTH = "subtle"

#: Long brackets are treated as chunk boundaries by the port's `tag_aware`
#: chunker, so a prefix has to stay short and sit first.
MAX_PREFIX_WORDS = 8

#: Groups.  `foreign` = a foreigner in the fiction, whose accent is correct.
#: `regional` = a native regional English speaker, who must keep a Hungarian
#: register instead.  `none` = no national identity to render.
FOREIGN, REGIONAL, NONE = "foreign", "regional", "none"
GROUPS = (FOREIGN, REGIONAL, NONE)

CONFIDENCES = ("high", "provisional", "none")

_PREFIX = re.compile(r"^\[[^\[\]\n\t]{3,120}\]$")


@dataclass(frozen=True)
class Accent:
    """One speaker's accent decision, with the reason it was made."""

    group: str
    prefix: str | None
    confidence: str
    why: str


def _foreign(accent_name: str, why: str, confidence: str = "high") -> Accent:
    return Accent(FOREIGN,
                  f"[Hungarian with a {STRENGTH} {accent_name} accent]",
                  confidence, why)


ACCENTS: dict[str, Accent] = {
    # --- foreigners in the fiction: an accent is the truthful rendition ------
    "medic": _foreign(
        "German",
        "German in the fiction; he is a foreigner speaking Hungarian, so a "
        "German accent is the correct rendition rather than a distortion. The "
        "corpus already carries German lexis (Nein!, Wunderbar!, "
        "Dankeschoen) which the prefix should reinforce, not replace."),
    "heavy": _foreign(
        "Russian",
        "Russian in the fiction. This is the speaker with the most to gain: "
        "1,411 lines whose Hungarian syntax is standard and whose Russianness "
        "today lives entirely in the voice, with only a handful of lexical "
        "tokens. It is also the largest caricature risk in the cast."),
    "spy": _foreign(
        "French",
        "French in the fiction, and the accent is part of the joke: he is "
        "smooth, superior and conspicuously not from here. The corpus already "
        "uses French interjections (Mon Dieu!, fantastique)."),
    "demoman": _foreign(
        "Scottish",
        "Scottish in the fiction. Provisional by owner decision: unlike the "
        "other three he is a native English speaker, so a Scottish accent in "
        "Hungarian is an analogue rather than a fact, and the owner may "
        "prefer to keep his colour in register alone. Flip this one entry to "
        "REGIONAL to switch the treatment off; nothing else changes.",
        "provisional"),

    # --- native regional English: colour belongs to Hungarian register -------
    "sniper": Accent(
        REGIONAL, None, "none",
        "Australian, but a native English speaker. An Australian accent would "
        "make him a foreigner in Hungarian instead of an Australian; his "
        "dry, clipped outback register is already carried by the corpus."),
    "engineer": Accent(
        REGIONAL, None, "none",
        "Texan, but a native English speaker. The drawl maps to a rural "
        "Hungarian register, which the corpus carries; a foreign accent would "
        "misplace him."),
    "scout": Accent(
        REGIONAL, None, "none",
        "Boston, but a native English speaker. His colour is fast, brash, "
        "street-level Hungarian, which the corpus carries; an accent prefix "
        "would make him a foreigner and slow him down."),
    "soldier": Accent(
        REGIONAL, None, "none",
        "American, but a native English speaker and a caricature of one. His "
        "colour is grandiose, shouted Hungarian, not an accent."),
    "administrator": Accent(
        REGIONAL, None, "none",
        "Received Pronunciation, but a native English speaker. Her colour is "
        "cold, precise, formal Hungarian; an accent would read as foreign "
        "rather than as class."),
    "wheatley": Accent(
        REGIONAL, None, "none",
        "British, but a native English speaker. His colour is anxious, "
        "rambling, over-familiar Hungarian; a British accent would make him a "
        "foreigner for no reason."),

    # --- no national identity to render -------------------------------------
    "pyro": Accent(
        NONE, None, "none",
        "Muffled and unintelligible; the mask, not a nationality, is the "
        "character. Any accent direction would be spent on mumbling."),
    "merasmus": Accent(
        NONE, None, "none",
        "A wizard of no stated origin; his colour is theatrical menace."),
    "bombinomicon": Accent(
        NONE, None, "none",
        "A talking book; the performance is camp menace, not a place."),
    "redmond": Accent(
        NONE, None, "none",
        "A dying old tycoon, brother to Blutarch; the shared colour is decay "
        "and spite, and both brothers must match each other."),
    "blutarch": Accent(
        NONE, None, "none",
        "A dying old tycoon, brother to Redmond; see `redmond`."),
    "mann_brothers": Accent(
        NONE, None, "none",
        "Shared bickering lines voiced by both brothers; one prefix cannot "
        "serve two speakers, and neither brother takes one."),
    "pauling": Accent(
        NONE, None, "none",
        "American, but the flat, professional, unbothered delivery is the "
        "character; an accent would add noise to a voice defined by none."),
    "bot_worker": Accent(
        NONE, None, "none",
        "A robotic MvM unit; clipped and mechanical, no nationality at all."),
}


#: Per-line exceptions: a speaker whose line is not in their own voice.
#: Found by scanning every delivery field in the 18 packages for a voice change
#: (`mimicking`, `imitating`, `impersonating`).  Only two exist, and both are
#: the Spy quoting the Scout, whose voice takes no accent at all — so the
#: correct treatment is to drop the prefix, not to substitute another one.
#: "Singsong" and "singing" taunts are deliberately *not* exceptions: those are
#: still the character's own voice, only pitched differently.
EXCEPTIONS: dict[tuple[str, str], str] = {
    ("spy", "SPY-0180"): "the Spy imitates the Scout over an earpiece; the "
                         "voice is the Scout's, so no French accent",
    ("spy", "SPY-0448"): "the Spy imitates the Scout over an earpiece; see "
                         "SPY-0180",
}


def prefix_for(speaker: str, line_id: str | None = None) -> str | None:
    """The style prefix for a speaker, or ``None`` when they take none.

    ``line_id`` matters because a speaker does not always speak in their own
    voice.  Two lines in the whole corpus are the Spy imitating the Scout, and
    a French accent on those would be wrong by the fiction itself.
    """
    try:
        accent = ACCENTS[speaker]
    except KeyError:
        raise KeyError(f"unknown speaker: {speaker}") from None
    if line_id is not None and (speaker, line_id) in EXCEPTIONS:
        return None
    return accent.prefix


def experiment_prefix_for(speaker: str, strength: str,
                          line_id: str | None = None) -> str | None:
    """Return an experiment accent arm without changing production defaults."""
    if strength not in ("subtle", "strong"):
        raise ValueError("experiment strength must be 'subtle' or 'strong'")
    prefix = prefix_for(speaker, line_id)
    if prefix is None or strength == "subtle":
        return prefix
    return prefix.replace(" subtle ", " strong ", 1)


def compose(speaker: str, hungarian: str, tags: str = "",
            line_id: str | None = None) -> str:
    """The exact string to hand the synthesiser for one line.

    Order is fixed and documented: accent prefix, then the line's own
    performance tags, then the Hungarian, then the language hint.  The prefix
    goes first because it scopes the whole line; the hint goes last because
    that is the form the model documents.
    """
    text = hungarian.strip()
    if not text:
        raise ValueError("empty Hungarian")
    head = [part for part in (prefix_for(speaker, line_id), tags.strip()) if part]
    return " ".join(head + [text, LANGUAGE_HINT])


def compose_baseline(speaker: str, hungarian: str, tags: str = "",
                     line_id: str | None = None) -> str:
    """The same line without the accent prefix — the control arm of the A/B."""
    if speaker not in ACCENTS:
        raise KeyError(f"unknown speaker: {speaker}")
    if line_id is not None:
        prefix_for(speaker, line_id)
    text = hungarian.strip()
    if not text:
        raise ValueError("empty Hungarian")
    head = [part for part in (tags.strip(),) if part]
    return " ".join(head + [text, LANGUAGE_HINT])


# --------------------------------------------------------------------------- #
# Audit
# --------------------------------------------------------------------------- #

def corpus_speakers() -> list[str]:
    return sorted(path.stem for path in CORPUS.glob("*.tsv"))


def corpus_leaks() -> list[str]:
    """Prove the accent layer is not in production: no prefix, no hint, no
    accent wording in any corpus cell.  This is the 'do not integrate yet'
    guard, and it fails loudly the day someone pastes a prefix into a corpus."""
    needles = [accent.prefix.strip("[]").lower()
               for accent in ACCENTS.values() if accent.prefix]
    needles.append(LANGUAGE_HINT.strip("[]").lower())
    leaks: list[str] = []
    for path in sorted(CORPUS.glob("*.tsv")):
        with path.open(encoding="utf-8", newline="") as handle:
            for row in csv.DictReader(handle, delimiter="\t"):
                haystack = f"{row['hungarian']}\t{row['tags']}".lower()
                for needle in needles:
                    if needle in haystack:
                        leaks.append(f"{row['id']}: contains {needle!r}")
    return leaks


def _corpus_ids(speaker: str) -> set[str]:
    path = CORPUS / f"{speaker}.tsv"
    if not path.is_file():
        return set()
    with path.open(encoding="utf-8", newline="") as handle:
        return {row["id"] for row in csv.DictReader(handle, delimiter="\t")}


def audit(speakers: list[str] | None = None) -> list[str]:
    """Every way this table can be wrong, as a list of problems."""
    problems: list[str] = []
    on_disk = corpus_speakers()
    expected = speakers if speakers is not None else on_disk

    for (speaker, line_id), reason in sorted(EXCEPTIONS.items()):
        if speaker not in ACCENTS:
            problems.append(f"{line_id}: exception for unknown speaker {speaker!r}")
            continue
        if not ACCENTS[speaker].prefix:
            problems.append(
                f"{line_id}: exception for a speaker who takes no accent")
        if not reason.strip():
            problems.append(f"{line_id}: exception with no reason recorded")
        if line_id not in _corpus_ids(speaker):
            problems.append(f"{line_id}: exception for a line that does not exist")

    for name in sorted(set(on_disk) - set(ACCENTS)):
        problems.append(f"{name}: corpus exists but has no accent decision")
    for name in sorted(set(ACCENTS) - set(on_disk)):
        problems.append(f"{name}: accent decision but no corpus")
    for name in sorted(expected):
        if name not in ACCENTS:
            continue
        accent = ACCENTS[name]
        if accent.group not in GROUPS:
            problems.append(f"{name}: unknown group {accent.group!r}")
            continue
        if not accent.why.strip():
            problems.append(f"{name}: no reason recorded")
        if accent.confidence not in CONFIDENCES:
            problems.append(f"{name}: unknown confidence {accent.confidence!r}")
        if accent.group == FOREIGN:
            if not accent.prefix:
                problems.append(f"{name}: foreign group without a prefix")
            elif not _PREFIX.match(accent.prefix):
                problems.append(f"{name}: malformed prefix {accent.prefix!r}")
            else:
                words = accent.prefix.strip("[]").split()
                if len(words) > MAX_PREFIX_WORDS:
                    problems.append(
                        f"{name}: prefix is {len(words)} words, "
                        f"max {MAX_PREFIX_WORDS}")
                if accent.prefix.lower() in DOCUMENTED:
                    problems.append(
                        f"{name}: prefix collides with a performance tag")
                if "language:" in accent.prefix.lower():
                    problems.append(f"{name}: prefix carries a language hint")
        else:
            if accent.prefix is not None:
                problems.append(
                    f"{name}: {accent.group} group must not carry a prefix")
            if accent.confidence != "none":
                problems.append(
                    f"{name}: {accent.group} group must be confidence 'none'")

        # Composition must preserve the line exactly and stay well-formed.
        sample_text, sample_tags = "Szia, katona.", "[angry]"
        line = compose(name, sample_text, sample_tags)
        if line.count(sample_text) != 1:
            problems.append(f"{name}: composed line alters the Hungarian")
        if not line.endswith(LANGUAGE_HINT):
            problems.append(f"{name}: composed line does not end with the hint")
        if line.count(LANGUAGE_HINT) != 1:
            problems.append(f"{name}: composed line has a duplicate hint")
        if accent.prefix and not line.startswith(accent.prefix):
            problems.append(f"{name}: prefix is not first in the composed line")
        if compose_baseline(name, sample_text, sample_tags).count(
                sample_text) != 1:
            problems.append(f"{name}: baseline line alters the Hungarian")

    problems.extend(f"corpus leak: {leak}" for leak in corpus_leaks())
    return problems


# --------------------------------------------------------------------------- #
# Experiment manifest
# --------------------------------------------------------------------------- #

@dataclass(frozen=True)
class Trial:
    """One paired A/B: the same line, with subtle versus strong accent."""

    speaker: str
    line_id: str
    seconds: float
    budget: int
    tags: str
    baseline: str
    treatment: str


def _evenly(items: list, count: int) -> list:
    """Deterministic, spread-out selection; no clock, no randomness."""
    if count >= len(items):
        return list(items)
    if count <= 0:
        return []
    if count == 1:
        return [items[len(items) // 2]]
    step = (len(items) - 1) / (count - 1)
    return [items[round(index * step)] for index in range(count)]


def experiment_manifest(per_speaker: int = 10) -> list[Trial]:
    """The paired experiment that decides whether an accent prefix works.

    Half the sample carries performance tags and half does not, because the
    interaction of a style prefix with a point tag is exactly what is
    unverified.  Within each half the lines are spread across the syllable
    budget so short and long lines are both represented.  Judgement is by ear,
    blind, on raw Drama 3 output. Baseline is subtle; treatment is strong.
    """
    budgets = budget_table()
    trials: list[Trial] = []
    for speaker in sorted(ACCENTS):
        if not ACCENTS[speaker].prefix:
            continue
        rows = []
        with (CORPUS / f"{speaker}.tsv").open(encoding="utf-8", newline="") as handle:
            for row in csv.DictReader(handle, delimiter="\t"):
                if row["id"] not in budgets:
                    continue
                rows.append(row)
        tagged = [row for row in rows if row["tags"].strip()]
        plain = [row for row in rows if not row["tags"].strip()]
        tagged.sort(key=lambda row: (budgets[row["id"]][1], row["id"]))
        plain.sort(key=lambda row: (budgets[row["id"]][1], row["id"]))
        take_tagged = per_speaker - per_speaker // 2
        selected = _evenly(tagged, take_tagged) + _evenly(
            plain, per_speaker - take_tagged)
        # A fully-tagged corpus (the revised spy) has no plain lines, so top the
        # sample up from the tagged pool to keep the per-speaker count stable.
        if len(selected) < per_speaker:
            chosen = {row["id"] for row in selected}
            remaining = [row for row in tagged if row["id"] not in chosen]
            selected += _evenly(remaining, per_speaker - len(selected))
        for row in selected:
            _path, budget, seconds = budgets[row["id"]]
            trials.append(Trial(
                speaker=speaker,
                line_id=row["id"],
                seconds=seconds,
                budget=budget,
                tags=row["tags"],
                baseline=" ".join(part for part in (
                    experiment_prefix_for(speaker, "subtle", row["id"]),
                    row["tags"].strip(), row["hungarian"].strip(), LANGUAGE_HINT)
                    if part),
                treatment=" ".join(part for part in (
                    experiment_prefix_for(speaker, "strong", row["id"]),
                    row["tags"].strip(), row["hungarian"].strip(), LANGUAGE_HINT)
                    if part),
            ))
    return trials


# --------------------------------------------------------------------------- #
# CLI
# --------------------------------------------------------------------------- #

def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--audit", action="store_true",
                        help="report every inconsistency (default)")
    parser.add_argument("--table", action="store_true",
                        help="print the per-speaker decision table")
    parser.add_argument("--manifest", nargs="?", type=int, const=10,
                        metavar="N", help="print the N-line paired experiment")
    parser.add_argument("--compose", nargs=2, metavar=("SPEAKER", "ID"),
                        help="compose one corpus line as it would be synthesised")
    options = parser.parse_args(argv)

    if options.compose:
        speaker, line_id = options.compose
        with (CORPUS / f"{speaker}.tsv").open(encoding="utf-8", newline="") as handle:
            row = next((row for row in csv.DictReader(handle, delimiter="\t")
                        if row["id"] == line_id), None)
        if row is None:
            parser.exit(1, f"no such line: {speaker} {line_id}\n")
        print(compose(speaker, row["hungarian"], row["tags"], row["id"]))
        return 0

    if options.manifest is not None:
        print("speaker\tid\tsec\tbudget\ttags\tbaseline\ttreatment")
        for trial in experiment_manifest(options.manifest):
            print(f"{trial.speaker}\t{trial.line_id}\t{trial.seconds}\t"
                  f"{trial.budget}\t{trial.tags}\t{trial.baseline}\t"
                  f"{trial.treatment}")
        return 0

    if options.table:
        print(f"{'speaker':14s} {'group':9s} {'conf':12s} prefix")
        for name in sorted(ACCENTS):
            accent = ACCENTS[name]
            print(f"{name:14s} {accent.group:9s} {accent.confidence:12s} "
                  f"{accent.prefix or '-'}")

    if options.audit or not (options.table or options.manifest is not None):
        problems = audit()
        accented = sorted(name for name, accent in ACCENTS.items() if accent.prefix)
        print(f"speakers: {len(ACCENTS)} decided, {len(accented)} accented "
              f"({', '.join(accented)}), {len(ACCENTS) - len(accented)} register-only")
        for problem in problems:
            print(f"FAIL {problem}")
        print(f"audit: {'FAIL' if problems else 'PASS'} ({len(problems)} problems)")
        return 0 if not problems else 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
