"""Per-line situation and delivery for the TF2 Hungarian dub.

The translator needs to know, for every line, not only what is said but when it
is said and how it is performed.  Both are derived here from evidence the game
already carries: the file's own name (which encodes the response concept), the
soundscript category (taunt, MvM, competitive), and the transcript's own
performance annotations.

Nothing in this module guesses audio content.  When the evidence is thin the
description says so, and the raw concept token stays visible, instead of
inventing a situation.
"""

from __future__ import annotations

import re

# ---------------------------------------------------------------------------
# Transcript cleaning
# ---------------------------------------------------------------------------

#: Performance annotations the source transcripts use: ``(singing)``,
#: ``*laughs*``, ``[wolf howl 3]``.  They are direction, never dialogue, and
#: must never reach the speakable text.
_ANNOT = re.compile(r"\((?:[^()]|\([^()]*\))*\)|\*[^*]+\*|\[[^\]]*\]")


def split_annotation(text: str) -> tuple[str, str]:
    """Split a transcript into (speakable english, delivery note).

    ``(singing) "Conga, conga, conga!"`` becomes
    ``("Conga, conga, conga!", "singing")``.
    """
    if not text:
        return "", ""
    notes = [a.strip("()*[] \t").strip() for a in _ANNOT.findall(text)]
    notes = [n for n in notes if n]
    spoken = _ANNOT.sub(" ", text)
    spoken = spoken.replace('"', " ").replace("\u201c", " ").replace("\u201d", " ")
    spoken = re.sub(r"\s+", " ", spoken).strip(" ,;:-")
    return spoken, "; ".join(dict.fromkeys(notes))


# ---------------------------------------------------------------------------
# Vocabulary
# ---------------------------------------------------------------------------

#: Class words as they appear at the start of a file name.  Longest first, or
#: ``soldier`` would be eaten by ``sol`` and ``medic`` by ``med``.
_CLASS_WORDS = tuple(sorted(
    ("scout", "heavy", "hvy", "soldier", "sol", "sniper", "snp", "demoman",
     "demo", "spy", "medic", "med", "engineer", "engy", "engie", "eng", "pyro",
     "pyr"),
    key=len, reverse=True))

#: Tokens that say "robot variant" or "competitive", never part of the concept.
_MARKERS = {"mvm", "m", "norm", "normal", "mght", "mighty", "comp"}

#: Owners whose name prefixes a file but is not part of the concept.  Used to
#: peel a concept down to its response word, so ``announcer_ks`` resolves the
#: same way a bare ``ks`` would.
_OWNER_WORDS = {
    "announcer", "admin", "plng", "pauling", "wheatley", "merasmus",
    "bombinomicon", "bcon", "blutarch", "redmond", "mannbros", "knight",
    "eyeball", "monoculus", "tinybot", "intel", "mtt", "hhh", "sf12", "sf13",
    "sf14", "hall2015", "sapper",
}

#: phase word -> how it reads in a taunt description.
_PHASE = {
    "int": "opening line",
    "start": "opening line",
    "fun": "playful line",
    "pos": "upbeat line",
    "neg": "downbeat line",
    "exert": "physical effort",
    "end": "closing line",
    "win": "winning the minigame",
    "lose": "losing the minigame",
    "success": "successful completion",
    "fail": "failed attempt",
}

#: taunt family word -> what the taunt is called.  Every value reads as a noun
#: phrase that can follow "during the", so the generated sentence is always
#: grammatical.
_TAUNT_FAMILY = {
    "cong": "Conga taunt",
    "conga": "Conga taunt",
    "dosi": "Square Dance taunt",
    "squaredance": "Square Dance taunt",
    "flip": "Flippin' Awesome taunt",
    "rps": "Rock, Paper, Scissors taunt",
    "head": "Headbutt taunt",
    "headbutt": "Headbutt taunt",
    "aerobic": "Mannrobics taunt",
    "highfive": "High Five taunt",
    "kill": "taunt kill",
    "admire": "weapon-admire taunt",
    "sandwich": "Sandvich-eating taunt",
    "pickaxe": "Pickaxe taunt",
    "hatoverheart": "hat-over-heart taunt",
    "fairyprincess": "Fairy Princess taunt",
    "hat": "hat taunt",
    "trade": "trade taunt",
    "tie": "tie taunt",
    "directhit": "Direct Hit taunt",
    "bos": "taunt",
    "kick": "taunt",
    "singing": "taunt",
    "wild": "taunt",
    "motoro": "taunt",
}

#: How an owner prefix is named in the fallback situation.
_OWNER_LABELS = {
    "announcer": "announcer",
    "admin": "announcer",
    "intel": "announcer",
    "mtt": "announcer",
    "plng": "Miss Pauling",
    "pauling": "Miss Pauling",
    "merasmus": "Merasmus",
    "bombinomicon": "Bombinomicon",
    "bcon": "Bombinomicon",
    "blutarch": "Blutarch",
    "redmond": "Redmond",
    "mannbros": "Mann brothers",
    "wheatley": "Wheatley",
    "knight": "Horsemann",
    "hhh": "Horsemann",
    "eyeball": "MONOCULUS",
    "monoculus": "MONOCULUS",
    "tinybot": "robot worker",
    "sapper": "sapper",
}

#: Class aliases used when a victim is named in a domination concept.
_CLASS_ALIASES = {
    "scout": "Scout", "heavy": "Heavy", "hvy": "Heavy", "soldier": "Soldier",
    "sol": "Soldier", "sniper": "Sniper", "snp": "Sniper", "demoman": "Demoman",
    "demo": "Demoman", "demonman": "Demoman", "spy": "Spy", "medic": "Medic",
    "med": "Medic", "engineer": "Engineer", "eng": "Engineer",
    "engie": "Engineer", "engy": "Engineer", "pyro": "Pyro", "pyr": "Pyro",
}


