"""Read-only, hash-bound diagnostic selection from the 2026-10-27 owner review.

This is evidence for stage isolation, not a production verdict, model sign-off or
permission to synthesize. Do not replace frozen owner flags with inferred labels.

The additive ``classification`` block records what the owner actually wrote about
each frozen take. It is authored annotation, not keyword matching and not a causal
stage diagnosis: a robot-variant identity complaint stays an identity report, and
an owner-reported source-music/foley complaint stays a claim. Every annotation
cites an exact substring of the parsed note; offsets are computed and validated.
"""

import argparse
from collections import Counter
import csv
import hashlib
import json
from pathlib import Path


OWNER_REVIEW = Path(__file__).with_name("owner_feedback_2026-10-27.tsv")
OWNER_REVIEW_SHA256 = "ddd62d3c24b9a02b220abbd0420793f7b1861df01f912ac3ce88bc3afe726fbb"
REVIEWED_PAGE_SHA256 = "330f1e5fec1fe13c08e58c6c5517740d5669dabec45883b7a86af3222a9a19e5"
EXPECTED_COLUMNS = (
    "id", "speaker", "kind", "verdict", "preference", "note",
    "model_sha256", "audio_sha256", "english_audio_sha256", "page_sha256",
)
# The owner did not export these two cards. Never manufacture their verdicts or hashes.
UNJUDGED = ("medic:MEDIC-0110", "pyro:PYRO-0251")
CONFLICTS = {"spy:SPY-0571": "verdict bad contradicts note 'perfect'; owner clarification needed"}

# Deliberately bounded stage-isolation set. Labels describe the question to test,
# not an inferred cause or a new owner judgment. One positive control for each
# of Administrator and masked Pyro is retained alongside their rejected variants.
STAGE_ANCHORS = (
    ("administrator:ADMIN-0357", "base identity / pronunciation control"),
    ("administrator:ADMIN-0201", "MvM routing / identity"),
    ("pyro:PYRO-0157", "mask positive control"),
    ("pyro:PYRO-0096", "robot negative contrast"),
    ("blutarch:BLUTA-0104", "echo / unwanted sound / level"),
    ("scout:SCOUT-1721", "English output / target reference overlap"),
    ("engineer:ENGIN-0217", "English output / artifact routing"),
    ("bombinomicon:BOMBI-0012", "Hungarian vowel and repeated words"),
    ("mann_brothers:MB-0007", "multi-speaker turn identity"),
    ("wheatley:WHEAT-0127", "source music contamination"),
    ("wheatley:WHEAT-0128", "source foley contamination"),
    ("scout:SCOUT-1539", "breath / performance"),
)

# ---------------------------------------------------------------------------
# Authored diagnostic classification (T6.53, 2026-10-28)
#
# The taxonomy is closed and observational. A code names what the owner reports
# hearing, never why it happened or which pipeline stage produced it.
# ---------------------------------------------------------------------------
CLASSIFICATION_VERSION = "tf2hu-diagnostic-defects-v1"

DEFECT_TAXONOMY = {
    "audibility": "The line is reported as not audible/unaudible.",
    "identity": "The voice does not match the expected speaker identity; the note may call the match weak or partial.",
    "intelligibility": "The owner reports the words/voice are not clear or not crystal clear.",
    "echo": "The owner hears echoing, beaming or reverb alongside the voice.",
    "tone": "Sentence intonation/type does not match the expected exclamation, question or statement delivery.",
    "emotion_energy": "Emotion, energy or shouting intensity is missing or insufficient.",
    "pace_pause": "Tempo, pauses or breaths differ from the original delivery.",
    "pronunciation": "A word or sound is heard differently from the expected Hungarian form.",
    "text_mismatch": "The spoken words differ from the expected line/content.",
    "translation_quality": "The owner proposes a better Hungarian translation/wording.",
    "wrong_language": "The owner explicitly reports English audio instead of the Hungarian line.",
    "loudness": "The output is reported as too loud or not loud enough.",
    "duration_budget": "The line exceeds the stated 0:05 time budget.",
    "pitch_register": "The voice is reported as too deep compared with the original.",
    "speaker_separation": "Multiple speakers in one line cannot be distinguished.",
    "source_contamination": "Owner reports source music/foley in the output; this is a claim, not an established cause.",
    "duplicate_line": "The same voice line is heard twice in the output.",
    "silence_gap": "A long non-speaking gap is reported inside the line.",
}
DEFECT_STATUSES = ("reported", "ambiguous", "unspecified")
POSITIVE_ASPECTS = ("overall", "identity", "tone", "emotion", "clarity")


def _defect(code, quote, status="reported", occurrence=None, detail=""):
    """One authored defect report bound to an exact note substring."""
    return {"code": code, "quote": quote, "status": status,
            "occurrence": occurrence, "detail": detail}


def _positive(aspect, quote, occurrence=None):
    """One authored explicit positive remark bound to an exact note substring."""
    return {"aspect": aspect, "quote": quote, "occurrence": occurrence}


