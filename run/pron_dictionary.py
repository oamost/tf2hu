"""The pronunciation dictionary of the translation (pipeline v3): every unique word with its Drama 3 risk and the evidence.

    python -m run.pron_dictionary   ->  mapping/pron_dictionary.tsv

Columns: word, lines (TTS lines using it), verdict (OK / RISK / SWAP), evidence, p_measured / takes / heard_as (V1 Drama 3 takes,
judged by Whisper), approved_swaps (mapping/pron_swaps.tsv, the only swaps the pipeline uses), model_guess (LLM guess of the sound,
unmeasured words only).  Evidence:
  MEASURED            >= 20 takes; P >= 0.70 OK, 0.45-0.70 RISK, < 0.45 SWAP
  SPELLING_ARTIFACT   measured low, but what was heard is the same SOUND written phonetically (tolja = tojja): treated as OK
  NAME                proper name / foreign word: Whisper cannot judge it, the measurement is unreliable
  NEIGHBOURS / MODEL  no reliable measurement: words with the same endings (measured) / an LLM judgement
Caveat: Whisper's language model repairs words (nier is written nyer), so MEASURED is optimistic for ny/gy/é words; the live run
measures again with a literal CTC listener (run.v3_swaps).
"""
from __future__ import annotations

import collections
import csv
import os
import re
from pathlib import Path

from common import paths
from common.hu_phon import phon_word
from run.tts_batch import is_speech_tts, read_rows

OUT = paths.ROOT / "mapping" / "pron_dictionary.tsv"
NAMES = {"merasmus", "merasmust", "merasmusnak", "merasmusé", "pauling", "póling", "redmond", "blutarch", "bombinomicon", "finnegan",
         "arkhimédész", "roy", "libby", "mann", "sumér", "joe", "siegfried", "szása", "jarate", "australium", "australiumot", "danke",
         "über", "übert", "nyet", "da", "schnell", "dieu", "deus", "mortisz", "celeris", "invokum", "crepitus", "fulmenus", "tremoro"}
HEADER = ["word", "lines", "verdict", "evidence", "p_measured", "takes", "heard_as", "approved_swaps", "model_guess"]


def verdict_of(p: float) -> str:
    return "OK" if p >= 0.70 else "RISK" if p >= 0.45 else "SWAP"


def build() -> int:
    rows = [r for r in read_rows(paths.STATE / "lines.tsv") if is_speech_tts(r) and r.get("id")]
    tag = re.compile(r"\[[^\]]*\]|</?[a-z_]+>")
    lines = collections.Counter()
    for r in rows:
        lines.update(set(re.findall(r"[a-záéíóöőúüű]+", tag.sub(" ", (r.get("tts_text") or "").lower()))))
    measured = {}
    for r in csv.DictReader((paths.STATE / "review" / "d3_pronunciation.tsv").open(encoding="utf-8"), delimiter="\t"):
        try:
            measured[r["word"]] = (float(r["p_correct"]), int(r["takes"] or 0), r["basis"], (r["mishearing"] or "").split()[:1])
        except ValueError:
            pass
    model = {}
    for f in sorted((paths.STATE / "review" / "pron_v3" / "out").glob("chunk_*.tsv")):
        for r in csv.DictReader(f.open(encoding="utf-8"), delimiter="\t"):
            model[r["word"]] = r
    swaps = collections.defaultdict(list)
    for r in csv.DictReader((paths.ROOT / "mapping" / "pron_swaps.tsv").open(encoding="utf-8"), delimiter="\t"):
        swaps[r["word"]].append(r["swap"] + (f" (not when: {r['unless']})" if r.get("unless") else ""))
    words = set(lines) | set(model)
    out = []
    for w in words:
        p, takes, basis, heard = measured.get(w, (None, 0, "", []))
        heard = heard[0] if heard else ""
        if len(heard) > 24 or re.search(r"(.)\1{5,}", heard):     # Whisper loop / hallucination: no information
            heard = ""
        m = model.get(w, {})
        if w in NAMES:
            verdict, evidence = (m.get("verdict") or "RISK"), "NAME"
        elif p is not None and basis == "measured" and takes >= 20:
            if verdict_of(p) != "OK" and heard and phon_word(heard) == phon_word(w):
                verdict, evidence = "OK", "SPELLING_ARTIFACT"
            else:
                verdict, evidence = verdict_of(p), "MEASURED"
        else:
            verdict = m.get("verdict") or "RISK"
            evidence = "NEIGHBOURS" if m.get("reason") == "NEIGH" else "MODEL"
        guess = "" if evidence in ("MEASURED", "SPELLING_ARTIFACT") else (m.get("predicted_sound") or "")
        out.append([w, lines[w], verdict, evidence, f"{p:.2f}" if p is not None else "", takes or "", heard, " || ".join(swaps.get(w, [])), guess])
    out.sort(key=lambda r: (-int(r[1]), r[0]))
    tmp = OUT.with_name(OUT.name + ".tmp")
    with tmp.open("w", encoding="utf-8", newline="") as fh:
        wr = csv.writer(fh, delimiter="\t", lineterminator="\n")
        wr.writerow(HEADER)
        wr.writerows(out)
    os.replace(tmp, OUT)
    return len(out)


if __name__ == "__main__":
    print(f"{build()} words -> {OUT}")