# ---------------------------------------------------------------------------
# Concept extraction
# ---------------------------------------------------------------------------

def concept(path: str) -> str:
    """Return the response concept encoded in a file name.

    ``mvm/mght/demoman_mvm_m_activatecharge01.mp3`` -> ``activatecharge``
    """
    name = path.rsplit("/", 1)[-1].rsplit(".", 1)[0].lower()
    name = re.sub(r"^cm_", "", name)
    for word in _CLASS_WORDS:
        if name.startswith(word + "_") or name == word:
            name = name[len(word) + 1:]
            break
    parts = [part for part in name.split("_") if part and part not in _MARKERS]
    if parts:
        parts[-1] = re.sub(r"\d+$", "", parts[-1])
    return "_".join(part for part in parts if part) or "unclassified"


def variants(path: str) -> list[str]:
    """Concepts to try, most specific first, peeling owner prefixes.

    ``wheatley_sapper_hacked01`` -> ``['wheatley_sapper_hacked',
    'sapper_hacked', 'hacked']``
    """
    tok = concept(path)
    out = [tok]
    while True:
        parts = tok.split("_")
        if len(parts) > 1 and parts[0] in _OWNER_WORDS:
            tok = "_".join(parts[1:])
            out.append(tok)
        else:
            break
    return out


# ---------------------------------------------------------------------------
# Family resolvers
# ---------------------------------------------------------------------------

_TAUNT_DELIVERY = "taunt: perform it, do not just say it"


def _taunt(tok: str) -> tuple[str, str] | None:
    if tok in ("taunt", "taunts", "misc_taunt", "misc_taunts"):
        return "performing a taunt", _TAUNT_DELIVERY
    parts: list[str] = []
    for part in (p for p in tok.split("_") if p):
        if part.endswith("taunt") and len(part) > len("taunt") + 1:
            parts.append(part[: -len("taunt")])
            parts.append("taunt")
        else:
            parts.append(part)
    marker = any(p in ("taunt", "taunts") for p in parts)
    family = None
    for part in parts:
        if part in ("taunt", "taunts") or part in _PHASE:
            continue
        if part in _CLASS_ALIASES or part in _CLASS_WORDS:
            continue
        if part in _TAUNT_FAMILY:
            family = _TAUNT_FAMILY[part]
            break
    if not marker and family is None:
        return None
    phase = next((_PHASE[p] for p in reversed(parts) if p in _PHASE), None)
    if family and phase:
        return f"during the {family}, {phase}", _TAUNT_DELIVERY
    if family:
        return f"during the {family}", _TAUNT_DELIVERY
    if phase:
        return f"performing a taunt, {phase}", _TAUNT_DELIVERY
    return "performing a taunt", _TAUNT_DELIVERY


_CART_DIRECTION = {
    "movingforward": ("the cart is moving forward", "urgent, driving"),
    "goingforward": ("the cart is rolling forward", "urgent, driving"),
    "goingback": ("the cart is rolling back", "urgent, alarmed"),
    "stopped": ("the cart has stopped", "urgent"),
    "stopit": ("the team has to stop the cart", "desperate"),
    "stayclose": ("telling the team to stay near the cart", "urgent"),
}


def _cart(tok: str) -> tuple[str, str] | None:
    quiet = tok.endswith("soft")
    base = tok[:-4] if quiet else tok
    if not base.startswith("cart"):
        return None
    rest = base[len("cart"):]
    side = ""
    for team, label in (("offense", "on offence"), ("defense", "on defence")):
        if rest.endswith(team):
            rest = rest[: -len(team)]
            side = label
            break
    if rest not in _CART_DIRECTION or not side:
        return None
    phrase, delivery = _CART_DIRECTION[rest]
    situation = f"{phrase} {side}"
    if quiet:
        situation += ", quiet variant"
    return situation, delivery


def _contract(tok: str) -> tuple[str, str] | None:
    if tok.startswith("contract_complete") or tok.startswith("contractwin"):
        return "a contract objective was just completed", "pleased"
    if tok.startswith("contract_fail"):
        return "a contract objective was failed", "flat, disappointed"
    if tok.startswith("give_") and "contract" in tok:
        return "offering a contract", "businesslike"
    if tok.startswith("getcontract"):
        return "a contract is being offered", "intrigued"
    return None


def _spell(tok: str) -> tuple[str, str] | None:
    if not (tok.startswith("spell_") or tok.startswith("magic_")
            or tok.startswith("influx_")):
        return None
    rest = re.sub(r"^(spell|magic|influx)_", "", tok)
    if rest.startswith("spell_") or rest.startswith("magic_"):
        rest = re.sub(r"^(spell|magic)_", "", rest)
    detail = _humanise(rest)
    if detail:
        return f"casting a Halloween spell ({detail})", "theatrical, urgent"
    return "casting a Halloween spell", "theatrical, urgent"


def _cosmetic(tok: str) -> tuple[str, str] | None:
    if not tok.startswith("item_"):
        return None
    rest = [part for part in tok[len("item_"):].split("_") if part]
    if not rest:
        return None
    cosmetic = rest[0]
    trigger = _humanise("_".join(rest[1:]))
    if trigger:
        return (f"line triggered by the {cosmetic} cosmetic ({trigger})",
                "in character")
    return (f"line triggered by the {cosmetic} cosmetic", "in character")


