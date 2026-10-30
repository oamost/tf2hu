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
    ("[sarcastic]", "dry, mocking, meaning the opposite of the words",
     "[sarcastic] Milyen remek ötlet volt ez."),
    ("[satisfied]", "content, pleased the job is done",
     "[satisfied] Rendben, ez így jó."),
    ("[confident]", "assured, self-possessed, in control",
     "[confident] Ez most a tiéd, nem a tiéd."),
    ("[determined]", "resolute, set firmly on a course",
     "[determined] Ezt most befejezem."),
    ("[contemptuous]", "open disdain, looking down on the other person",
     "[contemptuous] Csak nézd, mit csinálsz."),
    ("[disdainful]", "cool scorn, unimpressed superiority",
     "[disdainful] Nem érdemes veled foglalkoznom."),
    ("[proud]", "pleased with oneself, dignified",
     "[proud] Ezt most megcsináltam."),
    ("[delighted]", "bright pleasure, pleased surprise",
     "[delighted] Hát, ez tetszik!"),
    ("[happy]", "plain contentment, a good mood",
     "[happy] Jó napom van ma."),
    ("[grateful]", "sincere thanks, warm appreciation",
     "[grateful] Köszönöm, tényleg."),
    ("[scared]", "frightened, wary",
     "[scared] Mi az isten az?"),
    ("[worried]", "anxious, concerned about the outcome",
     "[worried] Remélem, minden rendben lesz."),
    ("[frustrated]", "irritated, blocked, exasperated",
     "[frustrated] Már megint ez?"),
    ("[disappointed]", "let down, a deflated expectation",
     "[disappointed] Hát, vártam tőled többet."),
    ("[disgusted]", "revulsion, turned off by what is seen",
     "[disgusted] Hm, ez most mi volt?"),
    ("[embarrassed]", "self-conscious, flustered",
     "[embarrassed] Bocsánat, nem erre számítottam."),
    ("[upset]", "distressed, troubled",
     "[upset] Ez most nem jó."),
    ("[surprised]", "taken aback, startled",
     "[surprised] Hát, nem ezt vártam!"),
    ("[confused]", "puzzled, not following",
     "[confused] Hát, ez most mit jelent?"),
    ("[curious]", "genuinely interested, leaning in",
     "[curious] Hát, ezt elmesélnéd?"),
    ("[resigned]", "accepting an unwelcome fate",
     "[resigned] Hát, ilyen a sors."),
    ("[regretful]", "sorry, wishing it were otherwise",
     "[regretful] Sajnálom, hogy így alakult."),
    ("[moved]", "emotionally moved, deeply touched",
     "[moved] Ez a leggyönyörűbb, amit valaha hallottam."),
    ("[bored]", "listless, unimpressed, low energy",
     "[bored] Megint ez? Várj már."),
    ("[indifferent]", "unconcerned, it does not matter",
     "[indifferent] Legyen, mindegy."),
    ("[calm]", "even, controlled, unhurried",
     "[calm] Maradj csendben, és hallgass."),
    ("[nostalgic]", "wistful, fondly recalling the past",
     "[nostalgic] Régen milyen jók voltak."),
    ("[nervous]", "jittery, on edge, barely contained",
     "[nervous] Remélem, minden rendben marad."),
    ("[uncertain]", "unsure, not committed to an answer",
     "[uncertain] Hát, nem tudom, lehet."),
    ("[anxious]", "worried, apprehensive about the outcome",
     "[anxious] Remélem, nem tört semmi."),
    ("[optimistic]", "confidently positive, expecting the best",
     "[optimistic] Biztos minden jól lesz!"),
    ("[hopeful]", "cautiously positive, wishing for the best",
     "[hopeful] Talán mégis sikerül."),
    ("[doubtful]", "skeptical, not convinced",
     "[doubtful] Hm, nem hiszem."),
    ("[sympathetic]", "warm, understanding, on their side",
     "[sympathetic] Értem, tényleg."),
    ("[empathetic]", "deeply in tune with the other person's feeling",
     "[empathetic] Érzem, hogy fáj."),
    ("[screaming]", "full-throated scream, high volume",
     "[screaming] Jaj, a pokol!"),
    ("[hysterical]", "overwrought, on the edge of tears or laughter",
     "[hysterical] Oh, a dráma!"),
    ("[jealous]", "stinging, envious, a little bitter",
     "[jealous] Szóval őt kedveled többet?"),
    ("[in a hurry tone]", "rushed, pressing for time",
     "[in a hurry tone] Gyere, nincs időnk!"),
    ("[relaxed]", "at ease, unstrained, comfortable",
     "[relaxed] Jó, most már pihenhetek."),
    ("[emphasis]", "stress the delivery, punch the line",
     "[emphasis] Most hallgasz, amit mondok."),
)

#: Point events.  They mark a moment, not a mood.
EVENTS: tuple[tuple[str, str], ...] = (
    ("[laughs]", "a laugh inside or at the end of the line"),
    ("[sighs]", "an audible sigh, usually before or after the sentence"),
    ("[shaky breath]", "a trembling inhale; only where the line is long enough"),
    ("[laughing]", "amused, laughing through the line"),
    ("[chuckling]", "a short, quiet laugh, often at the end"),
    ("[sighing]", "a sustained sigh, weariness or relief"),
    ("[gasping]", "a sharp intake of breath, shock or effort"),
    ("[groaning]", "a low complaint sound, pain or exasperation"),
    ("[sobbing]", "broken, teary breathing, strong emotion"),
    ("[clear throat]", "an audible throat-clear before speaking"),
    ("[panting]", "heavy, labored breathing after exertion"),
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
