"""Pipeline v3 planner: which lines are synthesised, in which stable batches, with which seeds.

A batch = up to ``size`` lines of ONE speaker (one Drama 3 model load per batch).  Batch ids are stable: fixed alphabetical speaker order, phase 1 normal speech then phase 2 MvM robots, lines by id.
"""
from __future__ import annotations

import collections
import csv
import re
from pathlib import Path
from dataclasses import dataclass

from run.tts_batch import is_speech_tts, row_key, seed_for

PRIMARY_TAKES = 5          # takes A-E: the current text, seeds 200-204
SWAPPED_TAKES = 5          # takes F-J: the same line with the approved word swaps, seeds 210-214 (mandatory for every line)
TAKES = PRIMARY_TAKES + SWAPPED_TAKES      # ten takes per line, each with its own seed and its own swap variant
BATCH_SIZE = 32


@dataclass(frozen=True)
class Batch:
    id: str
    speaker: str
    ids: tuple[str, ...]


def select_rows(rows: list[dict]) -> list[dict]:
    """The synthesised lines: category speech and rule tts (copy / rvc_only / nonspeech rows are not touched)."""
    return [r for r in rows if is_speech_tts(r)]


def is_mvm(row: dict) -> bool:
    """A line of the MvM robots (vo/mvm/...): phase 2 of the run (RVC uses the speaker's robot model for them)."""
    return "/mvm/" in (row.get("path") or "")


def phase_of(batch: "Batch") -> int:
    """1 = normal speech, 2 = MvM robot lines with an own text, 3 = MvM lines derived from an accepted normal take (v3_derive)."""
    return 3 if "-mvmdup-" in batch.id else 2 if "-mvm-" in batch.id else 1


def text_key(row: dict) -> str:
    """The words of a line, lowercase, without tags, punctuation and case: two lines with the same key say the same thing ('' = no text)."""
    text = row.get("text_a") or row.get("tts_text") or row.get("hungarian") or ""
    text = re.sub(r"\[[^\]]*\]|</?[a-z_]+>", " ", text).lower()
    return " ".join(re.findall(r"[a-záéíóöőúüű0-9]+", text))


def mvm_sources(rows: list[dict]) -> dict[str, list[str]]:
    """{MvM line id: [ids of the normal lines of the SAME speaker with the same words]} - only MvM lines that have such a twin.
    Their voice is not generated again: it is derived from the accepted take of the normal line (run.v3_derive)."""
    normal: dict[tuple[str, str], list[str]] = collections.defaultdict(list)
    for r in select_rows(rows):
        if not is_mvm(r) and text_key(r):
            normal[(r["speaker"], text_key(r))].append(row_key(r))
    out = {}
    for r in select_rows(rows):
        if is_mvm(r) and (r["speaker"], text_key(r)) in normal and text_key(r):
            out[row_key(r)] = sorted(normal[(r["speaker"], text_key(r))])
    return out


def batches(rows: list[dict], size: int = BATCH_SIZE) -> list[Batch]:
    """Fixed order (owner 2026-12-09): phase 1 = the normal speech of every speaker, phase 2 = the MvM robot speech of every speaker;
    inside a phase the speakers alphabetically (the dashboard's order), lines by id, so a restart always rebuilds the same batches.
    Batch ids: ``<speaker>-NNN`` (phase 1), ``<speaker>-mvm-NNN`` (phase 2).  MvM lines that have a normal twin (same speaker, same words) are
    NOT planned here: they are derived from the owner's accepted normal take (phase 3, run.v3_derive)."""
    out = []
    twins = mvm_sources(rows)
    for mvm in (False, True):
        by_speaker: dict[str, list[str]] = collections.defaultdict(list)
        for r in select_rows(rows):
            if is_mvm(r) == mvm and row_key(r) not in twins:
                by_speaker[r["speaker"]].append(row_key(r))
        for speaker in sorted(by_speaker):
            ids = sorted(by_speaker[speaker])
            for n, start in enumerate(range(0, len(ids), size)):
                out.append(Batch(f"{speaker}-{'mvm-' if mvm else ''}{n:03d}", speaker, tuple(ids[start:start + size])))
    return out


def seed(line_id: str, k: int, alt: bool = False) -> int:
    """Deterministic seed of take ``k`` (0-4 primary, 0-2 alternative-text); the documented ``seed_for`` with a namespace."""
    return seed_for(line_id, (210 if alt else 200) + k)


TAG_OR_WORD = re.compile(r"(\[[^\]]*\]|</?[a-z_]+>|[A-Za-záéíóöőúüűÁÉÍÓÖŐÚÜŰ]+)")