# Per-record annotations, in frozen TSV order. Order is validated at load time.
# ``code=None`` is allowed only for ambiguous/unspecified reports, where the note
# does not name an observable class and we refuse to invent one.
ANNOTATIONS = {
    "administrator:ADMIN-0357": {
        "defects": [_defect(
            "pronunciation",
            '"A" (the) sounds like "E" (its like pronouncing it in english, instead of hungarian)',
            detail="owner hears the Hungarian article with an English-style vowel")],
        "positives": [_positive("overall", "sounds good"),
                      _positive("identity", "voice identity is perfect")],
    },
    "administrator:ADMIN-0554": {
        "defects": [_defect(
            "translation_quality",
            'could be better to use "Szép játék!" instead of "Jó játék!"',
            detail="owner proposes alternate wording")],
        "positives": [],
    },
    "administrator:ADMIN-0201": {
        "defects": [_defect("identity", "voice identity mismatch")],
        "positives": [],
    },
    "administrator:ADMIN-0250": {
        "defects": [_defect("pronunciation", '"Siker" is spelled "Sziker!"')],
        "positives": [
            _positive("identity", "the voice identity is good", occurrence=0),
            _positive("identity", "the voice identity is good", occurrence=1),
        ],
    },
    "administrator:ADMIN-0407": {
        "defects": [_defect("echo", "uneccessary echoing")],
        "positives": [_positive("identity", "the voice identy is good")],
    },
    "administrator:ADMIN-0207": {
        "defects": [_defect("identity", "voice identity mismatch")],
        "positives": [],
    },
    "administrator:ADMIN-0286": {
        "defects": [
            _defect("intelligibility", "not clear enough"),
            _defect("pronunciation",
                    '"Ámeriká ádtá á májmot" is heard, instead of "Amerika adta a majmot"'),
        ],
        "positives": [_positive("identity", "the voice identity is there")],
    },
    "administrator:ADMIN-0394": {
        "defects": [
            _defect("intelligibility", "not crystal clear"),
            _defect("echo", "its like echoing and beaming heard along the voice"),
        ],
        "positives": [_positive("identity", "the voice identity is there")],
    },
    "administrator:ADMIN-0206": {
        "defects": [_defect("identity", "voice identity mismatch")],
        "positives": [],
    },
    "administrator:ADMIN-0345": {
        "defects": [_defect(
            "pronunciation", '"futár" heard instead of "futárt" with the \'t\' at the end')],
        "positives": [],
    },
    "blutarch:BLUTA-0127": {
        "defects": [],
        "positives": [_positive("overall", "perfect")],
    },
    "blutarch:BLUTA-0101": {
        "defects": [
            _defect("intelligibility", "it makes it not clear"),
            _defect("echo", "I hear this echoing along the voice"),
        ],
        "positives": [_positive("identity", "the voice identity is perfect"),
                      _positive("tone", "the tone is perfect")],
    },
    "blutarch:BLUTA-0045": {
        "defects": [
            _defect("duplicate_line", "contains the same voiceline 2 times"),
            _defect("intelligibility", "it makes it not clear"),
            _defect("echo", "I hear this echoing along the voice"),
        ],
        "positives": [_positive("identity", "the voice identity is perfect"),
                      _positive("tone", "the tone is perfect")],
    },
    "blutarch:BLUTA-0126": {
        "defects": [],
        "positives": [_positive("overall", "perfect")],
    },
    "blutarch:BLUTA-0104": {
        "defects": [
            _defect("echo", "I hear this echoing along the voice"),
            _defect("intelligibility", "it makes it not clear"),
            _defect("silence_gap", "big empty no speaking part in this"),
            _defect("loudness", "the voiceline is way too loud"),
        ],
        "positives": [_positive("identity", "the voice identity is perfect"),
                      _positive("tone", "the tone is perfect")],
    },
    "blutarch:BLUTA-0102": {
        "defects": [
            _defect("echo", "has the echoing problem"),
            _defect("emotion_energy", "lacks energy and emotion"),
            _defect("tone", "lacks energy and emotion and tone as the original."),
        ],
        "positives": [],
    },
    "blutarch:BLUTA-0086": {
        "defects": [
            _defect("pronunciation", '"Éjdzsél van, igen!" heard instead of "Éjfél van, igen!"'),
            _defect("echo", "plus echoing"),
        ],
        "positives": [],
    },
    "blutarch:BLUTA-0007": {
        "defects": [
            _defect("tone", "it doesn't sound like a question"),
            _defect("echo", "the echoing problem is present"),
            _defect("intelligibility", "not crystal clear"),
        ],
        "positives": [_positive("identity", "the voice identity is perfect")],
    },
    "blutarch:BLUTA-0044": {
        "defects": [
            _defect("echo", "this echoing beaming noise along with it"),
            _defect("emotion_energy", "the emotions could be tuned for this one"),
        ],
        "positives": [_positive("identity", "the voice identity is perfect")],
    },
    "blutarch:BLUTA-0053": {
        "defects": [_defect("echo", "this echoing beaming noise along with it")],
        "positives": [_positive("identity", "the voice identity is perfect")],
    },
    "bombinomicon:BOMBI-0018": {
        "defects": [
            _defect("pronunciation", '"nocak" or "nosszak" heard instead of "nocsak"'),
            _defect("echo", "echoing beaming noise along with it"),
        ],
        "positives": [_positive("identity", "the voice identity is perfect")],
    },
    "bombinomicon:BOMBI-0025": {
        "defects": [
            _defect("tone", "the tone doesn't sound like a question"),
            _defect("echo", "it has the echoing problems like the others"),
        ],
        "positives": [_positive("identity", "perfect identity")],
    },
    "bombinomicon:BOMBI-0062": {
        "defects": [
            _defect("intelligibility", "not crystal clear"),
            _defect("echo", "has the echoing problem as well"),
        ],
        "positives": [_positive("identity", "perfect identity"),
                      _positive("emotion", "emotions and tone sounds good"),
                      _positive("tone", "tone sounds good")],
    },
    "bombinomicon:BOMBI-0002": {
        "defects": [
            _defect("intelligibility", "not crystal clear"),
            _defect("echo", "has the echoing problem as well"),
        ],
        "positives": [_positive("identity", "perfect identity"),
                      _positive("emotion", "emotions and tone sounds good"),
                      _positive("tone", "tone sounds good")],
    },
    "bombinomicon:BOMBI-0056": {
        "defects": [
            _defect("intelligibility", "not crystal clear"),
            _defect("echo", "has the echoing problem as well"),
        ],
        "positives": [_positive("identity", "perfect identity"),
                      _positive("emotion", "emotions and tone sounds good"),
                      _positive("tone", "tone sounds good")],
    },
    "bombinomicon:BOMBI-0012": {
        "defects": [
            _defect(
                "pronunciation",
                '"orem orem orem" is heard instead of "urak, urak, urak!"',
                detail="the repeated 'urak' is the expected line, not a duplication complaint"),
            _defect("intelligibility", "not crystal clear"),
            _defect("echo", "has the echoing problem as well"),
        ],
        "positives": [_positive("identity", "perfect identity"),
                      _positive("emotion", "emotions and tone sounds good"),
                      _positive("tone", "tone sounds good")],
    },
    "bombinomicon:BOMBI-0003": {
        "defects": [
            _defect("intelligibility", "not crystal clear"),
            _defect("echo", "has the echoing problem as well"),
        ],
        "positives": [_positive("identity", "perfect identity"),
                      _positive("emotion", "emotions and tone sounds good"),
                      _positive("tone", "tone sounds good")],
    },
    "bombinomicon:BOMBI-0007": {
        "defects": [
            _defect("intelligibility", "not crystal clear"),
            _defect("echo", "has the echoing problem as well"),
        ],
        "positives": [_positive("identity", "perfect identity"),
                      _positive("emotion", "emotions and tone sounds good"),
                      _positive("tone", "tone sounds good")],
    },
    "bombinomicon:BOMBI-0019": {
        "defects": [
            _defect("intelligibility", "not crystal clear"),
            _defect("echo", "has the echoing problem as well"),
        ],
        "positives": [_positive("identity", "perfect identity"),
                      _positive("emotion", "emotions and tone sounds good"),
                      _positive("tone", "tone sounds good")],
    },
    "bombinomicon:BOMBI-0033": {
        "defects": [
            _defect("intelligibility", "not crystal clear"),
            _defect("echo", "has the echoing problem as well"),
        ],
        "positives": [_positive("identity", "perfect identity"),
                      _positive("emotion", "emotions and tone sounds good"),
                      _positive("tone", "tone sounds good")],
    },
    "bot_worker:BW-0008": {
        "defects": [_defect("identity", "totally not the same voice identity")],
        "positives": [],
    },
    "bot_worker:BW-0004": {
        "defects": [_defect("identity", "totally not the same voice identity")],
        "positives": [],
    },
    "bot_worker:BW-0001": {
        "defects": [_defect("identity", "totally not the same voice identity")],
        "positives": [],
    },
    "bot_worker:BW-0007": {
        "defects": [_defect("identity", "totally not the same voice identity")],
        "positives": [],
    },
    "bot_worker:BW-0003": {
        "defects": [_defect("identity", "totally not the same voice identity")],
        "positives": [],
    },
    "bot_worker:BW-0002": {
        "defects": [_defect("identity", "totally not the same voice identity")],
        "positives": [],
    },
    "bot_worker:BW-0006": {
        "defects": [_defect("identity", "totally not the same voice identity")],
        "positives": [],
    },
    "bot_worker:BW-0005": {
        "defects": [_defect("identity", "totally not the same voice identity")],
        "positives": [],
    },
    "demoman:DEMOM-0850": {
        "defects": [_defect("tone", 'not soundling like a "!" sentence, instead of a "." sentence')],
        "positives": [_positive("identity", "matches voice identity")],
    },
    "demoman:DEMOM-0006": {
        "defects": [
            _defect("pronunciation", '"kesz, vége" heard instead of "kész, vége!"'),
            _defect("tone", 'not "!" tone'),
        ],
        "positives": [],
    },
    "demoman:DEMOM-0596": {
        "defects": [_defect("identity", "totally not the same voice identity")],
        "positives": [],
    },
    "demoman:DEMOM-0495": {
        "defects": [_defect("identity", "totally not the same voice identity")],
        "positives": [],
    },
    "demoman:DEMOM-0136": {
        "defects": [],
        "positives": [_positive("overall", "perfect")],
    },
    "demoman:DEMOM-0025": {
        "defects": [
            _defect("pronunciation", '"verszeny" heard instead of "verseny'),
            _defect("tone", 'not "!" tone'),
            _defect("emotion_energy", "needs more energy into the sentence"),
        ],
        "positives": [_positive("identity", "voice identity is good")],
    },
    "demoman:DEMOM-0650": {
        "defects": [_defect("identity", "totally not the same voice identity")],
        "positives": [],
    },
    "demoman:DEMOM-0468": {
        "defects": [_defect("identity", "totally not the same voice identity")],
        "positives": [],
    },
    "demoman:DEMOM-0811": {
        "defects": [],
        "positives": [_positive("overall", "perfect")],
    },
    "demoman:DEMOM-0008": {
        "defects": [
            _defect("tone", 'first sentence heard as "." sentence not "?" sentence. '
                            'second sentence heard as "." sentence instead of "!" sentence'),
            _defect("emotion_energy", "add more energy"),
        ],
        "positives": [],
    },
    "engineer:ENGIN-0827": {
        "defects": [_defect("pronunciation", '"lábát béj" heard instead of "lábat be!"')],
        "positives": [],
    },
    "engineer:ENGIN-0108": {
        "defects": [
            _defect("intelligibility", "not clear enough"),
        ],
        "positives": [_positive("identity", "identity okayish")],
    },
    "engineer:ENGIN-0474": {
        "defects": [_defect("identity", "totally not the same voice identity")],
        "positives": [],
    },
    "engineer:ENGIN-0217": {
        "defects": [_defect(
            "wrong_language",
            "I heard english voice line instead of the hungarian voice line")],
        "positives": [],
    },
    "engineer:ENGIN-0049": {
        "defects": [
            _defect("translation_quality",
                    '"nem tudom ki hogy van vele, de én versenyképes vagyok!" volna a jobb forditás'),
            _defect("pronunciation", '"verszenyképes" heard instead of "versenyképes"'),
            _defect("tone", 'no "!" tone'),
        ],
        "positives": [],
    },
    "engineer:ENGIN-0555": {
        "defects": [_defect("identity", "totally not the same voice identity")],
        "positives": [],
    },
    "engineer:ENGIN-0743": {
        "defects": [_defect("duration_budget", "overexceeds 0:05 time budget")],
        "positives": [],
    },
    "engineer:ENGIN-0057": {
        "defects": [_defect(
            "tone",
            'first sentence: not heard as "?" tone. second sentence, not sounding like a '
            '"!" toned sentence')],
        "positives": [],
    },
    "engineer:ENGIN-0525": {
        "defects": [_defect("identity", "totally not the same voice identity")],
        "positives": [],
    },
    "engineer:ENGIN-0824": {
        "defects": [
            _defect("tone", 'not heard as "?"'),
            _defect("identity", "differs from voice identity"),
            _defect("emotion_energy", "no emotion"),
        ],
        "positives": [],
    },
    "heavy:HEAVY-0084": {
        "defects": [
            _defect("pronunciation", '"Töl be" heard instead of "Tölts fel!"'),
            _defect("translation_quality", "translation also not good enough"),
            _defect("tone", 'tone should be "!"'),
            _defect("emotion_energy", "more energy should be added"),
        ],
        "positives": [],
    },
    "heavy:HEAVY-0061": {
        "defects": [_defect("pronunciation", '"új lánd" heard instead of "új rang!"')],
        "positives": [],
    },
    "heavy:HEAVY-1059": {
        "defects": [_defect("identity", "totally not the same voice identity")],
        "positives": [],
    },
    "heavy:HEAVY-0587": {
        "defects": [_defect("identity", "totally not the same voice identity")],
        "positives": [],
    },
    "heavy:HEAVY-0511": {
        "defects": [
            _defect("pronunciation", '"őrül" heard instead of "őrült"'),
            _defect("tone", 'no "!" tone heard'),
            _defect("emotion_energy", "no scared and yelling and lacks emotion"),
        ],
        "positives": [],
    },
    "heavy:HEAVY-0011": {
        "defects": [],
        "positives": [_positive("overall", "perfect")],
    },
    "heavy:HEAVY-1177": {
        "defects": [_defect("identity", "totally not the same voice identity")],
        "positives": [],
    },
    "heavy:HEAVY-0810": {
        "defects": [_defect("identity", "totally not the same voice identity")],
        "positives": [],
    },
    "heavy:HEAVY-0495": {
        "defects": [_defect(
            "tone",
            "english one is sounding like singing for this one. hungarian one is not",
            detail="delivery-style contrast with the English reference; the note names no other class")],
        "positives": [],
    },
    "heavy:HEAVY-0073": {
        "defects": [
            _defect("pitch_register", "voice too deep compared to the original"),
            _defect("intelligibility", "not that clear as well"),
        ],
        "positives": [_positive("identity", "voice identity kinda okay")],
    },
    "mann_brothers:MB-0007": {
        "defects": [
            _defect("speaker_separation", "find a way to distinguish them"),
            _defect("echo", "contains echoes"),
            _defect("tone", "isn't toned very well"),
        ],
        "positives": [],
    },
    "mann_brothers:MB-0018": {
        "defects": [
            _defect("speaker_separation", "find a way to distinguish them"),
            _defect("echo", "contains echoes"),
            _defect("tone", "isn't toned very well"),
        ],
        "positives": [],
    },
    "mann_brothers:MB-0024": {
        "defects": [
            _defect("speaker_separation", "find a way to distinguish them"),
            _defect("echo", "contains echoes"),
            _defect("tone", "isn't toned very well"),
        ],
        "positives": [],
    },
    "mann_brothers:MB-0016": {
        "defects": [
            _defect("speaker_separation", "find a way to distinguish them"),
            _defect("echo", "contains echoes"),
            _defect("tone", "isn't toned very well"),
        ],
        "positives": [],
    },
    "mann_brothers:MB-0012": {
        "defects": [
            _defect("speaker_separation", "find a way to distinguish them"),
            _defect("echo", "contains echoes"),
            _defect("tone", "isn't toned very well"),
        ],
        "positives": [],
    },
    "mann_brothers:MB-0023": {
        "defects": [
            _defect("speaker_separation", "find a way to distinguish them"),
            _defect("echo", "contains echoes"),
            _defect("tone", "isn't toned very well"),
        ],
        "positives": [],
    },
    "mann_brothers:MB-0002": {
        "defects": [
            _defect("speaker_separation", "find a way to distinguish them"),
            _defect("echo", "contains echoes"),
            _defect("tone", "isn't toned very well"),
        ],
        "positives": [],
    },
    "mann_brothers:MB-0005": {
        "defects": [
            _defect("speaker_separation", "find a way to distinguish them"),
            _defect("echo", "contains echoes"),
            _defect("tone", "isn't toned very well"),
        ],
        "positives": [],
    },
    "mann_brothers:MB-0022": {
        "defects": [
            _defect("speaker_separation", "find a way to distinguish them"),
            _defect("echo", "contains echoes"),
            _defect("tone", "isn't toned very well"),
        ],
        "positives": [],
    },
    "mann_brothers:MB-0014": {
        "defects": [
            _defect("speaker_separation", "find a way to distinguish them"),
            _defect("echo", "contains echoes"),
            _defect("tone", "isn't toned very well"),
        ],
        "positives": [],
    },
    "medic:MEDIC-0597": {
        "defects": [
            _defect("tone", 'missing "!" tone'),
            _defect("emotion_energy", "not heard yelling like in the original"),
        ],
        "positives": [_positive("identity", "voice identity is okay")],
    },
    "medic:MEDIC-0419": {
        "defects": [_defect("identity", "totally not the same voice identity")],
        "positives": [],
    },
    "medic:MEDIC-0632": {
        "defects": [
            _defect("identity", "lacks the original's voice identity"),
            _defect("emotion_energy", "and the emotion and sentence tone is by far not the same"),
            _defect("tone", "sentence tone is by far not the same"),
        ],
        "positives": [],
    },
    "medic:MEDIC-0196": {
        "defects": [_defect(
            "text_mismatch", "totally wrong not speaking what is expected",
            detail="wrong spoken content; the note does not claim English or name a source")],
        "positives": [],
    },
    "medic:MEDIC-0114": {
        "defects": [],
        "positives": [_positive("overall", "perfect")],
    },
    "medic:MEDIC-0129": {
        "defects": [_defect("identity", "voice identity mismatch")],
        "positives": [],
    },
    "medic:MEDIC-0628": {
        "defects": [
            _defect("tone", 'missing "!" tone'),
            _defect("emotion_energy", "not heard yelling like in the original"),
        ],
        "positives": [_positive("identity", "voice identity is okay")],
    },
    "medic:MEDIC-0429": {
        "defects": [_defect("identity", "not the same voice identity")],
        "positives": [],
    },
    "medic:MEDIC-0368": {
        "defects": [_defect("identity", "not the same voice identity")],
        "positives": [],
    },
    "merasmus:MERAS-0569": {
        "defects": [
            _defect("intelligibility", "not clear"),
            _defect("echo", "echoed"),
        ],
        "positives": [_positive("overall", "good")],
    },
    "merasmus:MERAS-0102": {
        "defects": [
            _defect("echo", "echoed not clear"),
            _defect("intelligibility", "not clear"),
            _defect("tone", '(!) tones are missing where a sentence is "!"'),
        ],
        "positives": [_positive("overall", "good")],
    },
    "merasmus:MERAS-0760": {
        "defects": [
            _defect("echo", "echoed not clear"),
            _defect("intelligibility", "not clear"),
            _defect("tone", '(!) tones are missing where a sentence is "!"'),
            _defect("emotion_energy", "missing emotion and energy"),
        ],
        "positives": [_positive("overall", "good")],
    },
    "merasmus:MERAS-0120": {
        "defects": [
            _defect("pronunciation", '"nézze csak ez" heard instead of "nézze csak ezt!"'),
            _defect("tone", 'no "!" tone'),
        ],
        "positives": [],
    },
    "merasmus:MERAS-0774": {
        "defects": [
            _defect("echo", "echoed not clear"),
            _defect("intelligibility", "not clear"),
            _defect("tone", '(!) tones are missing where a sentence is "!"'),
            _defect("emotion_energy", "missing emotion and energy"),
        ],
        "positives": [_positive("overall", "good")],
    },
    "merasmus:MERAS-0116": {
        "defects": [
            _defect("tone", 'no "!" tone'),
            _defect("echo", "echoed not clear"),
            _defect("intelligibility", "not clear"),
        ],
        "positives": [_positive("overall", "good")],
    },
    "merasmus:MERAS-0634": {
        "defects": [
            _defect("echo", "echoed not clear"),
            _defect("intelligibility", "not clear"),
            _defect("tone", '(!) tones are missing where a sentence is "!"'),
            _defect("emotion_energy", "missing emotion and energy"),
        ],
        "positives": [_positive("overall", "good")],
    },
    "merasmus:MERAS-0118": {
        "defects": [_defect("echo", "almost perfect but echoed")],
        "positives": [_positive("overall", "almost perfect")],
    },
    "merasmus:MERAS-0527": {
        "defects": [
            _defect("echo", "echoed not clear"),
            _defect("intelligibility", "not clear"),
            _defect("tone", '(!) tones are missing where a sentence is "!"'),
            _defect("emotion_energy", "missing emotion and energy"),
        ],
        "positives": [_positive("overall", "good")],
    },
    "merasmus:MERAS-0714": {
        "defects": [_defect("echo", "almost perfect but echoed")],
        "positives": [_positive("overall", "almost perfect")],
    },
    "pauling:PAULI-0088": {
        "defects": [],
        "positives": [_positive("overall", "perfect")],
    },
    "pauling:PAULI-0332": {
        "defects": [],
        "positives": [_positive("overall", "perfect")],
    },
    "pauling:PAULI-0336": {
        "defects": [],
        "positives": [_positive("overall", "perfect")],
    },
    "pauling:PAULI-0042": {
        "defects": [],
        "positives": [_positive("overall", "perfect")],
    },
    "pauling:PAULI-0325": {
        "defects": [_defect("translation_quality", '"szia, pauling beszél" kellene')],
        "positives": [_positive("overall", "apart from that its perfect")],
    },
    "pauling:PAULI-0330": {
        "defects": [_defect(
            "tone", 'totally lacks "?" tones where the sentence demands "?"')],
        "positives": [_positive("identity", "voice identity is okay")],
    },
    "pauling:PAULI-0103": {
        "defects": [_defect("tone", 'lacks "!" tone')],
        "positives": [],
    },
    "pauling:PAULI-0335": {
        "defects": [_defect(
            None,
            '"hé it\'s pauling" hallatszódik "hé, itt pauling" helyett',
            status="ambiguous",
            detail="could be an English substitution or a pronunciation of 'itt'; the note does not decide")],
        "positives": [],
        "ambiguity_reason": "the heard form differs, but the note does not say whether the problem is language or pronunciation",
    },
    "pauling:PAULI-0314": {
        "defects": [],
        "positives": [_positive("overall", "perfect")],
    },
    "pauling:PAULI-0092": {
        "defects": [],
        "positives": [_positive("overall", "perfect")],
    },
    "pyro:PYRO-0096": {
        "defects": [_defect("identity", "not the same voice identity")],
        "positives": [],
    },
    "pyro:PYRO-0055": {
        "defects": [_defect("identity", "not the same voice identity")],
        "positives": [],
    },
    "pyro:PYRO-0157": {
        "defects": [],
        "positives": [_positive("overall", "perfect")],
    },
    "pyro:PYRO-0070": {
        "defects": [_defect("identity", "not the same voice identity")],
        "positives": [],
    },
    "pyro:PYRO-0009": {
        "defects": [_defect("identity", "not the same voice identity")],
        "positives": [],
    },
    "pyro:PYRO-0214": {
        "defects": [],
        "positives": [_positive("overall", "perfect")],
    },
    "pyro:PYRO-0125": {
        "defects": [_defect("identity", "not the same voice identity")],
        "positives": [],
    },
    "pyro:PYRO-0064": {
        "defects": [_defect("identity", "not the same voice identity")],
        "positives": [],
    },
    "pyro:PYRO-0112": {
        "defects": [_defect("identity", "not the same voice identity")],
        "positives": [],
    },
    "redmond:REDMO-0038": {
        "defects": [
            _defect("pronunciation", '"Nierni fognat!" is heard instead of "Nyerni fognak!"'),
            _defect("echo", "echoing heard"),
        ],
        "positives": [],
    },
    "redmond:REDMO-0111": {
        "defects": [
            _defect("pronunciation", '"Ájgen!" heard instead of "Igen!"'),
            _defect("echo", "echoing problem present"),
        ],
        "positives": [_positive("overall", "almost perfect")],
    },
    "redmond:REDMO-0019": {
        "defects": [
            _defect("echo", "echoing problem present"),
            _defect("tone", 'last sentence must be toned as "!" but currently is sound as "."'),
            _defect("pronunciation", '"popo" heard instead of "pokolba!"'),
            _defect("duplicate_line", "the same voice line duplicated in this one"),
        ],
        "positives": [_positive("overall", "almost perfect")],
    },
    "redmond:REDMO-0072": {
        "defects": [
            _defect("intelligibility", "not clear"),
            _defect("echo", "its echoing"),
            _defect("tone", 'not "?" toned enough'),
        ],
        "positives": [],
    },
    "redmond:REDMO-0053": {
        "defects": [
            _defect("intelligibility", "not clear"),
            _defect("echo", "its echoing"),
            _defect("tone", 'not "?" toned enough'),
        ],
        "positives": [],
    },
    "redmond:REDMO-0020": {
        "defects": [
            _defect("intelligibility", "not clear"),
            _defect("echo", "its echoing"),
            _defect("tone", 'not "!" toned enough at the end sentence'),
            _defect("emotion_energy", "more emotion and energy needed"),
        ],
        "positives": [],
    },
    "redmond:REDMO-0058": {
        "defects": [
            _defect("intelligibility", "not clear"),
            _defect("echo", "its echoing"),
            _defect("tone", 'not "!" toned enough'),
            _defect("emotion_energy", "more emotion and energy needed"),
        ],
        "positives": [],
    },
    "redmond:REDMO-0033": {
        "defects": [
            _defect("intelligibility", "not clear"),
            _defect("echo", "its echoing"),
        ],
        "positives": [_positive("overall", "apart from that its perfect")],
    },
    "redmond:REDMO-0017": {
        "defects": [
            _defect("intelligibility", "not clear"),
            _defect("echo", "its echoing"),
            _defect("tone", 'not "!" toned enough'),
            _defect("emotion_energy", "more emotion and energy needed"),
        ],
        "positives": [],
    },
    "redmond:REDMO-0091": {
        "defects": [
            _defect("intelligibility", "not clear"),
            _defect("echo", "its echoing"),
            _defect("tone", 'not "!" toned enough'),
            _defect("emotion_energy", "more emotion and energy needed"),
        ],
        "positives": [],
    },
    "scout:SCOUT-1644": {
        "defects": [
            _defect("text_mismatch", '"ki forno" heard instead of "ki akar egy hátast?"'),
            _defect("translation_quality", "(that would be the correct translation)"),
        ],
        "positives": [],
    },
    "scout:SCOUT-0060": {
        "defects": [
            _defect("translation_quality", '"kerülök" would be better translation'),
            _defect("loudness", "doesn't sound loud enough"),
            _defect("tone", 'not toned as "?"'),
        ],
        "positives": [],
    },
    "scout:SCOUT-0769": {
        "defects": [_defect("identity", "not the same voice identity")],
        "positives": [],
    },
    "scout:SCOUT-0396": {
        "defects": [_defect("identity", "not the same voice identity")],
        "positives": [],
    },
    "scout:SCOUT-1721": {
        "defects": [_defect("wrong_language", "the english original heard")],
        "positives": [],
    },
    "scout:SCOUT-0046": {
        "defects": [],
        "positives": [_positive("overall", "perfect")],
    },
    "scout:SCOUT-0735": {
        "defects": [_defect("identity", "not the same voice identity")],
        "positives": [],
    },
    "scout:SCOUT-0298": {
        "defects": [_defect("identity", "not the same voice identity")],
        "positives": [],
    },
    "scout:SCOUT-1539": {
        "defects": [
            _defect("pace_pause", 'needs "..." (heavy breathing)'),
            _defect("tone", 'and "!" tone'),
        ],
        "positives": [_positive("overall", "almost perfect")],
    },
    "scout:SCOUT-0051": {
        "defects": [
            _defect("pronunciation", '"hádzsá csápát" heard instead of "Hajrá csapat!"'),
            _defect("tone", '"?" tones are not heard, and "!" tones not heard too'),
            _defect("emotion_energy", "more emotion and energy required"),
        ],
        "positives": [],
    },
    "sniper:SNIPE-1088": {
        "defects": [],
        "positives": [_positive("overall", "perfect")],
    },
    "sniper:SNIPE-0076": {
        "defects": [],
        "positives": [_positive("overall", "perfect")],
    },
    "sniper:SNIPE-0356": {
        "defects": [_defect("identity", "not the same voice identity")],
        "positives": [],
    },
    "sniper:SNIPE-0863": {
        "defects": [
            _defect("emotion_energy", "not enough emotion"),
            _defect("intelligibility", "not enough emotion and clearness"),
            _defect("tone", 'last sentence not heard as "?" toned'),
        ],
        "positives": [],
    },
    "sniper:SNIPE-0037": {
        "defects": [
            _defect("pronunciation", '"szemmi gond" heard instead of "Semmi gond!"'),
            _defect("emotion_energy", "not enough energy in the sentence"),
        ],
        "positives": [],
    },
    "sniper:SNIPE-0920": {
        "defects": [_defect("identity", "not the same voice identity")],
        "positives": [],
    },
    "sniper:SNIPE-0988": {
        "defects": [_defect("pace_pause", 'not having the "..." pauses as in the original')],
        "positives": [],
    },
    "sniper:SNIPE-0052": {
        "defects": [
            _defect("pronunciation", '"jo hir fiú" heard instead of "jó hir fiúk!"'),
            _defect("emotion_energy", "not enough emotion"),
        ],
        "positives": [],
    },
    "sniper:SNIPE-0470": {
        "defects": [_defect("identity", "not the same voice identity")],
        "positives": [],
    },
    "sniper:SNIPE-1200": {
        "defects": [
            _defect("pronunciation", '"dob egyet" heard instead of "dobj egyet!"'),
            _defect("tone", 'also no "!" tone'),
        ],
        "positives": [],
    },
    "soldier:SOLDI-1325": {
        "defects": [
            _defect("pronunciation", '"gyeretek ferek" heard instead of "Gyertek férgek!"'),
            _defect("tone", 'no "!" tone'),
        ],
        "positives": [],
    },
    "soldier:SOLDI-0026": {
        "defects": [
            _defect("pronunciation", '"Szorba" heard instead of "Sorba"'),
            _defect("tone", 'no "!" tone'),
        ],
        "positives": [],
    },
    "soldier:SOLDI-0523": {
        "defects": [_defect("identity", "not the same voice identity")],
        "positives": [],
    },
    "soldier:SOLDI-0238": {
        "defects": [_defect("identity", "not the same voice identity")],
        "positives": [],
    },
    "soldier:SOLDI-1077": {
        "defects": [
            _defect("pronunciation", '"esz" heard instead of "ez"'),
            _defect("pace_pause", "not the same pace"),
            _defect("tone", '"Ott vagy!" heard as "." sentence instead of "!" sentence'),
        ],
        "positives": [],
    },
    "soldier:SOLDI-0009": {
        "defects": [],
        "positives": [_positive("overall", "perfect")],
    },
    "soldier:SOLDI-0638": {
        "defects": [_defect(
            None,
            "differs very much from the original",
            status="unspecified",
            detail="owner asserts a general mismatch without naming an observable class; not classified further")],
        "positives": [],
        "ambiguity_reason": "the note gives no observable defect class, so none was invented",
    },
    "soldier:SOLDI-0353": {
        "defects": [_defect("identity", "not the same voice identity")],
        "positives": [],
    },
    "soldier:SOLDI-0901": {
        "defects": [],
        "positives": [_positive("overall", "perfect.")],
    },
    "soldier:SOLDI-0061": {
        "defects": [],
        "positives": [_positive("overall", "perfect")],
    },
    "spy:SPY-0744": {
        "defects": [_defect("audibility", "not audible")],
        "positives": [],
    },
    "spy:SPY-0023": {
        "defects": [
            _defect("intelligibility", "not heard clerly"),
            _defect("tone", "sounds (.) instead of (?)"),
        ],
        "positives": [],
    },
    "spy:SPY-0317": {
        "defects": [_defect("audibility", "unaudible")],
        "positives": [],
    },
    "spy:SPY-0571": {
        "defects": [],
        "positives": [_positive("overall", "perfect")],
    },
    "spy:SPY-0074": {
        "defects": [_defect("tone", "not the same tone. last sentence lacks (!) tone")],
        "positives": [],
    },
    "spy:SPY-0196": {
        "defects": [_defect("identity", "not the same identity")],
        "positives": [],
    },
    "spy:SPY-0501": {
        "defects": [_defect("emotion_energy", "could use more emotion and energy")],
        "positives": [_positive("overall", "perfect")],
    },
    "spy:SPY-0063": {
        "defects": [_defect(
            "tone", "not the same tone. last sentence doesn'T sound (!) it sounds (.)")],
        "positives": [],
    },
    "spy:SPY-0174": {
        "defects": [_defect("identity", "not the same identity")],
        "positives": [],
    },
    "spy:SPY-0869": {
        "defects": [_defect("tone", "not the same tone")],
        "positives": [],
    },
    "wheatley:WHEAT-0203": {
        "defects": [_defect("tone", "not the same tone")],
        "positives": [],
    },
    "wheatley:WHEAT-0128": {
        "defects": [_defect(
            "source_contamination",
            "book paper sweeping sound in the original, messes up the hungarian synthetized one",
            detail="owner-reported source foley claim; propagation/cause is not established here")],
        "positives": [],
    },
    "wheatley:WHEAT-0127": {
        "defects": [_defect(
            "source_contamination",
            "there is music in this voiceline. it messes the synthed hungarian voiceline up",
            detail="owner-reported source music claim; propagation/cause is not established here")],
        "positives": [],
    },
    "wheatley:WHEAT-0200": {
        "defects": [],
        "positives": [_positive("overall", "perfect")],
    },
    "wheatley:WHEAT-0126": {
        "defects": [],
        "positives": [],
    },
    "wheatley:WHEAT-0172": {
        "defects": [],
        "positives": [_positive("overall", "perfect")],
    },
    "wheatley:WHEAT-0125": {
        "defects": [],
        "positives": [_positive("overall", "perfect")],
    },
    "wheatley:WHEAT-0142": {
        "defects": [],
        "positives": [_positive("overall", "perfect")],
    },
    "wheatley:WHEAT-0143": {
        "defects": [],
        "positives": [_positive("overall", "perfect")],
    },
    "wheatley:WHEAT-0062": {
        "defects": [],
        "positives": [_positive("overall", "perfect")],
    },
}