_RPS = {
    "countgo": ("calling go in rock-paper-scissors", "playful, competitive"),
    "countone": ("counting to one before rock-paper-scissors",
                 "playful, competitive"),
    "counttwo": ("counting to two before rock-paper-scissors",
                 "playful, competitive"),
    "countthree": ("counting to three before rock-paper-scissors",
                   "playful, competitive"),
    "countpaper": ("throwing paper in rock-paper-scissors",
                   "playful, competitive"),
    "countrock": ("throwing rock in rock-paper-scissors",
                  "playful, competitive"),
    "countscissor": ("throwing scissors in rock-paper-scissors",
                     "playful, competitive"),
    "paperwin": ("winning rock-paper-scissors with paper over rock",
                 "playful, competitive"),
    "rockwin": ("winning rock-paper-scissors with rock over scissors",
                "playful, competitive"),
    "scissorwin": ("winning rock-paper-scissors with scissors over paper",
                   "playful, competitive"),
    "regretpaper": ("regretting the choice after losing rock-paper-scissors",
                    "playful, competitive"),
    "regretrock": ("regretting the choice after losing rock-paper-scissors",
                   "playful, competitive"),
    "regretscissor": ("regretting the choice after losing rock-paper-scissors",
                      "playful, competitive"),
    "hold": ("waiting for someone to join rock-paper-scissors",
             "inviting, impatient"),
    "start": ("inviting someone to play rock-paper-scissors", "inviting"),
    "win": ("winning rock-paper-scissors", "satisfied"),
    "lose": ("losing rock-paper-scissors", "disappointed"),
    "tie": ("tying at rock-paper-scissors", "frustrated"),
}


def _rps(tok: str) -> tuple[str, str] | None:
    if not tok.startswith("rps"):
        return None
    rest = re.sub(r"^rps_?", "", tok)
    return _RPS.get(rest)


def _class_callout(tok: str, rel: str) -> tuple[str, str] | None:
    """MvM callout that names an enemy class and nothing else."""
    if tok not in _CLASS_ALIASES or "_mvm_" not in rel:
        return None
    return (f"spotting an enemy {_CLASS_ALIASES[tok]} in MvM",
            "urgent, warning the team")


def _tableflip(tok: str) -> tuple[str, str] | None:
    if not tok.startswith("tableflip"):
        return None
    rest = tok[len("tableflip"):]
    if "laugh" in rest:
        return ("laughing during the table-flip taunt", "gleeful, brief")
    if "eat" in rest or "sandvich" in rest:
        return ("eating a Sandvich during the table-flip taunt",
                "satisfied, eating")
    return ("straining to flip the table during the table-flip taunt",
            "forceful, exerting")


def _guzzle(tok: str) -> tuple[str, str] | None:
    if not tok.startswith("guzzle"):
        return None
    if "burp" in tok:
        return ("burping while drinking during the Engineer taunt",
                "sated, tipsy")
    return ("drinking during the Engineer taunt", "tipsy")


def _dosido(tok: str) -> tuple[str, str] | None:
    if "dosido" not in tok:
        return None
    return ("inviting opponents to dance during a Spy taunt",
            "taunting, inviting")


# ---------------------------------------------------------------------------
# The lexicon
# ---------------------------------------------------------------------------
# concept -> (situation, delivery)
# Delivery is only given where the concept itself implies a performance the
# translator must encode; otherwise the speaker brief governs.