def load_swap_candidates(path: Path) -> dict[str, list[tuple[str, str]]]:
    """mapping/pron_swaps.tsv -> {word: [(swap, unless), ...]} in file order (several rows per word = fallback candidates).
    ``unless`` is a regex: when it matches the line (lowercase, tags removed) the swap is NOT applied there (grammar / meaning)."""
    out: dict[str, list[tuple[str, str]]] = {}
    for r in csv.DictReader(Path(path).open(encoding="utf-8"), delimiter="\t"):
        word, swap = (r.get("word") or "").strip().lower(), (r.get("swap") or "").strip()
        if word and swap and swap not in [s for s, _ in out.get(word, [])]:
            out.setdefault(word, []).append((swap, (r.get("unless") or "").strip()))
    return out


def load_swaps(path: Path) -> dict[str, tuple[str, str]]:
    """The default (first) candidate of every word."""
    return {w: c[0] for w, c in load_swap_candidates(path).items()}


def _plain(text: str) -> str:
    return " ".join(re.sub(r"\[[^\]]*\]|</?[a-z_]+>", " ", text).lower().split())


def apply_swaps(text: str, swaps: dict) -> tuple[str, list[tuple[str, str]]]:
    """Replace whole words by their swap (tags untouched; ALL-CAPS and first-letter case kept); a swap whose ``unless`` regex
    matches the line is skipped.  ``swaps`` values: a string or (swap, unless).  Returns (new text, [(old, new)])."""
    changed = []
    parts = []
    plain = _plain(text)
    for tok in TAG_OR_WORD.split(text):
        low = tok.lower()
        if tok and not tok.startswith(("[", "<")) and low in swaps:
            val = swaps[low]
            new, unless = (val, "") if isinstance(val, str) else val
            if unless and re.search(unless, plain):
                parts.append(tok)
                continue
            if len(tok) > 1 and tok.isupper():
                new = new.upper()
            elif tok[0].isupper():
                new = new[0].upper() + new[1:]
            changed.append((tok, new))
            _fix_article(parts, new)
            parts.append(new)
        else:
            parts.append(tok)
    return "".join(parts), changed


_VOWELS = set("aáeéiíoóöőuúüűAÁEÉIÍOÓÖŐUÚÜŰ")


def _fix_article(parts: list[str], new: str) -> None:
    """The definite article agrees with the swapped word: "a" before a consonant, "az" before a vowel (case kept)."""
    if len(parts) < 2 or parts[-1].strip() or not parts[-1]:
        return                                          # the previous part must be plain whitespace before the article
    art = parts[-2]
    if art.lower() not in ("a", "az"):
        return
    want = "az" if new[:1] in _VOWELS else "a"
    if art.isupper() and len(art) > 1 or (art == "A" and new.isupper() and len(new) > 1):
        want = want.upper()
    elif art[0].isupper():
        want = want.capitalize()
    parts[-2] = want


def _swap_case(tok: str, new: str) -> str:
    if len(tok) > 1 and tok.isupper():
        return new.upper()
    return new[0].upper() + new[1:] if tok[0].isupper() else new


def _slots(text: str, options: dict) -> tuple[list[str], list[tuple[int, str, list[str]]]]:
    """The tokens of ``text`` and its swap slots: (token index, lowercase word, [usable candidates]) - a candidate whose ``unless``
    regex matches the line is not usable there."""
    toks, plain, slots = TAG_OR_WORD.split(text), _plain(text), []
    for i, tok in enumerate(toks):
        low = tok.lower()
        if tok and not tok.startswith(("[", "<")) and low in options:
            cands = []
            for c in options[low]:
                new, unless = (c, "") if isinstance(c, str) else c
                if not (unless and re.search(unless, plain)):
                    cands.append(new)
            if cands:
                slots.append((i, low, cands))
    return toks, slots


def swap_pool(text: str, options: dict) -> dict[str, list[str]]:
    """{word: [usable candidates]} of the swappable words of a line."""
    _, slots = _slots(text, options)
    pool: dict[str, list[str]] = {}
    for _, word, cands in slots:
        pool.setdefault(word, cands)
    return pool


