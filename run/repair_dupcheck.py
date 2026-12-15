"""Repair round: detect a take in which the same sentence/phrase is spoken twice (owner 2026-12-15: very many lines were rejected for exactly that).

Drama 3 sometimes speaks a line two times in one clip.  The gate's recognizer hears it (``hyp``); this module compares what was heard
with what was asked for:

  * phrase repeat: an n-gram (n >= 3, or n = 2 in a hypothesis of >= 6 words) occurs more often in the hypothesis than in the asked text;
  * tiled repeat: the whole hypothesis is the asked text two or more times in a row;
  * overlong: the hypothesis has far more words than the asked text AND the take is much longer than the English original.

A flagged take gets the gate verdict ``dup`` (run.repair_steps.step_gate): it is not converted, mastered or shown, so the owner never
hears it and it can never be picked as the best take.  Pure functions, no GPU.
"""

from __future__ import annotations

import re
from collections import Counter

_TAG = re.compile(r"\[[^\]]*\]|</?[a-z_]+>")
_WORD = re.compile(r"[a-záéíóöőúüű0-9]+")


def words(text: str) -> list[str]:
    return _WORD.findall(_TAG.sub(" ", (text or "").lower()))


def _ngrams(tokens: list[str], n: int) -> Counter:
    return Counter(tuple(tokens[i:i + n]) for i in range(len(tokens) - n + 1))


def repeated(asked: str, heard: str, duration_s: float = 0.0, original_s: float = 0.0) -> str:
    """'' when the take is fine, else a short reason (the same text spoken more than asked)."""
    e, h = words(asked), words(heard)
    if not e or len(h) < 2:
        return ""
    for k in range(2, len(h) // len(e) + 1):                                   # tiled: the asked text spoken k times in a row
        if len(h) == k * len(e) and h == e * k and _ngrams(e, len(e)).get(tuple(e), 0) < 2:
            return f"the whole line is spoken {k} times"
    for n in range(2, len(h) // 2 + 1):
        if n == 2 and len(h) < 6:
            continue
        eg, hg = _ngrams(e, n), _ngrams(h, n)
        for gram, count in hg.items():
            if count >= 2 and count > eg.get(gram, 0) and (n >= 3 or len(set(gram)) > 1):          # a bigram of one repeated word is a stutter, not a repeat
                return "repeated phrase: " + " ".join(gram)
    if len(h) > 1.7 * len(e) + 2 and original_s > 0 and duration_s > 1.6 * original_s:
        return f"overlong: {len(h)} words heard for {len(e)} asked, {duration_s:.1f}s vs {original_s:.1f}s original"
    return ""
