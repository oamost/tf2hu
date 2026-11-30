"""Rule-based part of the line review (owner 2026-11-30): proposals for ``run.emotion_tags apply``.

Wording (D3-safe replacements chosen from ``state/review/d3_pronunciation.tsv``, P(right) in brackets):
  szanitéc (1 %) -> doki (owner's proven fix), lealáztalak (9 %) -> elvertelek (81 %), francba (35 %) -> a fenébe (75 %),
  rohadt (56 %, ending cut) -> átkozott (96 %), "Gyerünk!" battle cry (45 %) -> "Nyomás!" (96 %),
  "harminc másodperc" (30 %) -> "fél perc" (91 %).
Tags (measured from the original, ``state/review/emotion_cues.tsv``):
  the original shouts / peaks ("EN kiabál") but no delivery tag -> add [shouting];
  the Hungarian take is flatter ("HU laposabb"), the line is an exclamation and has no delivery tag -> add [emphasis].
Lines already proposed by hand (``proposals/manual_*.tsv``) are skipped.

    python -m run.line_rules   ->  state/review/emotion/proposals/rules.tsv
"""
from __future__ import annotations

import csv
import re
from pathlib import Path

from common import paths
from run.emotion_tags import MAX_TAGS, ROOT, plain
from run.tts_batch import read_rows

DELIVERY = {"shouting", "screaming", "whispering", "laughing", "chuckling", "laughs", "groaning", "gasping", "panting",
            "sobbing", "sighing", "sighs", "singing", "emphasis"}
# exact word forms (lower case) -> replacement; the first letter's case is kept
WORDS = {
    "szanitéc": "doki", "szanitécet": "dokit", "szanitécnek": "dokinak", "szanitécre": "dokira", "szanitéccel": "dokival",
    "szanitécem": "dokim", "szanitécek": "dokik", "szanitécünk": "dokink", "szanitécért": "dokiért", "szanitécként": "dokiként",
    "szanitécen": "dokin", "szanitécból": "dokiból", "szanitécot": "dokit",
    "lealáztalak": "elvertelek", "lealáztam": "elvertem",
    "rohadt": "átkozott", "rohadtak": "átkozottak", "rohadtul": "átkozottul",
}
PHRASES = [
    (re.compile(r"\b([Aa]) francba\b"), lambda m: f"{m.group(1)} fenébe"),
    (re.compile(r"\bFrancba\b"), lambda m: "A fenébe"),
    (re.compile(r"\bfrancba\b"), lambda m: "a fenébe"),
    (re.compile(r"\b([Hh])arminc másodperc"), lambda m: ("F" if m.group(1) == "H" else "f") + "él perc"),
    (re.compile(r"(^\s*|[.!?]\s+|\bNa,?\s+)Gyerünk(?=[!,])"), lambda m: f"{m.group(1)}Nyomás"),
    (re.compile(r"\b([Aa]) (átkozott|elvert)"), lambda m: f"{m.group(1)}z {m.group(2)}"),   # a -> az before a vowel
]
WORD = re.compile(r"[A-Za-zÁÉÍÓÖŐÚÜŰáéíóöőúüű]+")


def reword(text: str) -> str:
    """Apply the D3-safe replacements to a line (tags inside ``[...]`` untouched)."""
    def swap(m: re.Match) -> str:
        w = m.group(0)
        new = WORDS.get(w.lower())
        if new is None:
            return w
        return new[0].upper() + new[1:] if w[0].isupper() else new
    parts = re.split(r"(\[[^\]]*\])", text or "")
    out = []
    for part in parts:
        if part.startswith("["):
            out.append(part)
            continue
        part = WORD.sub(swap, part)
        for pattern, repl in PHRASES:
            part = pattern.sub(repl, part)
        out.append(part)
    return "".join(out)


