"""Drama 3 performance-control vocabulary for authored voice lines.

The model accepts three different control syntaxes and they are not
interchangeable.  This module is the project's standing decision about which of
them we use, written down once so that 29 independent translation sessions all
direct the voice the same way.

Only documented or vendor-demonstrated syntax is listed.  Anything the model
does not document is excluded, even when it would be convenient, because an
undocumented tag is either ignored (the line plays flat) or read aloud (the line
is ruined and nobody notices until listening).

Reliability is stated honestly: Fish's own revision test reached 58.2% overall
emotion accuracy, and that figure is not per-tag accuracy.  Tags bias the
performance; they never guarantee it, which is why every line is synthesised
several times and chosen by ear.
"""

from __future__ import annotations

#: (tag, what it does, Hungarian example).  The example is direction, not
#: dialogue to copy.
VOCABULARY: tuple[tuple[str, str, str], ...] = (
    ("[mocking]", "superior, teasing, enjoying the other person's failure",
     "[mocking] Szép munka, zseni."),
    ("[angry]", "cold or hot anger, clenched delivery",
     "[angry] Még egyszer hozzá ne érj ahhoz."),
    ("[excited]", "triumph, delight, forward energy",
     "[excited] Sikerült! Megvan!"),
    ("[panicked, speaking fast]", "fear, urgency, rushing the words",
     "[panicked, speaking fast] Futás, futás, futás!"),
    ("[shouting]", "full-voice shout across a battlefield",
     "[shouting] Vigyázz, mögötted!"),
    ("[whispering]", "quiet, intimate or menacing",
     "[whispering] Közelebb. Még közelebb."),
    ("[tired]", "exhaustion, resignation, no energy",
     "[tired] Még egyszer ezt nem csinálom végig."),
    ("[sad]", "genuine sorrow, deflation",
     "[sad] Elment. Tényleg elment."),
    ("[singing]", "sung rather than spoken; use only for actual songs",
     "[singing] Konga, konga, konga!"),
)

#: Point events.  They mark a moment, not a mood.
EVENTS: tuple[tuple[str, str], ...] = (
    ("[laughs]", "a laugh inside or at the end of the line"),
    ("[sighs]", "an audible sigh, usually before or after the sentence"),
    ("[shaky breath]", "a trembling inhale; only where the line is long enough"),
)

#: Word-scoped tags.  They must be closed, and they sit inside the Hungarian
#: text because they attach to specific words.
SCOPED: tuple[tuple[str, str], ...] = (
    ("<emphasis>…</emphasis>", "stress on the enclosed word"),
    ("<whisper>…</whisper>", "only the enclosed words are whispered"),
    ("<slow>…</slow>", "the enclosed phrase is drawn out"),
    ("<fast>…</fast>", "the enclosed phrase is rushed"),
)

RULES: tuple[str, ...] = (
    "Square brackets are control syntax, never dialogue. Hungarian text must "
    "never contain a bracketed word or phrase.",
    "One direction per line is the default and the safest. Put it at the very "
    "start of the tags field. Two only when the performance genuinely has two "
    "components, e.g. [panicked, speaking fast].",
    "A direction persists until another direction replaces it. It is not "
    "switched off at the end of a sentence.",
    "Word-scoped tags go inside the Hungarian sentence and must always be "
    "closed: <emphasis>szó</emphasis>. Never leave one open.",
    "Leave the tags field empty when the line is already carried by its words "
    "and the character's baseline. Over-tagging flattens everything; the tag "
    "must mark a deviation from how this character normally speaks.",
    "Never use ellipses (…) to suggest a pause, and never add [pause] unless "
    "the line is longer than roughly three seconds and the beat is "
    "dramatically essential. Both are documented triggers of runaway silence.",
    "Do not use ALL CAPS to mean shouting. Use [shouting].",
    "Question marks and exclamation marks are ordinary Hungarian punctuation "
    "and are encouraged; they are the model's only reliable intonation cue.",
    "Sing only where the source line is genuinely sung, and mark it [singing].",
    "Tags are English tokens. The words around them are Hungarian. Do not "
    "translate a tag, and do not invent one outside this vocabulary.",
)


def vocabulary_table() -> list[tuple[str, str, str]]:
    return list(VOCABULARY)


def event_table() -> list[tuple[str, str]]:
    return list(EVENTS)


def scoped_table() -> list[tuple[str, str]]:
    return list(SCOPED)


def example_defects() -> list[str]:
    """Check the examples against the rules they illustrate.

    A worked example teaches a model more reliably than a stated rule, so an
    example that breaks a rule is a defect with real consequences: the whole
    session's output inherits the habit.
    """
    problems: list[str] = []
    for tag, _meaning, example in VOCABULARY:
        text = example.split("]", 1)[1] if example.startswith("[") else example
        text = text.strip()
        if "\u2026" in text or "..." in text:
            problems.append(f"{tag}: example uses an ellipsis")
        if "[" in text or "]" in text:
            problems.append(f"{tag}: example has a square bracket in the Hungarian")
        for word in text.split():
            letters = "".join(ch for ch in word if ch.isalpha())
            if len(letters) > 2 and letters.isupper():
                problems.append(f"{tag}: example uses ALL CAPS for '{word}'")
    for tag, _meaning in EVENTS:
        if not tag.endswith("]"):
            problems.append(f"{tag}: malformed event tag")
    for tag, _meaning in SCOPED:
        open_tag, close_tag = tag.split("\u2026")
        if close_tag != open_tag.replace("<", "</", 1):
            problems.append(f"{tag}: scoped tag is not closed by its own name")
    return problems