def evidence_span(note, quote, occurrence=None):
    """Locate one exact, non-overlapping occurrence of ``quote`` in ``note``.

    Offsets are computed from the parsed note, never trusted from the annotation.
    A quote that occurs more than once must name its occurrence explicitly, so a
    repeated phrase can never silently resolve to the wrong place.
    """
    if not isinstance(quote, str) or not quote:
        raise ValueError("evidence quote must be a non-empty string")
    starts = []
    start = note.find(quote)
    while start != -1:
        starts.append(start)
        start = note.find(quote, start + len(quote))
    if not starts:
        raise ValueError(f"evidence quote not present in note: {quote!r}")
    if occurrence is None:
        if len(starts) != 1:
            raise ValueError(
                f"ambiguous repeated evidence quote {quote!r} occurs {len(starts)} times; "
                "specify occurrence")
        occurrence = 0
    elif (not isinstance(occurrence, int) or isinstance(occurrence, bool)
          or not 0 <= occurrence < len(starts)):
        raise ValueError(f"evidence occurrence {occurrence!r} out of range for {quote!r}")
    start = starts[occurrence]
    end = start + len(quote)
    return {"start": start, "end": end, "text": note[start:end],
            "occurrence": occurrence, "occurrences": len(starts)}


def _codes(record):
    return list(dict.fromkeys(
        defect["code"] for defect in record["defects"] if defect["code"]))