def retag(tts: str, cue: str, hungarian: str) -> str:
    """Add [shouting] / [emphasis] to the FIRST tag group when the measurements say so."""
    m = re.match(r"^\s*((?:\[[^\]]+\]\s*)+)", tts or "")
    if not m:
        return tts
    tags = re.findall(r"\[([^\]]+)\]", m.group(1))
    low = {t.lower() for t in tags}
    every = {t.lower() for t in re.findall(r"\[([^\]]+)\]", tts)}
    add = None
    if "EN kiabál" in cue and not (every & DELIVERY):
        add = "shouting"
    elif "HU laposabb" in cue and "!" in hungarian and not (every & DELIVERY):
        add = "emphasis"
    if not add or add in low:
        return tts
    if len(tags) >= MAX_TAGS:
        tags = tags[:MAX_TAGS - 1]
    head = "".join(f"[{t}]" for t in tags + [add])
    return head + " " + tts[m.end():].lstrip()


LAUGH = re.compile(r"^(?:(?:h[aáeéoó]+|hihi|hehe|ha)[\s,-]*)+[!.?…]*$", re.I)
PAIN = re.compile(r"^(?:(?:á+h*|aj+|jaj+|uh+|au+|ú+h*|óh+|argh|grr+)[\s,-]*)+[!.?…]*$", re.I)


def segment_tags(tts: str) -> str:
    """Inline tags where a line switches between laughing / pain sounds and speech (the emotion changes mid-line):
    "[proud] Ha ha ha! Mi erősek!" -> "[proud][laughing] Ha ha ha! [proud] Mi erősek!"."""
    m = re.match(r"^\s*((?:\[[^\]]+\]\s*)+)(.*)$", tts or "", re.S)
    if not m or "[" in m.group(2):
        return tts                      # no head, or the line already has inline tags (hand-made): keep
    head = re.findall(r"\[([^\]]+)\]", m.group(1))
    body = m.group(2).strip()
    parts = [p for p in re.split(r"(?<=[!.?…])\s+", body) if p]
    if len(parts) < 2:
        return tts
    kinds = ["laugh" if LAUGH.match(p) else "pain" if PAIN.match(p) else "speech" for p in parts]
    if "speech" not in kinds or kinds.count("speech") == len(kinds):
        return tts
    emo = [t for t in head if t.lower() not in DELIVERY] or head[:1]
    out, prev = [], None
    for part, kind in zip(parts, kinds):
        if kind == "laugh":
            group = (emo[:1] + ["laughing"]) if prev is None else ["laughing"]
        elif kind == "pain":
            group = ["groaning"]
        else:
            group = head if prev is None else emo[:2]
        if kind != prev:
            out.append("".join(f"[{t}]" for t in list(dict.fromkeys(group))[:MAX_TAGS]))
        out.append(part)
        prev = kind
    return " ".join(out)


def main() -> int:
    manual = set()
    for f in (ROOT / "proposals").glob("manual_*.tsv"):
        manual |= {r["id"] for r in read_rows(f)}
    rows, n_words, n_tags = [], 0, 0
    for chunk in sorted((ROOT / "chunks").glob("*.tsv")):
        for r in read_rows(chunk):
            if r["id"] in manual:
                continue
            tts = r["tts_text"]
            new_tts = segment_tags(retag(reword(tts), r.get("cue", ""), r["hungarian"]))
            if new_tts == tts:
                continue
            new_hu = reword(r["hungarian"])
            reasons = []
            if new_hu != r["hungarian"]:
                reasons.append("D3-safe wording"); n_words += 1
            if re.findall(r"\[[^\]]+\]", new_tts) != re.findall(r"\[[^\]]+\]", reword(tts)) or new_tts.count("[") != tts.count("["):
                reasons.append("tags from the original's delivery"); n_tags += 1
            rows.append((r["id"], new_tts, new_hu if new_hu != r["hungarian"] else "", "; ".join(reasons) or "rule"))
    out = ROOT / "proposals"
    out.mkdir(parents=True, exist_ok=True)
    with (out / "rules.tsv").open("w", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh, delimiter="\t", lineterminator="\n")
        w.writerow(("id", "new_tts_text", "new_hungarian", "reason"))
        w.writerows(rows)
    print(f"rule proposals: {len(rows)} (wording {n_words}, tags {n_tags}) -> {out / 'rules.tsv'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
