"""Word-risk flags per clip for the review dashboard (``state/review/word_flags.tsv``).

For every row of ``state/lines.tsv``:

* ``words`` - lexicon words (``mapping/tts_lexicon.tsv``) in the Hungarian line;
* ``heard`` - ``word->asr_word`` pairs: a lexicon word the current take's transcript does not contain, a LETTER READ
  THE ENGLISH WAY (s -> sz: "meg is" -> "meg isz", gy -> g, c -> cs ...), or a TRUNCATED ENDING (a word of >= 4 letters heard with the same stem but its last 1-2 letters missing or different:
  harminc -> harmin / harmink).  When a Hungarian-ASR transcript exists (``state/pron_check/<speaker>.tsv``
  ``hyp_hu``) a truncation only counts if BOTH transcripts show it.

Current transcript = ``best.hyp`` of ``state/review/fix_work/<speaker>.select.json`` if present, else the last row
for the id in ``state/tts_verify/<speaker>.tsv``.  CPU only; refresh after every ASR run.

    python -m run.word_flags
"""

from __future__ import annotations

import collections
import csv
import difflib
import json
import os
import re
import tempfile
from pathlib import Path

from common import paths, tts_lexicon
from run.tts_batch import read_rows, row_key

HEADER = ("id", "speaker", "words", "heard")
TOKEN = re.compile(r"[a-záéíóöőúüű]+")


def tokens(text: str) -> list[str]:
    return TOKEN.findall((text or "").lower())


_PLAIN = str.maketrans("áéíóöőúüű", "aeiooouuu")


def truncated(word: str, heard: str) -> bool:
    """``heard`` is ``word`` with its last 1-2 letters missing or replaced (harminc -> harmin / harmink).

    Accent-only differences (riadó -> riado) are ASR spelling noise, not a cut ending."""
    if len(word) < 4 or not heard or heard == word or len(heard) < 3:
        return False
    if word.translate(_PLAIN) == heard.translate(_PLAIN):
        return False
    if word.startswith(heard) and 1 <= len(word) - len(heard) <= 2:
        return True
    stem = len(word) - 1 if len(word) < 6 else len(word) - 2
    return heard[:stem] == word[:stem] and abs(len(heard) - len(word)) <= 1 and heard[-1] != word[-1]


def truncations(ref: str, hyp: str) -> list[tuple[str, str]]:
    """(word, heard) pairs of one-to-one replaced words that look truncated."""
    r, h = tokens(ref), tokens(hyp)
    out = []
    for op, i1, i2, j1, j2 in difflib.SequenceMatcher(a=r, b=h, autojunk=False).get_opcodes():
        if op == "replace" and i2 - i1 == j2 - j1:
            out += [(r[i], h[j1 + k]) for k, i in enumerate(range(i1, i2)) if truncated(r[i], h[j1 + k])]
    return out


# Hungarian letters Drama 3 reads the English way: s (= sh) said as sz (meg is -> meg isz, siker -> sziker),
# gy said as g (gyerünk -> gerünk), c said as cs, cs as c, ny as n, zs as z, ty as t, ly as l, sz as s.
DIGRAPH_SUBS = (("s", "sz"), ("sz", "s"), ("gy", "g"), ("c", "cs"), ("cs", "c"), ("ny", "n"), ("zs", "z"), ("ty", "t"), ("ly", "l"))
_OWNER = {"s": ("sz", "zs", "cs"), "z": ("sz", "zs"), "c": ("cs",), "g": ("gy",), "n": ("ny",), "t": ("ty",), "l": ("ly",)}


def letter_variants(word: str) -> set[str]:
    """``word`` with ONE Hungarian letter swapped for its English-style reading (single letters inside digraphs skipped)."""
    out = set()
    for a, b in DIGRAPH_SUBS:
        start = 0
        while (i := word.find(a, start)) >= 0:
            start = i + 1
            if len(a) == 1 and any(word[max(0, i - 1):i + 1] == d or word[i:i + 2] == d for d in _OWNER.get(a, ())):
                continue
            out.add(word[:i] + b + word[i + len(a):])
    return out


def letter_confusions(ref: str, hyp: str) -> list[tuple[str, str]]:
    """(word, heard) where the transcript has the word with one letter read the English way (is -> isz)."""
    heard = set(tokens(hyp))
    out = []
    for word in dict.fromkeys(tokens(ref)):
        if word in heard or len(word) < 2:
            continue
        hit = next((v for v in sorted(letter_variants(word)) if v in heard), None)
        if hit:
            out.append((word, hit))
    return out


