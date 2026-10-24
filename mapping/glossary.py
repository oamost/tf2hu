"""Shared Hungarian glossary for the TF2 dub.

Consistency across 29 independent translation sessions is only possible if the
translator is handed the same decisions every time.  This module is that single
source: every package embeds it verbatim, so no speaker is translated against a
different vocabulary.

Two rules dominate:

* Proper names and class names stay English.  The Hungarian TF2 community uses
  ``Scout``, ``Spy``, ``Mann Co.`` and ``ÜberCharge`` untranslated, and a dub
  that renames them sounds like a different game.
* Anything spoken by a character may be colloquial.  The glossary fixes meaning,
  not register; the per-speaker brief fixes register.
"""

from __future__ import annotations

#: term -> (Hungarian, note).  ``note`` explains a decision where the obvious
#: translation would be wrong.
GLOSSARY: dict[str, tuple[str, str]] = {
    # --- world and factions ------------------------------------------------
    "RED": ("RED", "team name, never translated"),
    "BLU": ("BLU", "team name, never translated"),
    "Mann Co.": ("Mann Co.", "company name, never translated"),
    "TF2": ("TF2", ""),
    "Gravel War": ("kavicsháború", "the Mann brothers' war; lower case"),
    "gravel": ("kavics", "the Mann brothers' obsession; keep it concrete"),
    "the Administrator": ("az Adminisztrátor", ""),
    "Merasmus": ("Merasmus", ""),
    "Bombinomicon": ("Bombinomicon", ""),
    "Saxton Hale": ("Saxton Hale", ""),
    "Miss Pauling": ("Miss Pauling", "never 'Pauling kisasszony'"),
    "MONOCULUS": ("MONOCULUS", ""),
    "Horsemann": ("Horsemann", ""),
    "Redmond": ("Redmond", ""),
    "Blutarch": ("Blutarch", ""),
    "Zepheniah": ("Zepheniah", ""),
    "Wheatley": ("Wheatley", ""),
    # --- classes (stay English) -------------------------------------------
    "Scout": ("Scout", "class name, never translated"),
    "Soldier": ("Soldier", "class name, never translated"),
    "Pyro": ("Pyro", "class name, never translated"),
    "Demoman": ("Demoman", "class name, never translated"),
    "Heavy": ("Heavy", "class name, never translated"),
    "Engineer": ("Engineer", "class name, never translated"),
    "Medic": ("Medic", "class name, never translated"),
    "Sniper": ("Sniper", "class name, never translated"),
    "Spy": ("Spy", "class name, never translated"),
    # --- game objects -----------------------------------------------------
    "ÜberCharge": ("ÜberCharge", "community form, never translated"),
    "Sentry": ("Sentry", ""),
    "Dispenser": ("Dispenser", ""),
    "Teleporter": ("Teleporter", ""),
    "Sentry Buster": ("Sentry Buster", ""),
    "Spy-bot": ("Spy-bot", ""),
    "control point": ("ellenőrzőpont", ""),
    "the intelligence": ("a hírszerzési anyag", "colloquially 'a cucc' is allowed"),
    "intel": ("hírszerzési anyag", ""),
    "payload": ("payload", "community form"),
    "the cart": ("a kocsi", ""),
    "capture the flag": ("zászlófoglalás", ""),
    "checkpoint": ("ellenőrzőpont", ""),
    "resupply": ("utánpótlás", ""),
    "spawn room": ("spawn", "community form"),
    # --- MvM --------------------------------------------------------------
    "wave": ("hullám", "MvM wave"),
    "the hatch": ("az akna", "the bomb delivery point"),
    "bomb carrier": ("bombavivő", ""),
    "Upgrade Station": ("fejlesztőállomás", ""),
    "Mann Up Mode": ("Mann Up mód", ""),
    "loot": ("zsákmány", ""),
    "contract": ("szerződés", ""),
    "tank": ("tank", ""),
    "giant robot": ("óriásrobot", ""),
    "robot": ("robot", ""),
    # --- items and taunts -------------------------------------------------
    "Sandvich": ("Sandvich", "item name, keep"),
    "Jarate": ("Jarate", "item name, keep"),
    "Sapper": ("Sapper", ""),
    "Medi Gun": ("Medi Gun", ""),
    "minigun": ("minigun", ""),
    "rocket launcher": ("rakétavető", ""),
    "sticky bomb": ("tapadóbomba", ""),
    "the Wheel of Fate": ("a Sors kereke", ""),
    "Eternaween": ("Eternaween", "event name, keep"),
    "the Witching Hour": ("a boszorkányóra", ""),
    # --- forms of address -------------------------------------------------
    "son": ("fiam", "Engineer's habitual address"),
    "mate": ("haver", "Sniper's habitual address"),
    "doc": ("doki", "Demoman addressing the Medic"),
    "maggots": ("férgek", "Soldier addressing everyone"),
    "ladies": ("hölgyeim", ""),
    "gentlemen": ("urak", ""),
    "fools": ("bolondok", ""),
    "imbecile": ("hülye", ""),
}

#: Names that must never be translated, listed separately so a package can state
#: the rule in one line instead of repeating it per entry.
NEVER_TRANSLATE = (
    "Scout", "Soldier", "Pyro", "Demoman", "Heavy", "Engineer", "Medic",
    "Sniper", "Spy", "RED", "BLU", "Mann Co.", "Saxton Hale", "Merasmus",
    "Bombinomicon", "MONOCULUS", "Horsemann", "Redmond", "Blutarch",
    "Zepheniah", "Wheatley", "Miss Pauling", "ÜberCharge", "Eternaween",
)


def table_rows() -> list[tuple[str, str, str]]:
    """Glossary as (english, hungarian, note) rows, alphabetical by English."""
    return [(en, hu, note) for en, (hu, note) in sorted(GLOSSARY.items(),
                                                       key=lambda kv: kv[0].lower())]
