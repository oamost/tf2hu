"""Drive the local Qwen server over the pron_v3 word chunks (pipeline v3, phase 1): one verdict per unique word.

    python -m run.pron_v3_qwen [--first N] [--last M]   (chunks are taken front first; a chunk whose out file exists is skipped)

Input  state/review/pron_v3/in/chunk_NNN.tsv  (run.pron_v3_chunks), output state/review/pron_v3/out/chunk_NNN.tsv with
header id, word, predicted_sound, verdict (OK|RISK|SWAP), reason, swaps (a||b||c), note.
Measured evidence rules the verdict (P >= 0.70 OK, 0.45-0.70 RISK, < 0.45 SWAP); the model judges the rest from the
measured neighbours (calibrated on a blind set of 285 measured words: HIGH 100 % precise, MEDIUM+HIGH recall 82 %).
Resumable: every chunk is written atomically when complete; failed words are retried alone, then marked RISK/NOANSWER.
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import sys
import time
import urllib.request

from common import paths

IN = paths.STATE / "review" / "pron_v3" / "in"
OUT = paths.STATE / "review" / "pron_v3" / "out"
URL = "http://127.0.0.1:8080/v1/chat/completions"
HEADER = ["id", "word", "predicted_sound", "verdict", "reason", "swaps", "note"]
SYSTEM = (
    "You are an expert in Hungarian phonetics and in how Fish Audio Drama 3 (an English-dominant multilingual TTS) mispronounces Hungarian words, "
    "working on a Team Fortress 2 Hungarian dub (swear words, interjections, names and invented words are normal; judge only the pronunciation risk). "
    "For every TARGET you get its most similar words with MEASURED results: P = share of takes in which Drama 3 said the word correctly, 'heard' = what it said instead. "
    "Same endings/beginnings with low P mean the target is risky too. Mechanisms: LOAN (loanword/name read English-like), VOWELLEN (long vowel shortened), GEMINATE, "
    "FINALDEVOICE (final d/j/c/ny/gy/b/g changed or lost), DIGRAPH (cs dzs gy ny ty ly zs sz), COMPOUND (syllable dropped), INTERJ, SUFFIX (several suffixes), NONE. "
    "About 1 word in 15 is really bad: plain short common words are LOW. HIGH only with measured evidence or a concrete mechanism. "
    "If the target has MEASURED P (shown as 'own P=') below 0.70, treat it as risky. "
    "For HIGH and MEDIUM give up to 3 replacements of the SAME word form (same case/suffix, same meaning): a synonym, an in-game nickname, or a respelling you are sure the TTS says right; "
    "never replace official TF2 class/item names unless own P < 0.45, and then only with an in-game Hungarian nickname (for example the Heavy is called nehézfiú), never an English word; "
    "character and place names (Merasmus, Pauling, Redmond, Blutarch, Mann, Administrator ...) get NO replacement: leave the replacement field empty. "
    "A replacement must be a real, common Hungarian word or phrase of the same part of speech that a native speaker would say in the same sentence; if you have no good one leave the field empty. "
    "Answer ONLY one line per target, in order: word|predicted_sound|HIGH or MEDIUM or LOW|CODE|replacement1||replacement2||replacement3 (replacements empty for LOW). No other text."
)


def ask(rows: list[dict]) -> str:
    lines = []
    for r in rows:
        own = f" own P={float(r['p_measured']):.2f} ({r['takes']} takes)" if r["p_measured"] not in ("", "-") else ""
        lines.append(f"TARGET {r['word']}{own}\n  neighbours: {r['neighbours']}")
    body = {"model": "qwen4-35b-a3b-q6kxl", "temperature": 0, "max_tokens": 6000, "reasoning_effort": "low",
            "messages": [{"role": "system", "content": SYSTEM},
                         {"role": "user", "content": "\n".join(lines) + "\nAnswer with exactly one line per target, in order."}]}
    req = urllib.request.Request(URL, json.dumps(body).encode(), {"Content-Type": "application/json"})
    return json.load(urllib.request.urlopen(req, timeout=3000))["choices"][0]["message"]["content"]


def parse(text: str, words: set[str]) -> dict[str, list[str]]:
    got = {}
    for ln in text.splitlines():
        p = [x.strip() for x in ln.strip().lstrip("-*0123456789. ").split("|")]
        if len(p) >= 4 and p[0] in words and p[2].upper() in ("HIGH", "MEDIUM", "LOW"):
            got[p[0]] = p
    return got


def verdict(row: dict, risk: str) -> str:
    if row["p_measured"] not in ("", "-"):
        p = float(row["p_measured"])
        return "OK" if p >= 0.70 else "RISK" if p >= 0.45 else "SWAP"
    return {"HIGH": "SWAP", "MEDIUM": "RISK", "LOW": "OK"}[risk]


def answer_rows(rows: list[dict]) -> dict[str, list[str]]:
    words = {r["word"] for r in rows}
    got = parse(ask(rows), words)
    for r in rows:                                  # a missing word is retried alone once
        if r["word"] not in got:
            try:
                got.update(parse(ask([r]), {r["word"]}))
            except Exception as exc:                # noqa: BLE001 - one bad word must not stop the chunk
                print(f"  retry {r['word']}: {exc}", flush=True)
    return got


def run_chunk(path) -> None:
    out = OUT / path.name
    rows = list(csv.DictReader(path.open(encoding="utf-8"), delimiter="\t"))
    result = []
    measured_ok = {r["id"] for r in rows if r["p_measured"] not in ("", "-") and float(r["p_measured"]) >= 0.70}
    for r in rows:                                   # reliably measured and said right: the measurement is the verdict, no model call
        if r["id"] in measured_ok:
            result.append([r["id"], r["word"], "", "OK", "MEASURED", "", ""])
    todo = [r for r in rows if r["id"] not in measured_ok]
    for i in range(0, len(todo), 10):
        batch = todo[i:i + 10]
        got = answer_rows(batch)
        for r in batch:
            g = got.get(r["word"])
            if g is None:
                v = verdict(r, "MEDIUM")
                result.append([r["id"], r["word"], "", "RISK" if v == "OK" else v, "NOANSWER", "", "model gave no answer"])
                continue
            v = verdict(r, g[2].upper())
            swaps = g[4] if len(g) > 4 and v != "OK" else ""
            reason = "MEASURED" if r["p_measured"] not in ("", "-") else g[3]
            result.append([r["id"], r["word"], g[1], v, reason, swaps, ""])
    result.sort(key=lambda row: row[0])
    tmp = out.with_name(out.name + ".tmp")
    with tmp.open("w", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh, delimiter="\t", lineterminator="\n")
        w.writerow(HEADER)
        w.writerows(result)
    os.replace(tmp, out)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--first", type=int, default=0)
    ap.add_argument("--last", type=int, default=10_000)
    a = ap.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    for path in sorted(IN.glob("chunk_*.tsv")):
        n = int(path.stem.split("_")[1])
        if not a.first <= n <= a.last or (OUT / path.name).exists():
            continue
        t0 = time.time()
        run_chunk(path)
        print(f"{path.name} done in {time.time() - t0:.0f}s", flush=True)


if __name__ == "__main__":
    sys.exit(main())
