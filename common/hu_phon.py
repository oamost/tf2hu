"""Hungarian sound-level comparison for ASR transcripts (pipeline v3).

Hungarian spelling and pronunciation differ in a few regular places, and an ASR that writes what it hears (the CTC listener) or
a Whisper that sometimes does, produce the spoken form: ``tolja`` is said ``tojja``, ``védjétek`` ``végyétek``, ``nevetséges``
``nevecséges``.  Comparing spelling with spelling would count a correct take as wrong.  ``phon_text`` maps both sides to one form:
pure vowel-length pairs folded (í/i, ó/o, ő/ö, ú/u, ű/ü; a/á and e/é stay apart: those differ in quality and are a real Drama 3
error), j-assimilation (lj, ly -> j; dj -> gy; tj -> ty; nj -> ny), affricates (ts, ds -> cs; tsz, dsz -> c), doubled consonants
single.  Voicing is NOT folded: a devoiced final d (kapd -> kapt) is a real mistake.
"""
from __future__ import annotations

import re
import unicodedata

_LENGTH = str.maketrans({"í": "i", "ó": "o", "ő": "ö", "ú": "u", "ű": "ü"})
_SUBST = (("lj", "j"), ("ly", "j"), ("dj", "gy"), ("tj", "ty"), ("nj", "ny"),
          ("tsz", "c"), ("dsz", "c"), ("ts", "cs"), ("ds", "cs"))
_DIGRAPH_DOUBLE = re.compile(r"([csz])\1([szy])|([gnt])\3(y)")      # ssz -> sz, ccs -> cs, zzs -> zs, ggy -> gy, nny -> ny, tty -> ty
_DOUBLE = re.compile(r"([bcdfghjklmnprstvz])\1")
_WORD = re.compile(r"[a-záéíóöőúüű]+")


def phon_word(word: str) -> str:
    w = unicodedata.normalize("NFC", word.lower()).translate(_LENGTH)
    if "dzs" not in w:
        for a, b in _SUBST:
            w = w.replace(a, b)
    else:
        for a, b in _SUBST:
            if a not in ("ds", "dsz"):
                w = w.replace(a, b)
    w = _DIGRAPH_DOUBLE.sub(lambda m: (m.group(1) + m.group(2)) if m.group(1) else (m.group(3) + m.group(4)), w)
    return _DOUBLE.sub(r"\1", w)


def phon_words(text: str) -> list[str]:
    return [phon_word(w) for w in _WORD.findall(unicodedata.normalize("NFC", text.lower()))]


def phon_text(text: str) -> str:
    return " ".join(phon_words(text))
