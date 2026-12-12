"""Speaker roster for the TF2 Hungarian dub.

Every file in the installed English voice corpus is attributed to exactly one
voice owner, or to the non-speech sound-effect group.  Attribution is derived
from the file's own path and name, never guessed from audio, so it is
deterministic and auditable.

The module also carries the per-speaker dubbing brief.  The brief is the only
place where a translation package learns how a character speaks, which
Hungarian register they use, and which verbal habits must survive translation.
"""

from __future__ import annotations

import csv
from dataclasses import dataclass, field
from pathlib import Path

# ---------------------------------------------------------------------------
# Speaker identity
# ---------------------------------------------------------------------------

#: Canonical slug -> display name.  Order is the order packages are produced in:
#: the nine classes first, then the narrators, then the event characters.
SPEAKERS: dict[str, str] = {
    "scout": "Scout",
    "soldier": "Soldier",
    "pyro": "Pyro",
    "demoman": "Demoman",
    "heavy": "Heavy",
    "engineer": "Engineer",
    "medic": "Medic",
    "sniper": "Sniper",
    "spy": "Spy",
    "administrator": "The Administrator",
    "pauling": "Miss Pauling",
    "merasmus": "Merasmus",
    "bombinomicon": "The Bombinomicon",
    "redmond": "Redmond Mann",
    "blutarch": "Blutarch Mann",
    "mann_brothers": "Redmond and Blutarch (shared lines)",
    "wheatley": "Wheatley",
    "hhh": "Horseless Headless Horsemann",
    "bot_worker": "Tiny robot worker",
    "monoculus": "MONOCULUS",
}

#: Non-speech group.  These files carry no language at all, so they are copied
#: unchanged; they are tracked separately so that "no speaker" never means
#: "forgotten".
SFX = "sfx"

CLASSES = (
    "scout", "soldier", "pyro", "demoman", "heavy",
    "engineer", "medic", "sniper", "spy",
)

_CLASS_ALIASES = {
    "demo": "demoman",
    "demoman": "demoman",
    "eng": "engineer",
    "engy": "engineer",
    "engineer": "engineer",
    "hvy": "heavy",
    "sol": "soldier",
    "snp": "sniper",
    "med": "medic",
    "pyr": "pyro",
}

#: Directory-level attribution: a path below one of these directories belongs
#: to that speaker unless a more specific rule below overrides it.
_DIR_SPEAKER = {
    "pauling": "pauling",
    "halloween_merasmus": "merasmus",
    "halloween_bombinomicon": "bombinomicon",
    "items": "wheatley",          # only items/wheatley_sapper exists
    "bot_worker": "bot_worker",
}

#: Root-level name prefixes that identify a non-class owner.  Longest first,
#: because "sf13_mannbros" must be tested before "sf13_".
_PREFIX_SPEAKER = (
    ("sf13_mannbros", "mann_brothers"),
    ("sf13_redmond", "redmond"),
    ("sf13_blutarch", "blutarch"),
    ("sf13_bcon", "bombinomicon"),
    ("sf12_bcon", "merasmus"),        # Merasmus summoning the book, merasmus dir
    ("sf13_merasmus", "merasmus"),
    ("sf14_merasmus", "merasmus"),
    ("hall2015_", "merasmus"),
    ("wheatley_", "wheatley"),
    ("tinybot", "bot_worker"),
    ("eyeball", "monoculus"),
    ("knight", "hhh"),
    ("sword_", "hhh"),
    ("announcer", "administrator"),
    ("intel_", "administrator"),
    ("mvm_", "administrator"),        # MvM mission announcements
    ("plng_", "pauling"),
    ("mtt_", "administrator"),
    ("halloween_boo", "merasmus"),
)

#: Non-speech files.  Matched on the file name without its directory, so the
#: rule cannot accidentally capture a dialogue line that shares a syllable.
_SFX_NAMES = (
    "taunt_flip_land", "whistle_", "rimshot", "skateboard_loop",
    "halloween_scream", "halloween_moan", "halloween_haunted",
    "wolf_howl", "burp", "sandwicheat", "puff", "null", "test_one",
    "test_two", "medic1", "medic2",
)


def _strip_ext(name: str) -> str:
    return name.rsplit(".", 1)[0] if "." in name else name


#: Owner decisions that beat every path rule (mapping/speaker_overrides.tsv).  Loaded
#: once; a missing or empty table is a no-op.  Keyed by the path relative to sound/vo/,
#: so the same table works for a corpus path, a "./"-prefixed path and a bare name.
_OVERRIDES_PATH = Path(__file__).resolve().with_name("speaker_overrides.tsv")
_OVERRIDES: dict[str, str] | None = None