LEXICON: dict[str, tuple[str, str]] = {
    # --- combat responses -------------------------------------------------
    "battlecry": ("charging into battle", "shouted, full voice"),
    "cheers": ("celebrating a team success", "elated, projected"),
    "jeers": ("mocking the enemy team", "mocking, superior"),
    "positivevocalization": ("agreeing or acknowledging an order", "short, bright"),
    "negativevocalization": ("refusing or denying", "flat, dismissive"),
    "yes": ("agreeing to an order", "short, bright"),
    "no": ("refusing an order", "flat, dismissive"),
    "thanks": ("thanking a teammate", "warm, offhand"),
    "thanksfortheheal": ("thanking a Medic for healing", "warm, offhand"),
    "thanksfortheteleporter": ("thanking an Engineer for a Teleporter",
                               "warm, impressed"),
    "goodjob": ("praising a teammate after a kill", "warm, impressed"),
    "niceshot": ("complimenting a teammate's shot", "impressed, casual"),
    "incoming": ("warning that enemies are approaching", "urgent, not shouted"),
    "moveup": ("asking the team to advance", "urgent, commanding"),
    "go": ("ordering the team to move out", "commanding"),
    "helpme": ("asking for help", "strained, urgent"),
    "helpmedefend": ("asking for help defending a point", "urgent"),
    "helpmecap": ("asking for help capturing a point", "urgent"),
    "helpmecapture": ("asking for help capturing a point", "urgent"),
    "headleft": ("calling a direction, left", "clipped, urgent"),
    "headright": ("calling a direction, right", "clipped, urgent"),
    "standonthepoint": ("telling a teammate to stand on the control point",
                        "impatient"),
    "fightoncap": ("ordering the team to fight on the capture point", "commanding"),
    "sentryahead": ("warning about an enemy Sentry", "urgent"),
    "needsentry": ("asking the Engineer for a Sentry", "impatient"),
    "needdispenser": ("asking the Engineer for a Dispenser", "impatient"),
    "needteleporter": ("asking the Engineer for a Teleporter", "impatient"),
    "medic": ("calling for a Medic", "strained, loud"),
    "medicfollow": ("asking a Medic to follow", "direct"),
    "activatecharge": ("telling the Medic to deploy the ÜberCharge",
                       "urgent, excited"),
    "invinciblenotready": ("ÜberCharge is not ready yet", "flat, apologetic"),
    "invincible": ("fighting while ÜberCharged", "contemptuous, unhurried"),
    "invinciblechgunderfire": ("ÜberCharge is being built under fire",
                               "strained, determined"),
    "beingshotinvincible": ("being shot while ÜberCharged",
                            "contemptuous, unhurried"),
    "cloakedspy": ("spotting a cloaked enemy Spy", "sharp, alert"),
    "cloakedspyidentify": ("identifying the class of a cloaked Spy",
                           "sharp, reporting"),
    "spybta": ("a Spy has been detected", "sharp, alert"),
    "stunballhit": ("hit by a Sandman ball and stunned", "dazed, angry"),
    "stunballhittingit": ("the ball connects and stuns", "short, satisfied"),
    "stunballpickup": ("picking the ball back up", "short, focused"),
    "jaratehit": ("an enemy is covered in Jarate", "gleeful"),
    "autoonfire": ("catching fire", "panicked"),
    "autodejectedtie": ("the round ended in a tie and it went badly",
                        "flat, disappointed"),
    "autocappedcontrolpoint": ("captured a control point alone", "satisfied"),
    "autocappedintelligence": ("captured the intelligence alone", "satisfied"),
    "cartmovingforwardoffense": ("the cart is moving forward on offence",
                                 "urgent, driving"),
    "cartmovingforwarddefense": ("the cart is advancing on defence",
                                 "urgent, alarmed"),
    "cartgoingbackoffense": ("the cart is rolling back on offence", "alarmed"),
    "cartgoingbackdefense": ("the cart is rolling back on defence",
                             "relieved, urging"),
    "cartstoppedoffense": ("the cart has stopped on offence", "urgent"),
    "cartstopitdefense": ("urging the team to stop the cart", "desperate"),
    "cartstaycloseoffense": ("telling the team to stay near the cart", "urgent"),
    "captureflag_miscspace": ("capturing the intelligence", "urgent"),
    "pregamefirst": ("first round start", "confident"),
    "pregamefirst_comp": ("first round start, competitive match",
                          "clipped, focused"),
    "pregamefirst_6s": ("first round start, sixes match", "clipped, focused"),
    "pregamefirst_rare": ("first round start, rare line", "confident"),
    "pregamelostlast": ("start of a round after losing the last one",
                        "urgent, regrouping"),
    "pregamelostlast_rare": ("start of a round after losing the last one",
                             "urgent, regrouping"),
    "pregamewonlast": ("start of a round after winning the last one", "confident"),
    "pregamewonlast_rare": ("start of a round after winning the last one",
                            "confident"),
    "pregametie": ("start of a round after a tie", "neutral, focused"),
    "ie_pregamefirst": ("first round start, competitive", "clipped"),
    "matchwon": ("competitive match won", "triumphant"),
    "gamewon": ("match won", "triumphant"),
    "gamewon_rare": ("match won, rare line", "triumphant"),
    "gamewon_comp": ("competitive match won", "triumphant"),
    "summary_callout": ("post-match summary callout", "reporting, satisfied"),
    "rankup": ("competitive rank increased", "pleased"),
    "award": ("receiving an award", "pleased, understated"),
    "class_is_dead": ("a teammate of that class has died", "flat, grim"),
    "player_death": ("a player has died", "flat"),
    "dec_kill": ("kill", "clipped"),
    "killstreak": ("killstreak announcement", "urgent, escalating"),
    "ks": ("killstreak announcement", "urgent, escalating"),
    "teamwipe": ("the whole enemy team was wiped out", "gleeful, triumphant"),
    "domination": ("just started dominating an enemy", "mocking, superior"),
    "revenge": ("killed the player who last killed you", "satisfied, vindictive"),
    "meleedare": ("taunting enemies into a melee fight", "mocking, goading"),
    "meleeing": ("melee combat", "grunting, effortful"),
    "specialcompleted": ("landed a notable kill or assist", "satisfied"),
    "specialcompleted-assistedkill": ("assisted a teammate's kill", "satisfied"),
    "specials": ("landed a notable kill", "satisfied"),
    "specialweapon": ("notable weapon kill", "satisfied"),
    "trade": ("offering a weapon trade, as the Spy", "smooth, superior"),
    "resurrect": ("reviving a fallen teammate", "triumphant, urgent"),
    "apexofjump": ("at the apex of a jump", "clipped, focused"),
    "triplejump": ("performing a triple jump", "excited, breathless"),
    "say_ready": ("declaring readiness before the round", "dry, clipped"),
    "ask_ready": ("asking whether the team is ready", "dry, clipped"),
    "overtime": ("overtime has just begun", "urgent, clipped"),
    # --- Engineer buildings and weapons ------------------------------------
    "sentrypacking": ("picking up the Sentry", "clipped, matter-of-fact"),
    "sentryplanting": ("placing the Sentry", "clipped, matter-of-fact"),
    "sentrymoving": ("moving the Sentry", "clipped, matter-of-fact"),
    "littlesentry": ("placing a mini-Sentry", "clipped, matter-of-fact"),
    "sentry_buster": ("a Sentry Buster is charging the Sentry",
                      "urgent, alarmed"),
    "robotsapped": ("a robot has sapped a building", "alarmed, angry"),
    "robot_sapped": ("a robot has sapped a building", "alarmed, angry"),
    "jaratetoss": ("throwing a jar of Jarate", "clipped, gleeful"),
    "autobuildingsentry": ("the Sentry is building itself", "clipped"),
    "autobuildingdispenser": ("the Dispenser is building itself", "clipped"),
    "autobuildingteleporter": ("the Teleporter is building itself", "clipped"),
    "laugherbigsnort": ("laughing hard", "laughing"),
    "laugh_addl": ("additional laugh", "laughing"),
    "tableflip_biglaugh": ("flipping the table and laughing", "laughing"),
    "rankup_rare": ("competitive rank increased, rare line", "pleased"),
    "pregamefirst_6s_rare": ("first round start, sixes match, rare line",
                             "clipped, focused"),
    "pregamewonlast_6s": ("start of a sixes round after winning the last one",
                          "confident"),
    "pregametie_rare": ("start of a round after a tie, rare line",
                        "neutral, focused"),
    "summary_callout_rare": ("post-match summary callout, rare line",
                             "reporting, satisfied"),
    "bomb_destroyed": ("the bomb carrier has been destroyed",
                       "satisfied, urgent"),
    "tank_alert": ("a tank has appeared", "urgent, alarmed"),
    "tank_shooting": ("the tank is firing", "urgent, alarmed"),
    "tank_dead": ("the tank has been destroyed", "triumphant"),
    "tank_deploy": ("the tank is deploying", "urgent, alarmed"),
    "heal_shield": ("projecting the healing shield", "focused"),
    "rage": ("activating the rage ability", "shouted, furious"),
    "encourage_upgrade": ("telling the team to spend their credits on upgrades",
                          "clipped, encouraging"),
    "stand_alone": ("holding a position alone", "dry, determined"),
    "close_call": ("a narrow escape", "breathless, relieved"),
    "autochargeready": ("the Medi Gun charge is ready", "clipped, bright"),
    "autoattackedbyspy": ("being attacked by a Spy", "alarmed"),
    "gunslingerpunch": ("landing a Gunslinger punch", "grunting, effortful"),
    "gunslingertriplepunchfinal": ("landing the third Gunslinger punch",
                                   "grunting, triumphant"),
    "wranglekills": ("scoring kills with the Wrangler",
                     "satisfied, matter-of-fact"),
    "goldenwrenchkill": ("landing a Golden Wrench kill", "awed, satisfied"),
    "generic": ("generic filler line used by the game", "in character"),
    "bronco": ("taunt", "playful"),
    "butt_stuff": ("taunt", "playful"),
    "badpipes": ("taunt", "playful"),
    "guzzle": ("taunt", "playful"),
    "halloween_boo": ("Halloween scare line", "theatrical, playful"),
    "rankup_highest": ("reaching the highest competitive rank",
                       "proud, understated"),
    "gamewon_6s": ("sixes match won", "triumphant"),
    "enemystolen": ("the enemy has taken the intelligence",
                    "announcement, alarmed"),
    "teamreturned": ("the team has returned the intelligence",
                     "announcement, satisfied"),
    "redmond_lose": ("Redmond is losing", "spiteful"),
    "blutarch_lose": ("Blutarch is losing", "spiteful"),
    "redmond_won": ("Redmond has won", "gloating"),
    "blutarch_won": ("Blutarch has won", "gloating"),
    "enemycaptured": ("the enemy has captured the point",
                      "announcement, alarmed"),
    "ourteamstolen": ("our team has taken the intelligence",
                      "announcement, satisfied"),
    # --- pain and death ---------------------------------------------------
    "painsharp": ("lightly hurt", "pained, short"),
    "painsevere": ("badly hurt", "pained, loud"),
    "paincrticialdeath": ("dying", "dying, pained"),
    "yell": ("shouting", "shouted"),
    "laughshort": ("short laugh", "laughing"),
    "laughlong": ("long laugh", "laughing"),
    "laughhappy": ("happy laugh", "laughing, delighted"),
    "laughevil": ("evil laugh", "laughing, gloating"),
    "gibberish": ("unintelligible muttering", "muttering"),
    # --- MvM announcements ------------------------------------------------
    "wave_start": ("a wave of robots is starting", "announcement, urgent"),
    "wave_end": ("a wave has been cleared", "announcement, satisfied"),
    "wave_lose": ("a wave has been lost", "announcement, furious"),
    "firstwave_start": ("the first wave is starting", "announcement, urgent"),
    "final_wave_start": ("the final wave is starting", "announcement, urgent"),
    "final_wave_end": ("the final wave has been won",
                       "announcement, triumphant"),
    "bomb_alerts": ("the bomb carrier is advancing", "announcement, alarmed"),
    "bomb_back": ("the bomb carrier was driven back", "announcement, pleased"),
    "bomb_reset": ("the bomb has been reset", "announcement, pleased"),
    "bomb_see": ("the bomb carrier has been spotted",
                 "announcement, alarmed"),
    "bomb_upgrade": ("the bomb carrier has upgraded",
                     "announcement, alarmed"),
    "another_bomb": ("another bomb is in play", "announcement, urgent"),
    "pumpbomb": ("the bomb is being planted", "announcement, alarmed"),
    "tank_alerts": ("a tank is approaching", "announcement, alarmed"),
    "tank_planted": ("the tank has deployed its bomb", "announcement, alarmed"),
    "tank_warcry": ("the tank is charging", "shouted, alarmed"),
    "tank": ("a tank is on the field", "announcement, alarmed"),
    "robots_planted": ("the robots have deployed the bomb",
                       "announcement, alarmed"),
    "spybot_death": ("a Spy-bot has been destroyed",
                     "announcement, satisfied"),
    "spy_spawn": ("Spy-bots are spawning", "announcement, alarmed"),
    "sentry_buster_alerts": ("a Sentry Buster is approaching",
                             "announcement, urgent"),
    "get_to_upgrade": ("telling the team to reach an Upgrade Station",
                       "announcement, brisk"),
    "get_upgrade": ("an upgrade was purchased", "announcement, brisk"),
    "collect_credits": ("collecting the credits dropped by robots",
                        "announcement, brisk"),
    "general_wav_start": ("counting down to the next wave",
                          "announcement, clipped"),
    "general_destruction": ("celebrating robot destruction",
                            "announcement, gleeful"),
    "game_over_loss": ("the mission has been lost", "announcement, furious"),
    "all_dead": ("the whole team has died", "announcement, exasperated"),
    "bonus": ("a bonus is being awarded", "announcement, pleased"),
    "mann_up_mode": ("Mann Up Mode is activated", "announcement, ominous"),
    "manned_up": ("the team completed Mann Up Mode", "announcement, pleased"),
    "mannup_wave_end": ("a Mann Up wave has been completed",
                        "announcement, pleased"),
    "loot_common": ("common loot awarded", "announcement, flat"),
    "loot_rare": ("rare loot awarded", "announcement, pleased"),
    "loot_godlike": ("exceptional loot awarded", "announcement, awed"),
    "robot": ("robot voice variant of a class line", "robotic, processed"),
    "robot_see_ghost": ("a robot reacts to a ghost", "robotic, alarmed"),
    "autodestroyedsentry": ("the Engineer's Sentry is destroyed",
                            "urgent, calling out a building lost"),
    "autodestroyeddispenser": ("the Engineer's Dispenser is destroyed",
                               "urgent, calling out a building lost"),
    "autodestroyedteleporter": ("the Engineer's Teleporter is destroyed",
                                "urgent, calling out a building lost"),
    "feelgood": ("finishing the Disco Fever taunt", "smug, pleased"),
    "eyeball": ("MONOCULUS roaring or laughing", "booming, gleeful"),
    "giant_robot": ("a giant robot variant of a class line",
                    "robotic, booming"),
    "mannhattan_gate_atk": ("Mannhattan gate under attack",
                            "announcement, alarmed"),
    "mannhattan_gate_take": ("Mannhattan gate has been taken",
                             "announcement, alarmed"),
    "sd_possession": ("special delivery possession event", "announcement"),
    "sd_rocket_warnings": ("a rocket is inbound in special delivery",
                           "announcement, alarmed"),
    "plr_finalstagestart": ("the final stage of the race is starting",
                            "announcement, urgent"),
    "am_killstreak": ("killstreak announcement", "announcement, escalating"),
    # --- item and contract lines ------------------------------------------
    "quest_complete_easy": ("an easy contract objective was completed",
                            "pleased"),
    "quest_complete_hard": ("a hard contract objective was completed",
                            "very pleased"),
    "contractwin": ("a contract was completed", "pleased"),
    "contract_fail_allclass": ("a contract objective failed",
                               "flat, disappointed"),
    "contract_complete_allclass": ("an all-class contract was completed",
                                   "pleased"),
    "getcontractrare": ("a rare contract was offered", "intrigued"),
    "give_contract": ("offering a contract", "businesslike"),
    "give_bigcontract_allclass": ("offering a large contract", "businesslike"),
    "sapper_hacking": ("the sapper is hacking a building", "gleeful"),
    "sapper_hacked": ("the sapper has taken over a building", "gleeful"),
    "sapper_attached": ("the sapper has been attached", "gleeful"),
    "sapper_attack": ("the sapper is attacking a building", "gleeful"),
    "sapper_pulledout": ("the sapper was removed", "flat, annoyed"),
    "sapper_putback": ("the sapper was reapplied", "gleeful"),
    "sapper_idle": ("sapper idle chatter", "gleeful"),
    "item_unicorn_round_start": ("round start with the unicorn item equipped",
                                 "playful"),
    "item_unicorn_domination": ("dominating an enemy with the unicorn item",
                                "playful"),
    "item_unicorn_uber": ("using ÜberCharge with the unicorn item equipped",
                          "playful"),
    "item_birdhead_round_start": ("round start with the bird head equipped",
                                  "playful"),
    "item_birdhead_on_fire": ("on fire with the bird head equipped", "panicked"),
    "item_birdhead_domination": ("dominating an enemy with the bird head equipped",
                                 "playful"),
    "item_haunthat_round_start": ("round start with the haunted hat equipped",
                                  "playful"),
    "item_maggot_idle": ("idle chatter with the maggot cosmetic equipped",
                         "playful"),
    "highfive": ("offering a high five", "friendly"),
    "highfive_success": ("completing a high five", "friendly, pleased"),
    "stabtaunt": ("Spy taunt kill", "smooth, lethal"),
    "motorcycle": ("taunt", "playful"),
    # --- Halloween and story ----------------------------------------------
    "sf12_appears": ("Merasmus appears", "theatrical, menacing"),
    "sf12_attacks": ("Merasmus attacks", "shouted, gleeful"),
    "sf12_magicwords": ("casting a spell", "incantation, theatrical"),
    "sf12_magic_backfire": ("a spell backfires", "frustrated"),
    "sf12_staff_magic": ("casting through the staff", "theatrical"),
    "sf12_ranged_attack": ("ranged spell attack", "shouted"),
    "sf12_grenades": ("throwing grenades", "shouted"),
    "sf12_found": ("Merasmus finds a hiding player", "gleeful"),
    "sf12_leaving": ("Merasmus leaves the map", "theatrical, gloating"),
    "sf12_defeated": ("Merasmus is defeated", "dying, spiteful"),
    "sf12_pain": ("Merasmus takes damage", "pained"),
    "sf12_combat_idle": ("Merasmus idles in combat", "laughing"),
    "sf12_bombinomicon": ("summoning the Bombinomicon",
                          "theatrical, commanding"),
    "sf12_wheel": ("spinning the Wheel of Fate", "ominous"),
    "sf12_hide": ("while hiding during the Halloween boss fight", "gloating"),
    "sf12_headbomb": ("head bomb planted", "gleeful"),
    "sf12_goodmagic": ("a good spell rolled", "delighted"),
    "sf12_badmagic": ("a bad spell rolled", "disgusted"),
    "sf12_seeking": ("searching for a hiding player", "singsong, mocking"),
    "sf12_taunts": ("taunting the players", "mocking"),
    "sf12_zombie": ("raising zombies", "theatrical, gleeful"),
    "sf13_magic_reac": ("reacting to a spell", "urgent"),
    "sf13_spell_generic": ("spell cast", "urgent"),
    "sf13_influx_big": ("a large spell effect", "urgent"),
    "sf13_influx_small": ("a small spell effect", "urgent"),
    "sf13_midnight": ("the Witching Hour", "theatrical"),
    "sf13_round_start": ("round start during Halloween", "theatrical"),
    "sf13_cart_forward": ("the cart is moving during Halloween", "urgent"),
    "sf13_spell_summon_monoculous": ("summoning MONOCULUS", "theatrical, gleeful"),
    "hall2015_fightmeras": ("fighting Merasmus", "shouted"),
    "hall2015_reward": ("awarding a reward", "pleased"),
    "hall2015_garg": ("a gargoyle event", "urgent"),
    "merasmus_warnings": ("warning the players", "theatrical, threatening"),
    "merasmus_general_purpose": (
        "Merasmus's general-purpose Halloween carnival line (the filename gives no more specific trigger)",
        "theatrical"),
    "merasmus_round_return": ("returning for another round", "theatrical"),
    "merasmus_possession": ("possessing a player", "gleeful"),
    "merasmus_minigame_all_start": ("starting a minigame", "announcing"),
    "merasmus_strongman_end": ("finishing the strongman minigame", "gloating"),
    "merasmus_eternaween": ("announcing Eternaween", "theatrical"),
    "merasmus_tickets_available": ("announcing that tickets are available",
                                   "theatrical"),
    "merasmus_necromasher": ("using the Necromasher", "theatrical, gleeful"),
    "merasmus_necromasher_miss": ("the Necromasher missed", "annoyed"),
    "merasmus_round_start_short": ("short round-start line", "theatrical"),
    "redmond_winning": ("Redmond is winning", "gloating"),
    "redmond_losing": ("Redmond is losing", "spiteful"),
    "redmond_win": ("Redmond has won", "gloating"),
    "blutarch_winning": ("Blutarch is winning", "gloating"),
    "blutarch_losing": ("Blutarch is losing", "spiteful"),
    "blutarch_win": ("Blutarch has won", "gloating"),
    "blutarch_enemies": ("Blutarch taunts the enemy team", "spiteful"),
    "blutarch_almost_won": ("Blutarch nearly won", "furious"),
    "blutarch_losing_push": ("Blutarch is losing and orders a push",
                             "desperate, commanding"),
    "blutarch_bridge": ("Blutarch on the bridge", "spiteful"),
    "blutarch_midnight_again": ("Blutarch on the stroke of midnight",
                                "spiteful"),
    "mannbros_argue": ("the brothers argue mid-battle", "bickering"),
    "bcon_intro": ("the Bombinomicon introduces itself",
                   "theatrical, menacing"),
    "bcon_end": ("the Bombinomicon's closing threat", "menacing"),
    "bcon_headbomb": ("planting a head bomb", "gleeful"),
    "bcon_held_up": ("being held up", "complaining"),
    "bcon_misc": (
        "Bombinomicon's Hell-side event chatter (the exact trigger is not established by the available soundscript references)",
        "menacing"),
    "wheel_spin": ("the Wheel of Fate spins", "ominous"),
    "hide_idles": ("idle lines while hiding", "gloating"),
    "hide_heal": ("healing while hiding", "gleeful"),
    "headbomb_hit": ("a head bomb detonated", "gleeful"),
    "reward": ("awarding a reward", "pleased"),
    "plr_racegeneral": ("plr race event", "urgent"),
    "shock": ("electric shock", "pained"),
    "space": ("space-themed event", "in character"),
    "defeated": ("an opponent has been defeated", "satisfied"),
    "leaving": ("leaving the scene", "theatrical"),
    "appears": ("appearing on the battlefield", "theatrical"),
    "attacks": ("attacking", "shouted"),
    "fightmeras": ("fighting Merasmus", "shouted"),
    "fightmeras_win": ("Merasmus has been beaten", "triumphant"),
    "sword_idle": ("idling with the sword drawn", "menacing, wordless menace"),
    "sword_hit": ("the sword connects", "grunting, effortful"),
    "kaboomalts": ("explosion reaction", "shouted"),
    "misc": ("general flavour line", "in character"),
    "taunt": ("performing a taunt", _TAUNT_DELIVERY),
}


