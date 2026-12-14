"""Repair round R1: the authoring file format (one TSV row per rejected line) and its text helpers.

    id <TAB> v1 || v2 || ... || v10 <TAB> tags1 <TAB> tags2 <TAB> kind <TAB> note

* ``variants``: ten UNIQUE plain Hungarian texts (the same meaning with other words); ``v1`` is the translation of record.
* ``tags1`` / ``tags2``: two different emotion-tag sets, one group per sentence separated by `` | ``
  (``[angry][shouting] | [determined]``); every variant has the same number of sentences, so the same tags fit all ten.
* Every variant is rendered with BOTH tag sets: 10 x 2 = 20 takes per line (labels A-T).
* ``kind``: space separated reasons (``dup`` repeated translation, ``pron`` Drama 3 cannot say a word, ``emo`` emotion tags,
  ``tr`` weak translation, ``name`` a character name); ``note``: a short rationale.

A NEW module (the running v3 chain re-reads the old ones in its subprocesses; nothing of it is edited during a run).
"""

from __future__ import annotations

import re

SEP = " || "
TAG_SEP = " | "
VARIANTS = 10
VOWELS = "aáeéiíoóöőuúüű"
_TAG = re.compile(r"\[[^\]]*\]|</?[a-z_]+>")


def norm(text: str) -> str:
    """The words of a line, lowercase, without tags and punctuation (two lines with the same norm say the same thing)."""
    return " ".join(re.findall(r"[a-záéíóöőúüű0-9]+", _TAG.sub(" ", text or "").lower()))


def sentences(text: str) -> list[str]:
    """The sentences of a line (split after . ! ? and after a closing quote that follows them)."""
    parts = re.split(r"(?<=[.!?])[\"”']?\s+", (text or "").strip())
    return [p for p in parts if p]


def syllables(text: str) -> int:
    """Hungarian syllables = vowel letters (tags do not count); the same estimate the translation tables used."""
    return sum(1 for ch in _TAG.sub(" ", text or "").lower() if ch in VOWELS)


def compose(variant: str, tags: list[str]) -> str:
    """The Drama 3 input: the tag group of every sentence in front of it."""
    sents = sentences(variant)
    if len(tags) != len(sents):
        raise ValueError(f"{len(tags)} tag groups for {len(sents)} sentences: {variant!r}")
    return " ".join((f"{t} {s}" if t else s) for t, s in zip(tags, sents))


def parse_line(line: str) -> dict:
    """One authoring row -> {id, variants, tags1, tags2, kind, note}."""
    cols = line.rstrip("\n").split("\t")
    cols += [""] * (6 - len(cols))
    return {"id": cols[0].strip(),
            "variants": [v.strip() for v in cols[1].split("||") if v.strip()],
            "tags1": [t.strip() for t in cols[2].split("|")] if cols[2].strip() else [],
            "tags2": [t.strip() for t in cols[3].split("|")] if cols[3].strip() else [],
            "kind": cols[4].strip(), "note": cols[5].strip()}


def dump_line(row: dict) -> str:
    return "\t".join([row["id"], SEP.join(row["variants"]), TAG_SEP.join(row["tags1"]), TAG_SEP.join(row["tags2"]),
                      row.get("kind", ""), row.get("note", "")])


def read(path) -> list[dict]:
    """All rows of an authoring file (a header line starting with ``id`` and ``#`` comments are skipped)."""
    rows = []
    for line in open(path, encoding="utf-8"):
        if not line.strip() or line.startswith("#") or line.startswith("id\t"):
            continue
        rows.append(parse_line(line))
    return rows
