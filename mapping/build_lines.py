"""Assemble the canonical per-line table for the TF2 Hungarian dub.

One row per installed voice file, carrying identity, speaker, verdict, timing
budget, speakable English, delivery direction and situation.  This table is the
single input to the translation packages and, later, to synthesis.

Verdicts:

``translate``  has words; goes through translation and synthesis.
``carry``      has no words at all (a scream, a laugh, a grunt, a mumble, a
               sound effect); the original audio is installed unchanged.
``asr``        no text could be resolved from any source; must be heard before
               it can be classified, because silence in the transcript is not
               evidence of silence in the audio.
``check``      has text that is only a fragment or a phonetic artefact; must be
               heard before it is trusted as translatable words.

The ``carry`` rule is deliberately strict: a line containing even one word is
translated.  A carried line with English in it would ship undetected, because it
would sound perfectly native.
"""

from __future__ import annotations

import collections
import os
import re
import sys

from mapping import context, measure_durations, roster, text_sources

OUT = "bin/staging/lines.tsv"
COLUMNS = ("id", "speaker", "verdict", "seconds", "english", "delivery",
           "situation", "situation_source", "text_source")

#: Transcripts that are not words: pure vocal noise written as a syllable.
_NONLEXICAL = {
    "ha ha", "haha", "hm", "hmm", "mm", "mmm", "uh", "uhh", "ah", "ahh",
    "oh", "ooh", "huh", "eh", "ow", "oww", "argh", "augh", "ugh", "oof",
    "pff", "psh", "tch", "tsk", "hmph",
}


def _fragment(spoken: str) -> bool:
    """True when a phonetically-derived transcript is too thin to trust.

    Only phonetic sources are suspect.  A one-word line from the spelling
    authority ("Yes.", "Thanks.") is a real line and must be translated.
    """
    cleaned = re.sub(r"[^a-z ]", "", spoken.lower()).strip()
    if not cleaned:
        return True
    if cleaned in _NONLEXICAL:
        return True
    # Repeated syllables with no lexical content: "ha ha ha", "mm mm".
    words = cleaned.split()
    if len(words) > 1 and len(set(words)) == 1:
        return True
    return len(cleaned.split()) <= 2 and len(cleaned) <= 8 and " " not in cleaned


def classify_verdict(speaker: str, record: text_sources.TextRecord,
                     spoken: str) -> str:
    if speaker == roster.SFX:
        return "carry"
    if not record.text.strip():
        return "asr"
    if not spoken:
        # Text exists, but it is entirely performance annotation: a scream, a
        # laugh, a grunt.  There is nothing to translate.
        return "carry"
    if record.source.startswith("phoneme") and _fragment(spoken):
        return "check"
    if record.source == "asr":
        # The recogniser says the clip contains words, but on a one-second
        # stylised shout it can produce confident nonsense.  Translate the
        # intent, and hear the clip before trusting the wording.
        return "check"
    return "translate"


def build() -> list[dict]:
    english = text_sources.load()
    durations = measure_durations.load()
    rows: list[dict] = []
    for path in sorted(english):
        record = english[path]
        speaker = roster.classify(path)
        spoken, note = context.split_annotation(record.text)
        verdict = classify_verdict(speaker, record, spoken)
        situation, delivery, source = context.resolve(path, note)
        if record.foreign:
            # The original switches language inside the line, and that switch is
            # the characterisation.  Keep the word, translate the rest.
            situation = (f"the original says part of this in {record.foreign}; "
                         f"keep that word in {record.foreign}, written in Latin "
                         f"letters, and the rest Hungarian. " + situation)
        rows.append({
            "id": path,
            "speaker": speaker,
            "verdict": verdict,
            "seconds": durations.get(path, -1.0),
            "english": spoken,
            "delivery": delivery,
            "situation": situation,
            "situation_source": source,
            "text_source": record.source,
        })
    return rows


def write(rows: list[dict]) -> None:
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w", encoding="utf-8") as handle:
        handle.write("\t".join(COLUMNS) + "\n")
        for row in rows:
            handle.write("\t".join(
                f"{row[c]:.2f}" if c == "seconds" else str(row[c]).replace("\t", " ")
                for c in COLUMNS
            ) + "\n")


def report(rows: list[dict]) -> None:
    by_speaker = collections.Counter(r["speaker"] for r in rows)
    by_verdict = collections.Counter(r["verdict"] for r in rows)
    print(f"rows: {len(rows)}")
    print("verdicts:", dict(by_verdict))
    missing = sum(1 for r in rows if r["seconds"] <= 0)
    print(f"missing duration: {missing}")

    # The carry boundary is absolute: a character line containing even one word
    # must be translated, because a carried line with English in it would ship
    # undetected.  Sound files are the one exception: their transcript is a
    # description of the noise ("burp", "sting and an unchoked cymbal"), not
    # words anyone speaks.
    leaks = [r for r in rows if r["verdict"] == "carry"
             and r["speaker"] != roster.SFX and r["english"].strip()]
    print(f"carried character lines containing words: {len(leaks)}")
    for row in leaks:
        print(f"  LEAK {row['id']} :: {row['english'][:60]}")

    print()
    print(f"{'speaker':16s} {'lines':>6s} {'translate':>10s} {'carry':>7s} {'asr':>5s} {'check':>6s}")
    for speaker in roster.all_speakers() + [roster.SFX]:
        subset = [r for r in rows if r["speaker"] == speaker]
        if not subset:
            continue
        counts = collections.Counter(r["verdict"] for r in subset)
        print(f"{speaker:16s} {len(subset):6d} {counts['translate']:10d} "
              f"{counts['carry']:7d} {counts['asr']:5d} {counts['check']:6d}")
    unknown = by_speaker.get("unknown", 0)
    print(f"\nunknown speaker: {unknown}")
    total = len(rows)
    translated = by_verdict["translate"]
    print(f"translatable share: {translated}/{total} ({100*translated/total:.1f}%)")

    # How much of each line's situation is described by evidence rather than
    # handed back as a raw token.
    translated = by_verdict["translate"] + by_verdict["check"]
    sources = collections.Counter(r["situation_source"] for r in rows
                                  if r["verdict"] in ("translate", "check"))
    described = sum(count for source, count in sources.items()
                    if source != "fallback")
    print(f"\nsituation evidence: {described}/{translated} "
          f"({100*described/translated:.1f}%) described")
    for source, count in sources.most_common():
        print(f"  {count:6d}  {source}")

    # Which authority each English text came from, so a regression in an early
    # tier cannot be hidden by a later one quietly picking up the slack.  Only
    # lines that need text are counted: a wordless line has no authority to
    # report, and its absence is not a gap.
    texts = collections.Counter(r["text_source"] for r in rows
                                if r["verdict"] in ("translate", "check"))
    print(f"\nenglish text authority over {sum(texts.values())} translatable lines:")
    for source, count in texts.most_common():
        print(f"  {count:6d}  {source}")


def main(argv: list[str]) -> int:
    if "--measure" in argv:
        count = measure_durations.measure()
        print(f"measured {count} lines")
    rows = build()
    write(rows)
    report(rows)
    print(f"\nwritten: {OUT}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
