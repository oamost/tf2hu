"""Deterministic, metadata-only original-audio references for the T3.9 spike.

Roles are candidate labels, not verified performances.  No audio is listened to,
copied, transcribed, or synthesized by this selector.
"""

from __future__ import annotations

import csv
import re
from dataclasses import dataclass

from mapping import context, measure_durations, roster, text_sources

OUT = "mapping/listening_samples.tsv"
ROLES = ("question", "plain_statement", "yell_battlecry", "laugh_nonverbal", "longline")
_NONVERBAL = re.compile(r"laugh|chuckle|giggle|roar|growl|mumble|takedamage|pain|beep|wordless|grunt|howl|gurgl", re.I)
_YELL = re.compile(r"battlecry|battle_cry|shout|yell|scream|attack|charge", re.I)
_WORDS = re.compile(r"[A-Za-zÀ-ž]+")


@dataclass(frozen=True)
class Sample:
    id: str
    speaker: str
    role: str
    seconds: float
    evidence: str


def select(records: dict[str, text_sources.TextRecord], durations: dict[str, float],
           owners: tuple[str, ...] | list[str] | None = None
           ) -> tuple[list[Sample], dict[str, tuple[str, ...]]]:
    """Return selected references and explicit per-owner unavailable roles.

    Wording-based roles exclude ASR, unresolved and ambiguous records.  Filename
    and explicit annotation are evidence of a *candidate* sound, not certification
    of what the recording contains.  The longest role uses measured audio length.
    """
    owners = roster.all_speakers() if owners is None else owners
    grouped: dict[str, list[tuple[str, text_sources.TextRecord, float]]] = {
        owner: [] for owner in owners}
    for id, record in records.items():
        owner = roster.classify(id)
        if owner in grouped and durations.get(id, 0) > 0:
            grouped[owner].append((id, record, durations[id]))

    selected: list[Sample] = []
    missing: dict[str, tuple[str, ...]] = {}
    for owner in owners:
        candidates = sorted(grouped[owner], key=lambda row: row[0])
        used: set[str] = set()
        absent: list[str] = []
        for role in ROLES:
            # A phonetic spelling of a mumble (or a laugh) is not literal
            # dialogue, even when its transcription includes punctuation.
            if roster.PROFILES[owner].non_verbal and role in {
                    "question", "plain_statement", "longline"}:
                absent.append(role)
                continue
            matches: list[tuple[tuple, str, float, str]] = []
            for id, record, seconds in candidates:
                if id in used:
                    continue
                spoken, note = context.split_annotation(record.text)
                trusted = bool(spoken) and record.source not in {
                    "asr", "unresolved", "ambiguous", "phoneme", "phoneme_via_twin"}
                name = id.rsplit("/", 1)[-1].rsplit(".", 1)[0]
                clue = _NONVERBAL.search(name) or _NONVERBAL.search(note)
                clue_source = "filename" if _NONVERBAL.search(name) else "transcript annotation"
                if role == "question" and trusted and "?" in spoken:
                    matches.append(((id,), id, seconds, f"transcript punctuation (?); source={record.source}"))
                elif (role == "plain_statement" and trusted and len(_WORDS.findall(spoken)) >= 3
                      and not any(p in spoken for p in "?!") and not clue):
                    matches.append(((id,), id, seconds, f"transcript plain wording; source={record.source}"))
                elif role == "yell_battlecry":
                    if _YELL.search(note):
                        matches.append(((0, id), id, seconds, "transcript annotation (yell/shout)"))
                    elif _YELL.search(name):
                        matches.append(((1, id), id, seconds, "filename battle/action token (delivery unverified)"))
                elif role == "laugh_nonverbal" and clue:
                    matches.append(((0 if not spoken else 1,
                                     0 if _NONVERBAL.search(name) else 1, id), id, seconds,
                                    f"{clue_source} nonverbal token (delivery unverified)"))
                elif role == "longline" and trusted:
                    matches.append(((-seconds, id), id, seconds,
                                    f"longest remaining eligible clip by measured duration; source={record.source}"))
            if not matches:
                absent.append(role)
                continue
            _, id, seconds, evidence = min(matches, key=lambda match: match[0])
            used.add(id)
            selected.append(Sample(id, owner, role, seconds, evidence))
        missing[owner] = tuple(absent)
    return selected, missing


def main() -> None:
    rows, missing = select(text_sources.load(), measure_durations.load())
    uncovered = sorted(set(roster.SPEAKERS) - {row.speaker for row in rows})
    if uncovered:
        raise ValueError(f"no reference candidates for owners: {', '.join(uncovered)}")
    with open(OUT, "w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle, delimiter="\t", lineterminator="\n")
        writer.writerow(("id", "speaker", "role", "seconds", "evidence"))
        writer.writerows((row.id, row.speaker, row.role, f"{row.seconds:.4f}", row.evidence)
                         for row in rows)
    print(f"{len(rows)} references, {len(missing)} owners; missing roles: "
          + ", ".join(f"{owner}={len(roles)}" for owner, roles in missing.items() if roles))


if __name__ == "__main__":
    main()