# ---------------------------------------------------------------------------
# Categories
# ---------------------------------------------------------------------------

#: Owner implied by the directory a file lives in, used when the file name
#: carries only an event marker (``sf12_``, ``hall2015_``).
_DIR_OWNER = {
    "halloween_merasmus": "Merasmus",
    "halloween_bombinomicon": "Bombinomicon",
    "halloween_mann_brothers": "Mann brothers",
    "pauling": "Miss Pauling",
    "toughbreak": "Miss Pauling",
    "items": "Wheatley",
    "bot_worker": "robot worker",
    "killstreak": "announcer",
}

CATEGORY_LABEL = {
    "taunt": "taunt line",
    "mvm": "MvM announcement",
    "competitive": "competitive callout",
    "event": "Halloween event line",
    "story": "story line",
    "response": "in-game response",
}

CATEGORY_DEFAULT_DELIVERY = {
    "taunt": "taunt: perform it, do not just say it",
    "mvm": "announcement",
    "competitive": "competitive callout, clipped",
    "event": "event line, in character",
    "story": "story line, in character",
    "response": "in-game response, in character",
}


def category(path: str) -> str:
    top = path.split("/")[0].lower()
    if top == "taunts":
        return "taunt"
    if top == "mvm":
        return "mvm"
    if top == "compmode":
        return "competitive"
    if top in ("halloween_merasmus", "halloween_bombinomicon",
               "halloween_mann_brothers", "halloween_boss", "halloween_eyeball",
               "items", "killstreak", "bot_worker", "toughbreak"):
        if top == "toughbreak":
            return "story"
        return "event"
    if top in ("pauling",):
        return "story"
    return "response"


