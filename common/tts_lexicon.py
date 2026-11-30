"""Global TTS pronunciation lexicon (``mapping/tts_lexicon.tsv``, owner request 2026-11-30).

Drama 3 mispronounces some Hungarian words on every seed (word-final "c" -> "k": harminc -> harmink;
őrtorony -> őrtoroni; férgek -> fervek; francba -> frankba).  One table lists them:

``word  kind  tts_forms  status  note``

* kind ``respell``: a TTS-only spelling (the line text stays); ``replace``: a synonym (changes the line, the owner
  approves each); ``watch``: risky, no fix yet.
* tts_forms: ``||``-separated candidates, the first one is used once the row is approved.
* status ``candidate`` | ``approved`` | ``rejected``.

``apply`` only uses rows with kind respell AND status approved, so adding candidates never changes a synthesis.
"""

from __future__ import annotations

import csv
import re
from dataclasses import dataclass
from pathlib import Path

from common import paths

LEXICON = paths.ROOT / "mapping" / "tts_lexicon.tsv"
LETTERS = "a-zA-ZáéíóöőúüűÁÉÍÓÖŐÚÜŰ"
WORD = re.compile(rf"[{LETTERS}]+")


@dataclass(frozen=True)
class Entry:
    word: str
    kind: str
    forms: tuple[str, ...]
    status: str
    note: str = ""


def load(path: Path | None = None) -> list[Entry]:
    path = Path(path) if path is not None else LEXICON
    if not path.is_file():
        return []
    with path.open(encoding="utf-8", newline="") as stream:
        return [Entry(row["word"].strip().lower(), row["kind"].strip(), tuple(f.strip() for f in (row.get("tts_forms") or "").split("||") if f.strip()),
                      row["status"].strip(), (row.get("note") or "").strip())
                for row in csv.DictReader(stream, delimiter="\t") if (row.get("word") or "").strip()]


def risky_words(text: str, entries: list[Entry]) -> list[str]:
    """Lexicon words (any kind / status except rejected) occurring in ``text`` as whole words, in text order."""
    known = {e.word for e in entries if e.status != "rejected"}
    seen, out = set(), []
    for word in WORD.findall(text or ""):
        low = word.lower()
        if low in known and low not in seen:
            seen.add(low)
            out.append(low)
    return out


def apply(text: str, entries: list[Entry] | None = None) -> str:
    """Replace approved respell words by their first tts form; tags ``[...]`` and punctuation stay untouched."""
    entries = load() if entries is None else entries
    table = {e.word: e.forms[0] for e in entries if e.kind == "respell" and e.status == "approved" and e.forms}
    if not table or not text:
        return text

    def swap(match: re.Match) -> str:
        word = match.group(0)
        form = table.get(word.lower())
        if form is None:
            return word
        return form[0].upper() + form[1:] if word[0].isupper() else form

    parts = re.split(r"(\[[^\]]*\])", text)          # keep emotion tags verbatim
    return "".join(part if part.startswith("[") else WORD.sub(swap, part) for part in parts)