_RECORD_REQUIRED = frozenset({"defects", "positives"})
_RECORD_ALLOWED = _RECORD_REQUIRED | {"ambiguity_reason"}
_DEFECT_REQUIRED = frozenset({"code", "quote", "status", "occurrence", "detail"})
_POSITIVE_REQUIRED = frozenset({"aspect", "quote", "occurrence"})


def _require_shape(identifier, label, item, required, allowed):
    """Reject misspelled or dropped annotation keys instead of ignoring them."""
    if not isinstance(item, dict):
        raise ValueError(f"{identifier}: {label} annotation must be a mapping")
    keys = set(item)
    missing = required - keys
    unknown = keys - allowed
    if missing or unknown:
        raise ValueError(
            f"{identifier}: {label} annotation has missing={sorted(missing)} "
            f"unknown={sorted(unknown)} keys; required={sorted(required)} "
            f"allowed={sorted(allowed)}")


def classify_judgments(rows, annotations=None):
    """Build the versioned, note-bound classification for every judged row.

    Pure and deterministic: it reads only the already-parsed TSV rows and the
    authored annotation table. It never reads audio and never changes a verdict.
    """
    annotations = ANNOTATIONS if annotations is None else annotations
    identifiers = [row["id"] for row in rows]
    if list(annotations) != identifiers:
        missing = [identifier for identifier in identifiers if identifier not in annotations]
        extra = [identifier for identifier in annotations if identifier not in identifiers]
        raise ValueError(
            "annotations must cover every frozen judgment exactly once in frozen order: "
            f"missing={missing} extra={extra}")
    records = []
    for row in rows:
        identifier = row["id"]
        note = row["note"]
        spec = annotations[identifier]
        _require_shape(identifier, "record", spec, _RECORD_REQUIRED, _RECORD_ALLOWED)
        if not note.strip() and (spec["defects"] or spec["positives"]):
            raise ValueError(f"{identifier}: evidence claimed for an empty note")
        defects, positives = [], []
        for item in spec["defects"]:
            _require_shape(identifier, "defect", item, _DEFECT_REQUIRED, _DEFECT_REQUIRED)
            status = item["status"]
            if status not in DEFECT_STATUSES:
                raise ValueError(f"{identifier}: unknown defect status {status!r}")
            code = item["code"]
            if code is not None and code not in DEFECT_TAXONOMY:
                raise ValueError(f"{identifier}: defect code {code!r} outside the closed taxonomy")
            if code is None and status == "reported":
                raise ValueError(f"{identifier}: a reported defect must name a taxonomy code")
            try:
                span = evidence_span(note, item["quote"], item["occurrence"])
            except ValueError as error:
                raise ValueError(f"{identifier}: {error}") from error
            defects.append({
                "code": code,
                "status": status,
                "evidence": span,
                "detail": item["detail"],
            })
        for item in spec["positives"]:
            _require_shape(identifier, "positive", item, _POSITIVE_REQUIRED, _POSITIVE_REQUIRED)
            if item["aspect"] not in POSITIVE_ASPECTS:
                raise ValueError(f"{identifier}: positive aspect {item['aspect']!r} outside the closed set")
            try:
                span = evidence_span(note, item["quote"], item["occurrence"])
            except ValueError as error:
                raise ValueError(f"{identifier}: {error}") from error
            positives.append({
                "aspect": item["aspect"],
                "evidence": span,
            })
        statuses = {defect["status"] for defect in defects}
        if "ambiguous" in statuses:
            ambiguity_status = "ambiguous"
        elif "unspecified" in statuses:
            ambiguity_status = "unspecified"
        else:
            ambiguity_status = "clear"
        reason = spec.get("ambiguity_reason")
        if ambiguity_status == "clear" and reason:
            raise ValueError(f"{identifier}: ambiguity reason without an unresolved defect")
        if ambiguity_status != "clear" and not reason:
            raise ValueError(f"{identifier}: unresolved defect without an authored reason")
        records.append({
            "id": identifier,
            "verdict": row["verdict"],
            "note_state": ("empty" if not note.strip()
                           else "criticism_recorded" if defects else "positive_only"),
            "defects": defects,
            "positive_remarks": positives,
            "ambiguity_status": ambiguity_status,
            "ambiguity_reason": reason,
            "conflict": identifier in CONFLICTS,
        })
    by_verdict = {}
    for verdict in ("ok", "bad"):
        subset = [record for record in records if record["verdict"] == verdict]
        by_verdict[verdict] = {
            "records": len(subset),
            "records_with_defects": sum(bool(record["defects"]) for record in subset),
            "defect_mentions": sum(len(record["defects"]) for record in subset),
            "positive_mentions": sum(len(record["positive_remarks"]) for record in subset),
        }
    by_code = dict.fromkeys(DEFECT_TAXONOMY, 0)
    by_status = dict.fromkeys(DEFECT_STATUSES, 0)
    for record in records:
        for defect in record["defects"]:
            by_status[defect["status"]] += 1
            if defect["code"]:
                by_code[defect["code"]] += 1
    return {
        "version": CLASSIFICATION_VERSION,
        "taxonomy": dict(DEFECT_TAXONOMY),
        "positive_aspects": list(POSITIVE_ASPECTS),
        "records": records,
        "counts": {
            "records": len(records),
            "by_verdict": by_verdict,
            "defect_mentions": sum(len(record["defects"]) for record in records),
            "positive_mentions": sum(len(record["positive_remarks"]) for record in records),
            "by_code": by_code,
            "by_status": by_status,
            "records_without_defects": sum(not record["defects"] for record in records),
            "empty_notes": [record["id"] for record in records if record["note_state"] == "empty"],
            "ambiguous_records": [record["id"] for record in records
                                  if record["ambiguity_status"] == "ambiguous"],
            "unspecified_records": [record["id"] for record in records
                                    if record["ambiguity_status"] == "unspecified"],
        },
    }