def missing_lexicon(words: list[str], hyp: str) -> list[tuple[str, str]]:
    """Lexicon words not found in the transcript, paired with the closest heard word ('' if none)."""
    heard = tokens(hyp)
    joined = "".join(heard)
    out = []
    for word in words:
        if word in heard or word in joined:
            continue
        near = max(heard, key=lambda x: difflib.SequenceMatcher(None, word, x).ratio(), default="")
        out.append((word, near))
    return out


def flags_for(text: str, entries, hyp: str | None, hyp_hu: str | None = None) -> tuple[list[str], list[str]]:
    """``(lexicon words in the line, heard pairs)`` for one clip."""
    words = tts_lexicon.risky_words(text, entries)
    if not hyp:
        return words, []
    ref = " ".join(tokens(text))
    pairs = dict(missing_lexicon(words, hyp)) if words else {}
    cut = truncations(ref, hyp) + letter_confusions(ref, hyp)
    if hyp_hu:   # both ASRs must hear the same fault when the Hungarian ASR ran
        hu = set(truncations(ref, hyp_hu)) | set(letter_confusions(ref, hyp_hu))
        cut = [p for p in cut if p in hu or any(w == p[0] for w, _ in hu)]
    for word, heard in cut:
        pairs.setdefault(word, heard)
    return words, [f"{w}->{h}" if h else f"{w}->?" for w, h in pairs.items()]


def current_transcripts(state: Path) -> dict[str, str]:
    cur: dict[str, str] = {}
    for table in sorted((state / "tts_verify").glob("*.tsv")):
        for row in read_rows(table):
            cur[row["id"]] = row.get("hyp_text") or ""
    for select in sorted((state / "review" / "fix_work").glob("*.select.json")):
        for clip_id, item in json.loads(select.read_text(encoding="utf-8")).items():
            if item.get("best"):
                cur[clip_id] = item["best"].get("hyp") or ""
    return cur


def hu_transcripts(state: Path) -> dict[str, str]:
    out: dict[str, str] = {}
    for table in sorted((state / "pron_check").glob("*.tsv")):
        for row in read_rows(table):
            if row.get("hyp_hu"):
                out[row["id"]] = row["hyp_hu"]
    return out


def build(state: Path, lexicon: Path | None = None) -> list[tuple[str, str, str, str]]:
    entries = tts_lexicon.load(lexicon)
    cur, hu = current_transcripts(state), hu_transcripts(state)
    scan = {r["id"]: r for r in read_rows(state / "review" / "prescan.tsv")} if (state / "review" / "prescan.tsv").is_file() else {}
    for clip_id, r in scan.items():   # run.asr_prescan: both ASRs on the FINAL audio beat the older take transcripts
        cur[clip_id], hu[clip_id] = r.get("hyp_gen", ""), r.get("hyp_hu", "")
    rows = []
    for row in read_rows(state / "lines.tsv"):
        if row.get("rule") != "tts":
            continue
        clip_id = row_key(row)
        words, heard = flags_for(row.get("hungarian", ""), entries, cur.get(clip_id), hu.get(clip_id))
        sc = scan.get(clip_id, {})
        heard = (["DUPLÁZOTT?"] if sc.get("dup") == "1" else []) + (["ANGOLOS?"] if sc.get("english") == "1" else []) + heard
        if words or heard:
            rows.append((clip_id, row["speaker"], " ".join(words), " ".join(heard)))
    return sorted(rows)


def write(path: Path, rows) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    handle, name = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(handle, "w", encoding="utf-8", newline="") as stream:
            writer = csv.writer(stream, delimiter="\t", lineterminator="\n")
            writer.writerow(HEADER)
            writer.writerows(rows)
        os.replace(name, path)
    finally:
        if os.path.exists(name):
            os.unlink(name)


def main() -> int:
    state = Path(paths.STATE)
    rows = build(state)
    out = state / "review" / "word_flags.tsv"
    write(out, rows)
    by = collections.Counter(r[1] for r in rows)
    heard = collections.Counter(r[1] for r in rows if r[3])
    print(f"flagged clips: {len(rows)} (with ASR evidence: {sum(heard.values())}) -> {out}")
    for speaker in sorted(by):
        print(f"  {speaker:14s} {by[speaker]:5d}  heard {heard[speaker]:4d}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
