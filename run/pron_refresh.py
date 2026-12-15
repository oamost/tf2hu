"""Refresh mapping/pron_dictionary.tsv from the pronunciation measured on ALL our own takes (goal 10, after the R1 repair run).

The dictionary was built from the first review's takes plus LLM guesses (``nyomás`` is still ``OK / MODEL`` although Drama 3 missed it in
1 046 of 1 890 takes).  Since then every v3 take (15 per line) and every R1 take (22 per line) was transcribed by the literal CTC listener
(gate ``hyp``), so the real rates are known.  The R1 run replaces the dashboard entries of the repaired clips; their OLD takes survive in
``rollback.json`` and are counted too, so nothing measured is lost.

    python -m run.pron_refresh            # dry run: the report only
    python -m run.pron_refresh --apply    # writes the dictionary (a .bak copy is kept next to it)

Rules (the same thresholds as run.pron_dictionary): a word with >= ``MIN_TAKES`` takes gets ``p_measured`` = heard / takes, evidence
``MEASURED_V3`` and the verdict OK (p >= 0.70) / RISK (0.45-0.70) / SWAP (< 0.45).  Names (evidence NAME) and spelling artifacts
(SPELLING_ARTIFACT: heard as the same sound written differently) are left alone: the recognizer cannot judge them.  A set-aside take
(no audio file: the repeated-sentence guard) is not counted.  ``approved_swaps``, ``heard_as`` and ``model_guess`` are kept.
"""

from __future__ import annotations

import argparse
import csv
import json
import os
import shutil
from pathlib import Path

MIN_TAKES = 20
KEEP_EVIDENCE = {"NAME", "SPELLING_ARTIFACT"}


def verdict_of(p: float) -> str:
    return "OK" if p >= 0.70 else "RISK" if p >= 0.45 else "SWAP"


def all_takes(cands: dict, rollback: dict) -> dict:
    """Candidate entries plus the old (pre-repair) entries recorded in rollback.json, in one dict (old ones under ``<id>#old``)."""
    merged = {cid: {**e, "takes": [t for t in e.get("takes", []) if t.get("wav") and os.path.isfile(t["wav"])]} for cid, e in cands.items()}
    for cid, rec in rollback.items():
        old = rec.get("entry") if isinstance(rec, dict) else None
        if old and old.get("takes"):
            merged[f"{cid}#old"] = {**old, "takes": [t for t in old["takes"] if t.get("wav") and os.path.isfile(t["wav"])]}
    return merged


def stats(cands: dict) -> dict[str, tuple[int, int]]:
    """{word: (takes that contain it, takes whose transcript contains it)}.  Lenient on purpose: the recognizer often splits a compound
    ("autó baleset") or glues words together, so a word also counts as heard when it is found in the transcript without its spaces."""
    from run import repair_format as rf
    out: dict[str, list[int]] = {}
    for ce in cands.values():
        for t in ce.get("takes", []):
            hyp = t.get("hyp")
            if hyp is None:
                continue
            heard = set(rf.norm(hyp).split())
            glued = rf.norm(hyp).replace(" ", "")
            for w in dict.fromkeys(rf.norm(t.get("text", "")).split()):
                rec = out.setdefault(w, [0, 0])
                rec[0] += 1
                rec[1] += 1 if (w in heard or (len(w) >= 6 and w in glued)) else 0
    return {w: (a, b) for w, (a, b) in out.items()}


def measure(cands: dict, rollback: dict) -> dict[str, tuple[int, int]]:
    return stats(all_takes(cands, rollback))


def refresh(rows: list[dict], st: dict[str, tuple[int, int]], min_takes: int = MIN_TAKES) -> tuple[list[dict], list[dict]]:
    """(new dictionary rows, changes): only the verdict-relevant columns of a measurable word are rewritten."""
    out, changes = [], []
    for r in rows:
        w = r["word"]
        n, h = st.get(w, (0, 0))
        if r.get("evidence") in KEEP_EVIDENCE or n < min_takes:
            out.append(r)
            continue
        p = h / n
        new = {**r, "p_measured": f"{p:.2f}", "takes": str(n), "evidence": "MEASURED_V3", "verdict": verdict_of(p)}
        if (new["verdict"], new["evidence"]) != (r["verdict"], r["evidence"]) or abs(p - float(r.get("p_measured") or 0)) >= 0.15:
            changes.append({"word": w, "from": f"{r['verdict']} {r.get('evidence')} {r.get('p_measured') or '-'}", "to": f"{new['verdict']} {p:.2f} ({h}/{n})"})
        out.append(new)
    return out, changes


def read_dictionary(path: Path) -> tuple[list[str], list[dict]]:
    with Path(path).open(encoding="utf-8", newline="") as fh:
        rd = csv.DictReader(fh, delimiter="\t")
        return list(rd.fieldnames or []), list(rd)


def write_dictionary(path: Path, header: list[str], rows: list[dict]) -> None:
    tmp = Path(path).with_name(Path(path).name + ".tmp")
    with tmp.open("w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=header, delimiter="\t", lineterminator="\n")
        w.writeheader()
        w.writerows(rows)
    os.replace(tmp, path)


def main(argv=None) -> int:
    from common import paths
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--apply", action="store_true")
    args = ap.parse_args(argv)
    cands = json.loads((paths.STATE / "review" / "candidates.json").read_text(encoding="utf-8"))
    rb_file = paths.STATE / "repair" / "r1" / "rollback.json"
    rollback = json.loads(rb_file.read_text(encoding="utf-8")) if rb_file.is_file() else {}
    st = measure(cands, rollback)
    dict_file = paths.ROOT / "mapping" / "pron_dictionary.tsv"
    header, rows = read_dictionary(dict_file)
    new_rows, changes = refresh(rows, st)
    flips = [c for c in changes if c["from"].split()[0] != c["to"].split()[0]]
    print(f"{len(st)} measured words from {sum(n for n, _ in st.values())} occurrences; {len(changes)} dictionary rows change, {len(flips)} change their verdict")
    for c in sorted(flips, key=lambda c: c["word"])[:60]:
        print(f"  {c['word']:18s} {c['from']:28s} -> {c['to']}")
    if args.apply:
        shutil.copy2(dict_file, dict_file.with_name(dict_file.name + ".bak"))
        write_dictionary(dict_file, header, new_rows)
        print(f"written {dict_file} (backup: {dict_file.name}.bak)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