def frozen_selection(path: Path = OWNER_REVIEW) -> dict:
    """Validate immutable source and preserve all owner-provided fields verbatim.

    No staging audio is read; historical stage parameters not in the feedback
    remain *unknown*. The returned document can be rendered or recorded by an
    existing supported runner without creating a second decision ledger.
    """
    raw = Path(path).read_bytes()
    if hashlib.sha256(raw).hexdigest() != OWNER_REVIEW_SHA256:
        raise ValueError("frozen owner feedback SHA-256 mismatch; refuse to rebind evidence")
    with Path(path).open(encoding="utf-8", newline="") as stream:
        reader = csv.DictReader(stream, delimiter="\t", strict=True)
        if tuple(reader.fieldnames or ()) != EXPECTED_COLUMNS:
            raise ValueError("frozen owner feedback columns have changed")
        rows = list(reader)
    indexed = {}
    for row in rows:
        identifier = row["id"]
        if identifier in indexed or identifier != f'{row["speaker"]}:{identifier.partition(":")[2]}':
            raise ValueError(f"duplicate or malformed owner feedback ID: {identifier}")
        if row["verdict"] not in ("ok", "bad"):
            raise ValueError(f"unsupported owner verdict for {identifier}")
        for key in ("model_sha256", "audio_sha256", "english_audio_sha256", "page_sha256"):
            digest = row.get(key, "")
            if len(digest) != 64 or any(char not in "0123456789abcdef" for char in digest):
                raise ValueError(f"invalid {key} for {identifier}")
        if row["page_sha256"] != REVIEWED_PAGE_SHA256:
            raise ValueError(f"different reviewed audition page for {identifier}")
        indexed[identifier] = row
    counts = Counter(row["verdict"] for row in rows)
    if len(rows) != 176 or counts != {"ok": 34, "bad": 142}:
        raise ValueError("unexpected 2026-10-27 owner review coverage")
    if set(UNJUDGED) & indexed.keys():
        raise ValueError("an unjudged ID has been silently assigned a historical verdict")
    if indexed["spy:SPY-0571"]["verdict"] != "bad" or indexed["spy:SPY-0571"]["note"].strip() != "perfect":
        raise ValueError("owner's SPY-0571 conflict has changed")
    classification = classify_judgments(rows)
    classes = {record["id"]: record for record in classification["records"]}
    anchors = []
    for identifier, question in STAGE_ANCHORS:
        if identifier not in indexed:
            raise ValueError(f"diagnostic anchor absent from frozen review: {identifier}")
        anchors.append({"id": identifier, "question": question, "verdict": indexed[identifier]["verdict"],
                        "audio_sha256": indexed[identifier]["audio_sha256"],
                        "english_audio_sha256": indexed[identifier]["english_audio_sha256"],
                        "model_sha256": indexed[identifier]["model_sha256"],
                        "defect_codes": _codes(classes[identifier])})
    if len(anchors) > 12 or len({anchor["id"] for anchor in anchors}) != len(anchors):
        raise ValueError("diagnostic stage set must be at most twelve distinct items")
    classification["counts"]["anchor_defect_codes"] = {
        anchor["id"]: list(anchor["defect_codes"]) for anchor in anchors}
    # Include all 34 positives, even when their notes identify imperfections.
    return {
        "schema": "tf2hu-owner-diagnostic-v1",
        "feedback_sha256": OWNER_REVIEW_SHA256,
        "reviewed_page_sha256": REVIEWED_PAGE_SHA256,
        "judgments": rows,
        "positive_controls": [row["id"] for row in rows if row["verdict"] == "ok"],
        "unjudged": [{"id": identifier, "verdict": None, "audio_sha256": None,
                      "model_sha256": None, "note": None} for identifier in UNJUDGED],
        "conflicts": [{"id": identifier, "reason": reason, "owner_verdict": indexed[identifier]["verdict"],
                       "owner_note": indexed[identifier]["note"]} for identifier, reason in CONFLICTS.items()],
        "stage_anchors": anchors,
        "counts": {"judged": len(rows), "ok": counts["ok"], "bad": counts["bad"],
                   "unjudged": len(UNJUDGED), "selected": len(rows) + len(UNJUDGED)},
        "classification": classification,
    }