def _normalize_key(path: str) -> str:
    text = (path or "").strip().replace("\\", "/")
    previous = None
    while text != previous:                      # strip ./ and sound/vo/ until stable (defensive)
        previous = text
        while text.startswith("./"):
            text = text[2:]
        if text.startswith("sound/vo/"):
            text = text[len("sound/vo/"):]
    return text


def _overrides() -> dict[str, str]:
    global _OVERRIDES
    if _OVERRIDES is None:
        table: dict[str, str] = {}
        if _OVERRIDES_PATH.is_file():
            with _OVERRIDES_PATH.open(encoding="utf-8", newline="") as stream:
                for row in csv.reader(stream, delimiter="\t"):
                    if len(row) >= 2 and row[0].strip() and row[0].strip() != "path":
                        table[_normalize_key(row[0])] = row[1].strip()
        _OVERRIDES = table
    return _OVERRIDES


def classify(path: str) -> str:
    """Return the speaker slug for a corpus-relative path, or ``SFX``.

    ``path`` is relative to ``sound/vo/`` and keeps its original case.  An
    owner override (mapping/speaker_overrides.tsv) always wins over every rule.
    """
    override = _overrides().get(_normalize_key(path))
    if override:
        return override
    low = path.lower()
    parts = low.split("/")
    base = _strip_ext(parts[-1])

    # 1. Non-speech, by file name.
    for token in _SFX_NAMES:
        if base.startswith(token):
            return SFX

    # 2. Directory ownership.
    top = parts[0]
    if top == "taunts" and len(parts) > 2:
        cls = _CLASS_ALIASES.get(parts[1], parts[1])
        if cls in SPEAKERS:
            return cls
    if top in _DIR_SPEAKER:
        if top == "items":
            # items/ holds the Wheatley sapper only; anything else is unknown.
            return _DIR_SPEAKER[top] if "wheatley" in low else "unknown"
        return _DIR_SPEAKER[top]
    if top == "halloween_mann_brothers":
        for token, slug in _PREFIX_SPEAKER[:3]:
            if base.startswith(token):
                return slug
        return "mann_brothers"

    # 3. MvM and competitive, whose file names carry the class.
    if top == "mvm":
        for cls in CLASSES:
            if base.startswith(cls):
                return cls
        return "unknown"
    if top == "compmode":
        if base.startswith("cm_admin"):
            return "administrator"
        for cls in CLASSES:
            if base.startswith("cm_" + cls):
                return cls
        # All competitive callouts are class lines; shorter aliases must be
        # tested explicitly because they do not share the full name.
        for alias, cls in _CLASS_ALIASES.items():
            if base.startswith("cm_" + alias):
                return cls
        return "unknown"

    # 4. Root and remaining directories, by name prefix.
    for prefix, slug in _PREFIX_SPEAKER:
        if base.startswith(prefix):
            return slug
    for cls in CLASSES:
        if base.startswith(cls):
            return cls
    for alias, cls in _CLASS_ALIASES.items():
        if base.startswith(alias + "_"):
            return cls

    return "unknown"


# ---------------------------------------------------------------------------
# Dubbing briefs
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class Profile:
    """What a translator and a voice director need to know about one owner."""

    name: str
    register: str          # Hungarian tegezés / magázás decision
    voice: str             # who the character is and how they sound
    habits: str            # verbal tics, catchphrases, traps
    non_verbal: bool = False
    notes: tuple[str, ...] = field(default_factory=tuple)


