"""Shared Hungarian glossary for the TF2 dub.

Consistency across 29 independent translation sessions is only possible if the
translator is handed the same decisions every time.  This module is that single
source: every package embeds it verbatim, so no speaker is translated against a
different vocabulary.

Three rules dominate:

* **The game's own Hungarian wins.**  The installation ships an official Hungarian
  localisation (``input/resource/tf_hungarian.txt``), so the terminology is not
  ours to invent: where a token exists, this glossary uses it, and the note names
  the token so the decision can be re-checked rather than remembered.  That is
  why the class names are Hungarian here - the HUD says FELDERÍTŐ, not Scout.
* **Proper names still stay.**  Fictional people and companies are names, not
  vocabulary: Mann Co., Saxton Hale, Merasmus, RED and BLU are never translated,
  however the surrounding words are.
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
    "the tickets": ("a jegyek", "Merasmus's Halloween carnival tickets"),
    "Bombinomicon": ("Bombanomicon", "official spelling (TF_Bombinomicon_Badge) differs from the English"),
    "Saxton Hale": ("Saxton Hale", ""),
    "Miss Pauling": ("Miss Pauling", "never 'Pauling kisasszony'"),
    "Pauling": ("Pauling", "the surname on its own; 151 lines, mostly her own contracts"),
    "MONOCULUS": ("MONOCULUS", ""),
    "Horsemann": ("Horsemann", ""),
    "Redmond": ("Redmond", ""),
    "Blutarch": ("Blutarch", ""),
    "Zepheniah": ("Zepheniah", ""),
    "Wheatley": ("Wheatley", ""),
    # --- classes (official Hungarian names) -------------------------------
    "Scout": ("Felderítő", "official, TF_Class_Name_Scout"),
    "Soldier": ("Katona", "official, TF_Class_Name_Soldier"),
    "Pyro": ("Piró", "official, TF_Class_Name_Pyro"),
    "Demoman": ("Robbantós", "official, TF_Class_Name_Demoman"),
    "Heavy": ("Gépágyús", "official, TF_Class_Name_HWGuy; also what Heavy calls himself in the third person"),
    "Engineer": ("Mérnök", "official, TF_Class_Name_Engineer"),
    "Medic": ("Szanitéc", "official, TF_Class_Name_Medic"),
    "Sniper": ("Mesterlövész", "official, TF_Class_Name_Sniper"),
    "Spy": ("Kém", "official, TF_Class_Name_Spy"),
    # --- game objects -----------------------------------------------------
    "ÜberCharge": ("Übertöltés", "official, TF_Ubercharge; the community says 'uber'"),
    "Sentry": ("Őrtorony", "official, Sentry Gun"),
    "Dispenser": ("adagoló", "official, 'Dispenser Here' -> 'Adagolót ide'"),
    "Teleporter": ("teleport", "official, 'Teleporter Here' -> 'Teleportot ide'"),
    "Sentry Buster": ("Őrtorony-robbantó", "no official token; built from the official Őrtorony"),
    "Spy-bot": ("Kém-bot", "official pattern: class name + -bot"),
    "control point": ("ellenőrzőpont", "official, TF_ControlPoint"),
    "the intelligence": ("az információ", "official, TF_Intelligence; colloquially 'a cucc' is allowed"),
    "intel": ("információ", "official; colloquially 'a cucc' is allowed"),
    "payload": ("bomba", "official gametype name; the cart itself is 'a kocsi'"),
    "the cart": ("a kocsi", ""),
    "capture the flag": ("zászlórablás", "official, Gametype_CTF"),
    "checkpoint": ("ellenőrzőpont", ""),
    "resupply": ("ellátmány", "official, TF_Resupply"),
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
    "Sandvich": ("Szendvics", "official, TF_Unique_Achievement_LunchBox"),
    "Jarate": ("Vizelharc", "official, TF_ImportPreview_Effect2"),
    "Sapper": ("Mentesítő", "official, TF_Weapon_Spy_Sapper"),
    "Medi Gun": ("gyógypuska", "official, TF_Weapon_Medigun"),
    "minigun": ("gépágyú", "official, TF_Weapon_Minigun"),
    "rocket launcher": ("rakétavető", ""),
    "sticky bomb": ("tapadóbomba", ""),
    "the Wheel of Fate": ("a Sors kereke", ""),
    "Eternaween": ("Örökkéloween", "official, Vote_Eternaween"),
    "the Witching Hour": ("a boszorkányóra", ""),
    # --- forms of address -------------------------------------------------
    "son": ("fiam", "Engineer's habitual address"),
    "mate": ("haver", "Sniper's habitual address"),
    "doc": ("doki", "Demoman addressing the Medic"),
    "Doctor": ("Doktor", "how the others address the Medic; not the class name Szanitéc"),
    "Demo": ("Robbantós", "the clipped name others use; Hungarian has no natural short form"),
    "maggots": ("férgek", "Soldier addressing everyone"),
    "ladies": ("hölgyeim", ""),
    "gentlemen": ("urak", ""),
    "fools": ("bolondok", ""),
    "imbecile": ("hülye", ""),
}

#: Names that must never be translated, listed separately so a package can state
#: the rule in one line instead of repeating it per entry.
NEVER_TRANSLATE = (
    "RED", "BLU", "Mann Co.", "Saxton Hale", "Merasmus", "MONOCULUS",
    "Horsemann", "Redmond", "Blutarch", "Zepheniah", "Wheatley",
    "Miss Pauling",
)


def table_rows() -> list[tuple[str, str, str]]:
    """Glossary as (english, hungarian, note) rows, alphabetical by English."""
    return [(en, hu, note) for en, (hu, note) in sorted(GLOSSARY.items(),
                                                       key=lambda kv: kv[0].lower())]
