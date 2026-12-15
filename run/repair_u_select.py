"""Uniqueness / word-tic round (U1): which accepted Hungarian clips get a NEW text (owner rules 2026-12-15, docs/UNIQUENESS-PLAN.md).

    python -m run.repair_u_select            # selection report only
    python -m run.repair_u_select --write    # dossier ($STATE/repair/u1/dossier) + authoring batches (agent/repair/u1/batches)

Two reasons (a clip can have both):
  dup  the accepted text equals the text of another accepted clip of the SAME speaker (words only); the first id of a group keeps its text,
       every other clip of the group needs a new one;
  tic  the text contains a cross-speaker word tic (tökfej, átkozott, féreg, gyáva, pokolba, haver, hülye, fenébe) that the speaker does not
       "own", or the word is over its cast-wide cap.  Role names / address terms (doktor, fiúk, szépség, gépágyús ...) are not tics.
Nothing is changed here: finals stay locked.  The new texts are authored like R1 (translation/repair_u1/*.tsv) and rendered later by the repair
chain as round ``u1``; a locked clip is unfinalized only on the owner's explicit word.
"""

from __future__ import annotations

import argparse
import collections
import json

from run import accepted_audit

# stem -> (speakers that own the word, cast-wide cap for the non-owners' lines)
TICS: dict[str, tuple[set[str], int]] = {
    "tökfej": ({"sniper"}, 0),
    "átkoz": ({"soldier", "sniper"}, 0),
    "féreg": ({"soldier"}, 0),
    "gyáv": ({"heavy"}, 0),
    "pokolba": ({"blutarch", "redmond", "mann_brothers"}, 0),
    "haver": ({"sniper"}, 0),
    "hüly": (set(), 12),
    "fenébe": (set(), 12),
}


def tic_keys(text: str) -> set[str]:
    out = set()
    for w in accepted_audit.norm(text).split():
        for stem in TICS:
            if w.startswith(stem):
                out.add(stem)
    return out


def select(rows: list[dict]) -> dict[str, dict]:
    """{clip id: {"speaker", "reasons": [...]}} for the accepted clips that need a new text."""
    chosen: dict[str, dict] = {}

    def add(row: dict, reason: str) -> None:
        chosen.setdefault(row["id"], {"speaker": row["speaker"], "reasons": []})["reasons"].append(reason)

    for _speaker, groups in accepted_audit.duplicates(rows).items():
        for group in groups:
            for r in sorted(group, key=lambda r: r["id"])[1:]:
                add(r, "dup")
    used: collections.Counter = collections.Counter()
    for r in sorted(rows, key=lambda r: r["id"]):
        for stem in sorted(tic_keys(r["text"])):
            owners, cap = TICS[stem]
            if r["speaker"] in owners:
                continue
            if used[stem] < cap:                 # the first ``cap`` non-owner lines may keep the word
                used[stem] += 1
                continue
            add(r, f"tic:{stem}")
    return chosen


def main(argv=None) -> int:
    import sqlite3
    from common import paths
    from run import repair_batches, repair_dossier
    from run.finalize_v3 import chosen_label, resolve
    from run.tts_batch import read_rows, row_key
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--write", action="store_true")
    args = ap.parse_args(argv)
    installed, _ = resolve(paths.DATA / "v3")
    rows = accepted_audit.accepted_texts(paths.STATE / "review" / "review.db", paths.STATE / "review" / "candidates.json", installed)
    chosen = select(rows)
    by_sp = collections.Counter(v["speaker"] for v in chosen.values())
    by_reason = collections.Counter(r.split(":")[0] for v in chosen.values() for r in v["reasons"])
    print(f"{len(chosen)} accepted clips need a new text ({dict(by_reason)}); per speaker: {dict(sorted(by_sp.items(), key=lambda kv: -kv[1]))}")
    if not args.write:
        return 0
    db = sqlite3.connect(f"file:{paths.STATE / 'review' / 'review.db'}?mode=ro", uri=True)
    verdicts = {r[0]: r[1] for r in db.execute("SELECT clip_id, tags FROM verdicts")}
    lines = {row_key(r): r for r in read_rows(paths.STATE / "lines.tsv") if row_key(r)}
    ids = sorted(i for i in chosen if i in lines)
    status = {cid: "final" for cid in lines}
    english = {**repair_dossier._tsv(paths.STATE / "english.tsv", "path", "english"),
               **{p: e for p, e in repair_dossier._tsv(paths.STATE / "tf2_phonemes_en.tsv", "path", "english").items() if e}}
    cands = json.loads((paths.STATE / "review" / "candidates.json").read_text(encoding="utf-8"))
    taken = {cid: chosen_label(cid, verdicts.get(cid, "[]"), installed) or "" for cid in ids}
    notes = {cid: "U1: " + ", ".join(chosen[cid]["reasons"]) for cid in ids}
    out = paths.STATE / "repair" / "u1" / "dossier"
    asr = repair_dossier._tsv(paths.STATE / "english.tsv", "path", "english")
    cues = repair_dossier._tsv(paths.STATE / "review" / "emotion_cues.tsv", "id")
    files = repair_dossier.write(repair_dossier.build(ids, lines, cands, english, cues, status, taken, notes, None, None, asr), out)
    batches = paths.ROOT / "agent" / "repair" / "u1" / "batches"
    batches.mkdir(parents=True, exist_ok=True)
    n = 0
    for speaker, recs in repair_batches._dossier(out).items():
        for k, bid in enumerate(repair_batches.make_batches(recs)):
            (batches / f"{speaker}.{k:02d}.txt").write_text("\n".join(bid) + "\n", encoding="utf-8")
            n += 1
    print(f"dossier: {len(files)} files in {out}; {n} authoring batches in {batches}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