def _print_defects(document):
    counts = document["classification"]["counts"]
    print(f"Diagnostic defect classification: {counts['defect_mentions']} defect mentions, "
          f"{counts['positive_mentions']} positive remarks, "
          f"{counts['records_without_defects']} records without a reported defect")
    for verdict in ("ok", "bad"):
        row = counts["by_verdict"][verdict]
        print(f'{verdict}: {row["records"]} records, {row["records_with_defects"]} with defects, '
              f'{row["defect_mentions"]} defect mentions')
    for code, number in counts["by_code"].items():
        if number:
            print(f"  {code}: {number}")
    print("ambiguous: " + (", ".join(counts["ambiguous_records"]) or "none"))
    print("unspecified: " + (", ".join(counts["unspecified_records"]) or "none"))
    print("empty notes: " + (", ".join(counts["empty_notes"]) or "none"))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json", action="store_true", help="print complete frozen evidence as JSON")
    parser.add_argument("--defects", action="store_true",
                        help="print compact diagnostic defect counts")
    args = parser.parse_args(argv)
    try:
        document = frozen_selection()
    except (ValueError, OSError, csv.Error) as error:
        parser.exit(1, f"frozen diagnostics unavailable: {error}\n")
    if args.json:
        print(json.dumps(document, ensure_ascii=False, indent=2))
    elif args.defects:
        _print_defects(document)
    else:
        counts = document["counts"]
        print(f'Frozen owner feedback: {counts["ok"]} ok, {counts["bad"]} bad, '
              f'{counts["unjudged"]} unjudged; {len(document["stage_anchors"])} diagnostic anchors')
        print("Production remains BLOCKED; no new approvals or audio have been produced.")
        for anchor in document["stage_anchors"]:
            print(f'{anchor["id"]} [{anchor["verdict"]}] {anchor["question"]}')
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