def _humanise(token: str) -> str:
    cleaned = re.sub(r"[^a-z0-9]+", "_", token.lower())
    return " ".join(word for word in cleaned.split("_") if word)


# ---------------------------------------------------------------------------
# Public resolution
# ---------------------------------------------------------------------------

def resolve(path: str, note: str = "") -> tuple[str, str, str]:
    """Return (situation, delivery, source) for one line.

    ``source`` is ``soundscript``, ``lexicon``, ``family``, ``taunt``,
    ``owner`` or ``fallback``
    so that QA can measure how much of the corpus is described by evidence and
    how much is still unresolved.
    """
    cat = category(path)
    candidates = variants(path)
    situation = delivery = ""
    source = "fallback"

    # These two files are individually referenced by bcon.hell_outro03/04 in
    # game_sounds_vo.txt.  The remaining bcon_misc filenames have no such
    # individually verified event mapping here.
    if path.lower() in (
            "halloween_bombinomicon/sf13_bcon_misc06.mp3",
            "halloween_bombinomicon/sf13_bcon_misc07.mp3"):
        situation = "Bombinomicon's Hell-round outro"
        delivery = "menacing"
        source = "soundscript"

    for tok in candidates:
        if situation:
            break
        hit = _taunt(tok)
        if hit:
            situation, delivery = hit
            source = "taunt"
            break
        if tok in LEXICON:
            situation, delivery = LEXICON[tok]
            source = "lexicon"
            break
        hit = _class_callout(tok, path.lower())
        if hit:
            situation, delivery = hit
            source = "family"
            break
        for family in (_cart, _contract, _spell, _cosmetic, _rps, _tableflip,
                       _guzzle, _dosido):
            hit = family(tok)
            if hit:
                situation, delivery = hit
                source = "family"
                break
        if situation:
            break
        if tok.startswith("domination"):
            victim = tok[len("domination"):]
            if victim:
                name = _CLASS_ALIASES.get(victim, _humanise(victim).capitalize())
                situation = f"after dominating the {name}"
            else:
                situation = "after dominating an enemy"
            delivery = "mocking, superior"
            source = "family"
            break
        if tok.startswith("callout_"):
            situation = f"fixed callout: {_humanise(tok[len('callout_'):])}"
            delivery = "clipped, urgent"
            source = "family"
            break
        if tok.startswith("minigame_"):
            situation = f"during a minigame ({_humanise(tok[len('minigame_'):])})"
            delivery = "theatrical, playful"
            source = "family"
            break

    if not situation:
        base = candidates[0]
        if len(candidates) > 1:
            # An owner prefix was peeled off: name the owner so the translator
            # knows whose voice this is, then the topic.  Several markers can be
            # stacked (``plng_toughbreak_...``), so the last word that actually
            # names an owner wins.
            peeled = base[: len(base) - len(candidates[-1])].strip("_").split("_")
            owner = next((_OWNER_LABELS[w] for w in peeled if w in _OWNER_LABELS), "")
            if not owner:
                owner = _DIR_OWNER.get(path.split("/")[0].lower(),
                                       peeled[0] if peeled else "")
            situation = f"{owner} line: {_humanise(candidates[-1])}"
            delivery = CATEGORY_DEFAULT_DELIVERY.get(cat, "in character")
            source = "owner"
        else:
            topic = _humanise(base)
            situation = f"{topic} ({CATEGORY_LABEL.get(cat, 'line')})"
            delivery = CATEGORY_DEFAULT_DELIVERY.get(cat, "in character")
            source = "fallback"

    if not delivery:
        delivery = CATEGORY_DEFAULT_DELIVERY.get(cat, "in character")

    # MvM and competitive shift the default performance.
    if cat == "mvm" and "MvM" not in situation and "robot" not in delivery:
        situation += " (MvM)"
    if cat == "competitive" and "competitive" not in situation:
        situation += " (competitive match)"

    # The transcript's own annotation is the strongest delivery evidence there
    # is: it was written by someone who heard the line.
    if note:
        delivery = f"{note}; {delivery}" if delivery else note
    return situation, delivery, source


def describe(path: str, spoken: str = "", note: str = "") -> tuple[str, str]:
    """Return (situation, delivery) for one line."""
    situation, delivery, _ = resolve(path, note)
    return situation, delivery