def variant_texts(text: str, options: dict, n: int = TAKES) -> list[tuple[str, list[tuple[str, str]]]]:
    """Up to ``n`` distinct renderings of a line: the original first, then single swaps, then combinations (fewest swaps first).
    Each is (text, [(old, new), ...])."""
    import itertools
    toks, slots = _slots(text, options)
    sizes = [len(c) + 1 for _, _, c in slots]
    combos = sorted(itertools.islice(itertools.product(*[range(k) for k in sizes]), 20000), key=lambda c: (sum(1 for x in c if x), c))
    out, seen = [], set()
    for combo in combos:
        parts, changed = list(toks), []
        for (idx, _, cands), pick in zip(slots, combo):
            if pick:
                new = _swap_case(toks[idx], cands[pick - 1])
                changed.append((toks[idx], new))
                head = parts[:idx]
                _fix_article(head, new)                         # "a"/"az" before the swapped word agrees with it
                parts[:idx] = head
                parts[idx] = new
        text_v = "".join(parts)
        if text_v not in seen:
            seen.add(text_v)
            out.append((text_v, changed))
        if len(out) >= n:
            break
    return out


def take_variants(text: str, options: dict, n: int = TAKES) -> list[tuple[str, list[tuple[str, str]]]]:
    """One variant per take (``n`` takes): the distinct variants are spread over the takes in order, so two variants split 5/5
    (A-E original, F-J swapped, as before), three 4/3/3, and with ten or more every take has its own."""
    vs = variant_texts(text, options, n)
    return [vs[(i * len(vs)) // n] for i in range(n)]


EMOTION_SLOT = {3: 1, 4: 2}     # position inside a group of five (A-E, F-J) -> alternative tag set; the no-reference takes (D/E, I/J) follow the tags most

LOUD_TAGS = ("shouting", "screaming")          # the TTS shouts too often (owner 2026-12-10): the no-reference takes never carry them
_TAG_GROUP = re.compile(r"\[[^\[\]]+\](?:[ \t]*\[[^\[\]]+\])*")     # adjacent tags, e.g. "[angry][shouting]" or "[proud][emphasis][shouting]"
_TAG_PART = re.compile(r"([ \t]*)\[([^\[\]]+)\]")


def no_shout(text: str) -> str:
    """Drop the loudness of a text: in every tag group a [shouting]/[screaming] tag becomes [emphasis], or is removed when the
    group already has [emphasis] (no duplicate, no doubled loudness).  Other tags, the words and the <speaker> markers stay."""
    def fix(match: re.Match) -> str:
        parts = _TAG_PART.findall(match.group(0))
        if not any(tag.strip().lower() in LOUD_TAGS for _, tag in parts):
            return match.group(0)
        has_emphasis = any(tag.strip().lower() == "emphasis" for _, tag in parts)
        out = []
        for sep, tag in parts:
            if tag.strip().lower() in LOUD_TAGS:
                if has_emphasis:
                    continue                       # the group already has [emphasis]: drop the loud tag with its separator
                tag = "emphasis"
            out.append(f"{sep}[{tag}]")
        return "".join(out)
    return _TAG_GROUP.sub(fix, text)


def emotion_variants(text: str, options: dict, alts: dict, n: int = TAKES) -> list[tuple[str, list[tuple[str, str]]]]:
    """``take_variants`` plus emotion variety (owner 2026-12-09): takes D and I carry the first alternative tag set of the line
    (``alts[text] = (alt1, alt2)``, run.emotion_alts), E and J the second.  The alternative has the same words, so the word swaps
    of that take are re-applied on it: the swap axis (original word A-E, swapped F-J) stays independent and the swap statistics
    (the ``changed`` lists) are unchanged.  A missing alternative leaves the take on the main tags.  The no-reference takes
    never shout (``no_shout``), with or without an alternative; the other takes are unchanged."""
    base = take_variants(text, options, n)
    pair = alts.get(text) or ("", "")
    out = []
    for i, (t, changed) in enumerate(base):
        alt = pair[EMOTION_SLOT[i % 5] - 1] if i % 5 in EMOTION_SLOT else ""
        if alt:
            same = [tv for tv, ch in variant_texts(alt, options, 1000) if ch == changed]
            if same:
                t = same[0]
        if i % 5 in EMOTION_SLOT:
            t = no_shout(t)
        out.append((t, changed))
    return out


def merge_texts(rows: list[dict], swaps: dict[str, str]) -> list[dict]:
    """The v3 line table: ``text_a`` = the current text (takes A-E), ``text_b`` = the same line with the approved word swaps
    (takes F-J; equal to text_a when no word is swapped), ``swapped`` = "old>new;..." for the dashboard; ``tts_text`` stays text_a."""
    out = []
    for r in rows:
        text = r.get("tts_text") or r.get("hungarian") or ""
        text_b, changed = apply_swaps(text, swaps)
        out.append({**r, "tts_text": text, "text_a": text, "text_b": text_b, "swapped": ";".join(f"{a}>{b}" for a, b in changed)})
    return out