PROFILES: dict[str, Profile] = {
    "scout": Profile(
        name="Scout",
        register="tegezés",
        voice=(
            "A 23-year-old Boston street kid who talks twice as fast as everyone "
            "else and never lets a sentence end quietly. Cocky, impatient, "
            "sarcastic, always slightly out of breath from running. He is the "
            "youngest of eight brothers and it shows in how he argues."
        ),
        habits=(
            "Rapid-fire delivery, dropped consonants, slang instead of nouns. "
            "Hungarian: pesti vagány, nem vidéki. Használj rövid, pattogó "
            "mondatokat; a csúfolódás legyen konkrét, ne általános. "
            "'Yeah, yeah' típusú töltelék -> 'Ja, ja', ne 'Igen, igen'."
        ),
    ),
    "soldier": Profile(
        name="Soldier",
        register="tegezés",
        voice=(
            "A jingoistic, painfully sincere American who treats a cartoon war "
            "as a sacred duty. Deaf to nuance, immune to irony, permanently at "
            "maximum volume. When he is quiet it is somehow worse."
        ),
        habits=(
            "Ordítás, katonai klisék, harmadik személyű önmeghatározás "
            "('a Soldier nem hátrál'). A humor a túlzott komolyságból jön: "
            "soha ne jelezd, hogy vicces. Felkiáltásoknál is tartsd a "
            "szótagszámot, mert a sorok rövidek."
        ),
    ),
    "pyro": Profile(
        name="Pyro",
        register="nincs szöveg",
        voice=(
            "A masked figure of unknown identity who speaks only in muffled, "
            "cheerful vocalisation. Every language version of the game leaves "
            "Pyro unvoiced; the mumble is the character."
        ),
        habits=(
            "Nem fordítható. A magyar változat sem ad neki szavakat: a "
            "mormogás marad, csak a felirat és a kontextus magyar."
        ),
        non_verbal=True,
        notes=(
            "A handful of Pyro lines are real words in the source (taunt "
            "exclamations). Those are translated; the mumbles are carried.",
        ),
    ),
    "demoman": Profile(
        name="Demoman",
        register="tegezés",
        voice=(
            "A one-eyed Scottish demolition expert in a permanent state of "
            "cheerful drunkenness. Warm, loud, sentimental, then suddenly "
            "furious. Laughs at his own disasters."
        ),
        habits=(
            "Skótos hangzás, de ne karikírozd: a részegség a ritmusban legyen, "
            "ne a torz beszédben. Káromkodás helyett találj magyar "
            "jellegzetességet. 'Lads' -> 'fiúk', 'srácok'."
        ),
    ),
    "heavy": Profile(
        name="Heavy",
        register="tegezés",
        voice=(
            "A huge Russian who speaks slowly, calmly and without decoration. "
            "Not stupid: patient. He says exactly what he means and expects "
            "others to do the same."
        ),
        habits=(
            "KRITIKUS: Heavy harmadik személyben beszél magáról "
            "('Heavy nem érti', 'Heavy megvárja'). Ez a karakter legfontosabb "
            "nyelvi jegye, minden sorban tartsd meg. Rövid mondatok, kevés "
            "mellékmondat, nincs nyafogás."
        ),
    ),
    "engineer": Profile(
        name="Engineer",
        register="tegezés",
        voice=(
            "A calm Texas engineer twice everyone's age, the only adult in the "
            "room. Unhurried, friendly, quietly lethal. Calls people 'son' and "
            "means it kindly."
        ),
        habits=(
            "Nyugodt tempó, rövid, kerek mondatok. 'Son' -> 'fiam', de csak "
            "akkor, ha a mondat is úgy hangzik. Soha ne siettess egy "
            "Engineer-sort: a lassúság a humor forrása."
        ),
    ),
    "medic": Profile(
        name="Medic",
        register="tegezés",
        voice=(
            "A German doctor who is delighted by suffering and considers "
            "everyone a specimen. Cheerful, precise, unnervingly curious. "
            "Laughs at things that are not funny."
        ),
        habits=(
            "Németes szórend- és szókincsszínezet, de magyarul érthetően. "
            "Tudományos kíváncsiság a borzalom helyett: a borzalom tény, a "
            "hangulat vidám. 'Ja' maradhat, de ne legyen minden sorban."
        ),
    ),
    "sniper": Profile(
        name="Sniper",
        register="tegezés",
        voice=(
            "A dry Australian professional who finds everything faintly "
            "ridiculous and says so in as few words as possible. No bluster, "
            "no warmth, precise insults."
        ),
        habits=(
            "Száraz, rövid, halk. A poén a tömörségben van: ha egy sor "
            "magyarul hosszabb lesz, vágd le a végét, ne a csattanót. "
            "'Mate' -> 'haver', 'pajtás', de mértékkel."
        ),
    ),
    "spy": Profile(
        name="Spy",
        register="magázás",
        voice=(
            "An elegant French spy who considers everyone else badly dressed "
            "and badly raised. Never raises his voice; the threat is in the "
            "politeness. Speaks to enemies and teammates alike with icy formality."
        ),
        habits=(
            "KRITIKUS: Spy magázódik, még a csapattársait is. Ez a "
            "legfontosabb magyar jegy. Finom, hosszú mondatok, franciás "
            "elegáns szókincs, sértés selyemkesztyűben. Soha ne ordítson."
        ),
    ),
    "administrator": Profile(
        name="The Administrator",
        register="magázás",
        voice=(
            "The unseen owner of the war. Cold, clipped, absolute authority. "
            "Speaks in commands and verdicts; never explains, never pleads. "
            "Older woman, no warmth left."
        ),
        habits=(
            "Rövid, kemény mondatok, magázás. Nincs benne bizonytalanság és "
            "nincs benne humor. A fenyegetés tényközlés formájában hangzik el."
        ),
    ),
    "pauling": Profile(
        name="Miss Pauling",
        register="tegezés",
        voice=(
            "The Administrator's overworked assistant: efficient, a little "
            "nervous, permanently mid-task. Professional tone that keeps "
            "slipping into something more human."
        ),
        habits=(
            "Gyors, pontos, kissé kapkodó. A humor abból jön, hogy komolyan "
            "vesz valami abszurdat. Magázás helyett tegezés, mert a "
            "zsoldosokkal egy szinten beszél."
        ),
    ),
    "merasmus": Profile(
        name="Merasmus",
        register="magázás",
        voice=(
            "A theatrical, resentful wizard and former roommate of the "
            "Soldier. Grandiose stage magician cadence, wounded dignity, "
            "sudden petty rage."
        ),
        habits=(
            "Színpadi varázsló: fennkölt, magázó, önmagát bemutató. A "
            "latinos varázsigéket ne fordítsd le, csak írd át magyaros "
            "hangzásra. A méltósága folyton sérül, és ezt minden sorban "
            "érezni kell."
        ),
    ),
    "bombinomicon": Profile(
        name="The Bombinomicon",
        register="magázás",
        voice=(
            "A screaming demonic book. Every line is an offer, a threat or a "
            "taunt, delivered at full volume by something with no throat."
        ),
        habits=(
            "Harsány, gonosz, rövid. Nincs benne kétely. A magyar legyen "
            "fenyegető, ne meseszerű."
        ),
    ),
    "redmond": Profile(
        name="Redmond Mann",
        register="magázás",
        voice=(
            "Ancient, decaying gravel magnate, permanently on the edge of "
            "death and delighted about it. Vicious towards his brother, "
            "sentimental about gravel."
        ),
        habits=(
            "Öreguras, magázó, kifinomult gonoszság. A testvérgyűlölet "
            "udvariasan, de kíméletlenül hangzik el."
        ),
    ),
    "blutarch": Profile(
        name="Blutarch Mann",
        register="magázás",
        voice=(
            "Redmond's twin, equally ancient and equally petty. Whinier, "
            "more indignant, quicker to sulk."
        ),
        habits=(
            "Mint Redmond, de sértődékenyebb. A panasz legyen méltóságteljes, "
            "ne nyafogó."
        ),
    ),
    "mann_brothers": Profile(
        name="Redmond and Blutarch (shared lines)",
        register="magázás",
        voice=(
            "Lines where both brothers speak in turn. Two voices, one "
            "recording; the Hungarian must keep the turns clearly separated."
        ),
        habits=(
            "A soron belül váltakozó beszélőket a magyar szövegben is "
            "jelöld, de a fordítás maradjon folyamatos, egy felvételre "
            "alkalmas."
        ),
    ),
    "wheatley": Profile(
        name="Wheatley",
        register="tegezés",
        voice=(
            "A well-meaning, catastrophically unqualified British intelligence "
            "core. Rambling, over-friendly, apologises constantly and blames "
            "everyone else within the same sentence."
        ),
        habits=(
            "Fecsegő, önmagát félbeszakító, brit udvariasság. A magyar "
            "legyen közvetlen és kicsit ügyetlen, ne váljon műveltté."
        ),
    ),
    "hhh": Profile(
        name="Horseless Headless Horsemann",
        register="nincs szó",
        voice=(
            "A wordless headless axe-wielding horror: cries, roars, and other "
            "nonverbal sounds only; never spoken words."
        ),
        habits="Nincs fordítható szöveg; a hang marad.",
        non_verbal=True,
    ),
    "bot_worker": Profile(
        name="Tiny robot worker",
        register="nincs megszólítás",
        voice="A tiny synthetic robot with short mechanical English phrases and vocal beeps.",
        habits=("Rövid, gépies mondatok; a szavakat és kimondott hangutánzó "
                "szótagokat fordítsd, a kifejezetten nem verbális hangokat tartsd meg."),
    ),
    "monoculus": Profile(
        name="MONOCULUS",
        register="nincs szó",
        voice="A giant floating eyeball demon. Roars and laughs only.",
        habits="Nincs fordítható szöveg; a hang marad.",
        non_verbal=True,
    ),
}

#: Group brief shown once in packages that combine several owners, so that the
#: translator does not confuse a competitive callout with a casual response.
REGISTER_NOTE = (
    "Hungarian register is a character decision, not a style preference: "
    "tegezés and magázás are listed per speaker above and must be held "
    "consistently across every line of that speaker."
)


def order_key(slug: str) -> tuple[int, str]:
    """Stable production order: classes first, then everyone else."""
    if slug in CLASSES:
        return (0, slug)
    return (1, slug)


def all_speakers() -> list[str]:
    return sorted(SPEAKERS, key=order_key)
