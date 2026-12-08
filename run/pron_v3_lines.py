"""Pipeline v3 line review (phase 2): primary text + 3 alternative texts per line, risky words swapped.

Pure helpers here; ``run_speaker`` (Qwen driver) is added next to them.  A variant is valid only when it keeps every
tag (``[emotion]`` and ``<speaker>`` markers, in order) and stays within max(5 letters, 25 %) of the original's word letters.
"""
from __future__ import annotations

import re

TAG = re.compile(r"\[[^\]]*\]|</?[a-z_]+>")
WORD = re.compile(r"[a-záéíóöőúüű]+")
LENGTH_TOLERANCE = 0.25
LENGTH_SLACK = 5            # short lines: a swap may change up to 5 letters regardless of the percentage


def tags_of(text: str) -> list[str]:
    return TAG.findall(text)


def words_of(text: str) -> list[str]:
    return WORD.findall(TAG.sub(" ", text).lower())


def _letters(text: str) -> int:
    return sum(len(w) for w in words_of(text))


def valid_variant(original: str, variant: str, require_different: bool = False) -> tuple[bool, str]:
    """(ok, reason): tags kept in order, length within tolerance, non-empty, optionally different from the original."""
    if not variant.strip() or not words_of(variant):
        return False, "empty"
    if tags_of(variant) != tags_of(original):
        return False, "tags"
    base = max(1, _letters(original))
    if abs(_letters(variant) - base) > max(LENGTH_SLACK, LENGTH_TOLERANCE * base):
        return False, "length"
    if require_different and variant.strip() == original.strip():
        return False, "same"
    return True, ""


def risky_in(text: str, verdicts: dict[str, tuple[str, list[str]]]) -> dict[str, list[str]]:
    """The RISK / SWAP words of a line with their replacement candidates (OK words and unknown words are ignored)."""
    out: dict[str, list[str]] = {}
    for w in words_of(text):
        v = verdicts.get(w)
        if v and v[0] in ("RISK", "SWAP"):
            out[w] = list(v[1])
    return out


def parse_answer(text: str, ids: set[str]) -> dict[str, list[str]]:
    """Lines ``id|primary|alt1|alt2|alt3``; only complete rows of known ids are kept."""
    got = {}
    for ln in text.splitlines():
        p = [x.strip() for x in ln.split("|")]
        if len(p) == 5 and p[0] in ids and all(p[1:]):
            got[p[0]] = p[1:]
    return got


# ---------------------------------------------------------------- Qwen driver
SYSTEM = (
    "You review the Hungarian translation of Team Fortress 2 voice lines before text-to-speech (Fish Audio Drama 3, which mispronounces some Hungarian words). "
    "For every LINE you get the official English line (EN), the current Hungarian text with emotion tags (HU) and the risky words in it with safe replacement candidates (RISKY). "
    "Return the PRIMARY text: the HU text with every risky word replaced by the best candidate or a better synonym, adapted grammatically (suffixes, case) so the sentence is correct; "
    "the candidates come from a context-free tool: ignore one that is wrong in this sentence and use a better common Hungarian word; never change character names (Merasmus, Pauling, Redmond, Blutarch ...) and never use an English word as replacement; if there are no risky words keep HU unchanged. Then 3 ALTERNATIVE texts with different wording, the same meaning, humour and emotion, avoiding the risky words, about the same length. "
    "Keep EVERY tag ([emotion] and <speaker>) exactly as in HU and in the same order; never translate or drop tags. Keep the character's voice and jokes; numbers and names as in HU. "
    "Last field: OK if HU matches the meaning of EN, CHECK if the translation looks wrong (you still give your best texts). "
    "Answer ONLY one line per LINE: id|primary|alt1|alt2|alt3|OK or CHECK. No other text."
)


def build_prompt(rows: list[dict], verdicts: dict, english: dict[str, str]) -> str:
    out = []
    for r in rows:
        text = r.get("tts_text") or r.get("hungarian") or ""
        risky = risky_in(text, verdicts)
        rk = "; ".join(f"{w} -> " + " || ".join(s) if s else f"{w} -> (no candidate: find one)" for w, s in risky.items()) or "none"
        out.append(f"LINE {r['id']}\nEN: {english.get(r.get('path', ''), '') or '(unknown)'}\nHU: {text}\nRISKY: {rk}")
    return "\n".join(out) + "\nAnswer with exactly one line per LINE, in order."


def review_rows(rows: list[dict], verdicts: dict, english: dict[str, str], ask) -> dict[str, dict]:
    """id -> {text_a, alts (valid, distinct, <= 3), check}.  An unanswered line keeps its text and is flagged NOANSWER."""
    texts = {r["id"]: (r.get("tts_text") or r.get("hungarian") or "") for r in rows}
    got = parse_answer_checked(ask(build_prompt(rows, verdicts, english)), set(texts))
    result = {}
    for i, text in texts.items():
        g = got.get(i)
        if g is None:
            result[i] = {"text_a": text, "alts": [], "check": "NOANSWER"}
            continue
        primary = g[0] if valid_variant(text, g[0])[0] else text
        alts: list[str] = []
        for a in g[1:4]:
            if valid_variant(text, a, require_different=True)[0] and a not in alts and a != primary:
                alts.append(a)
        result[i] = {"text_a": primary, "alts": alts, "check": g[4].upper() if g[4].upper() in ("OK", "CHECK") else "CHECK"}
    return result


def parse_answer_checked(text: str, ids: set[str]) -> dict[str, list[str]]:
    """Lines ``id|primary|alt1|alt2|alt3|OK/CHECK`` -> {id: [primary, alt1, alt2, alt3, check]}."""
    got = {}
    for ln in text.splitlines():
        p = [x.strip() for x in ln.split("|")]
        if len(p) == 6 and p[0] in ids and all(p[1:]):
            got[p[0]] = p[1:]
    return got


# ---------------------------------------------------------------- per-speaker run (resumable)
import csv      # noqa: E402
import os       # noqa: E402
from pathlib import Path   # noqa: E402

HEADER = ["id", "text_a", "alt1", "alt2", "alt3", "check"]


def run_speaker(speaker: str, rows: list[dict], verdicts: dict, english: dict[str, str], ask, out_dir: Path, batch: int = 8) -> Path:
    """Review all rows of one speaker: ``out_dir/<speaker>.part`` grows batch by batch, ``<speaker>.tsv`` appears when complete."""
    final = Path(out_dir) / f"{speaker}.tsv"
    if final.is_file():
        return final
    part = final.with_suffix(".part")
    final.parent.mkdir(parents=True, exist_ok=True)
    done = set()
    if part.is_file():
        done = {ln.split("\t", 1)[0] for ln in part.read_text(encoding="utf-8").splitlines()[1:] if ln}
    else:
        part.write_text("\t".join(HEADER) + "\n", encoding="utf-8")
    todo = [r for r in rows if r["id"] not in done]
    for i in range(0, len(todo), batch):
        got = review_rows(todo[i:i + batch], verdicts, english, ask)
        with part.open("a", encoding="utf-8", newline="") as fh:
            w = csv.writer(fh, delimiter="\t", lineterminator="\n")
            for rid, g in got.items():
                alts = (g["alts"] + ["", "", ""])[:3]
                w.writerow([rid, g["text_a"], *alts, g["check"]])
    os.replace(part, final)
    return final


# ---------------------------------------------------------------- command line
def _ask_qwen(prompt: str) -> str:
    import json
    import urllib.request
    body = {"model": "qwen4-35b-a3b-q6kxl", "temperature": 0.3, "max_tokens": 8000, "reasoning_effort": "low",
            "messages": [{"role": "system", "content": SYSTEM}, {"role": "user", "content": prompt}]}
    req = urllib.request.Request("http://127.0.0.1:8080/v1/chat/completions", json.dumps(body).encode(), {"Content-Type": "application/json"})
    return json.load(urllib.request.urlopen(req, timeout=3000))["choices"][0]["message"]["content"]


def _english(state: Path) -> dict[str, str]:
    out: dict[str, str] = {}
    for name in ("english.tsv", "tf2_phonemes_en.tsv"):          # the official text (second) overrides the Whisper transcript
        f = state / name
        if f.is_file():
            for r in csv.DictReader(f.open(encoding="utf-8"), delimiter="\t"):
                if r.get("path") and (r.get("english") or "").strip():
                    out[r["path"]] = r["english"].strip()
    return out


def main(argv=None) -> int:
    import argparse
    import sys
    import time
    from common import paths
    from run import pron_v3_words
    from run.tts_batch import is_speech_tts, read_rows
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--speaker", default=None, help="one speaker (default: all, busiest first)")
    ap.add_argument("--wait-words", action="store_true", help="wait until every word chunk has an output, merge them, then start")
    args = ap.parse_args(argv)
    if args.wait_words:
        while True:
            done, total = pron_v3_words.progress()
            if total and done == total:
                break
            time.sleep(120)
        pron_v3_words.merge()
    verdicts = pron_v3_words.verdicts()
    english = _english(paths.STATE)
    rows = [r for r in read_rows(paths.STATE / "lines.tsv") if is_speech_tts(r) and r.get("id")]
    by: dict[str, list[dict]] = {}
    for r in rows:
        by.setdefault(r["speaker"], []).append(r)
    out_dir = paths.STATE / "review" / "pron_v3" / "lines"
    for sp in sorted(by, key=lambda s: (-len(by[s]), s)):
        if args.speaker and sp != args.speaker:
            continue
        run_speaker(sp, sorted(by[sp], key=lambda r: r["id"]), verdicts, english, _ask_qwen, out_dir)
        print(f"{sp}: {len(by[sp])} lines reviewed", flush=True)
    done = all((out_dir / f"{sp}.tsv").is_file() for sp in by)
    if done:
        marker = paths.STATE / "v3" / "text_lines.done"
        marker.parent.mkdir(parents=True, exist_ok=True)
        marker.write_text(f"{len(rows)} lines\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    import sys
    sys.exit(main())
