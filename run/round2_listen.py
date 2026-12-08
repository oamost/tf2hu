"""Listen to finished round-2 clips: N random clips per speaker, each as original EN, then the A, B and C takes.

Reads ``state/review/candidates.json`` (written by ``run.apply_review``) and plays the mastered candidate WAVs
(``out/preview/candidates/{0,1,2}/...``) with ffplay.  Only clips of round 31 (the round-2 regeneration) are used.
Read-only: nothing is written, the GPU queue is not touched.

    python -m run.round2_listen                       # 5 clips x (EN + A + B + C) for every speaker that has round-2 clips
    python -m run.round2_listen --speaker heavy -n 8
    python -m run.round2_listen --print-only          # list what would be played
    python -m run.round2_listen --no-en --pause       # skip the English original, wait for Enter after every clip
"""

from __future__ import annotations

import argparse
import csv
import json
import random
import subprocess
import sys

from common import paths

ROUND2 = 31


def pick_clips(candidates: dict, per_speaker: int, rng: random.Random, only: str | None = None,
               round_no: int = ROUND2) -> dict[str, list[str]]:
    """``{speaker: [clip id, ...]}``: up to ``per_speaker`` random clips of that round that have takes."""
    pool: dict[str, list[str]] = {}
    for cid, rec in candidates.items():
        if rec.get("round") != round_no or not rec.get("takes"):
            continue
        if only and rec.get("speaker") != only:
            continue
        pool.setdefault(rec["speaker"], []).append(cid)
    return {sp: rng.sample(sorted(ids), min(per_speaker, len(ids))) for sp, ids in sorted(pool.items())}


def load_lines() -> dict[str, dict]:
    with open(paths.STATE / "lines.tsv", encoding="utf-8", newline="") as fh:
        return {r["id"]: r for r in csv.DictReader(fh, delimiter="\t") if r.get("id")}


def play(path, dry: bool) -> None:
    if dry:
        return
    subprocess.run(["ffplay", "-nodisp", "-autoexit", "-loglevel", "quiet", str(path)], check=False)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("-n", "--per-speaker", type=int, default=5, help="clips per speaker (default 5)")
    ap.add_argument("--speaker", help="only this speaker")
    ap.add_argument("--seed", type=int, help="fixed random seed (default: different every run)")
    ap.add_argument("--no-en", action="store_true", help="do not play the English original first")
    ap.add_argument("--pause", action="store_true", help="wait for Enter after every clip")
    ap.add_argument("--print-only", action="store_true", help="only list, play nothing")
    args = ap.parse_args(argv)

    with open(paths.STATE / "review" / "candidates.json", encoding="utf-8") as fh:
        cands = json.load(fh)
    chosen = pick_clips(cands, args.per_speaker, random.Random(args.seed), args.speaker)
    if not chosen:
        print("no round-2 clips found", file=sys.stderr)
        return 1
    lines = load_lines()
    for speaker, ids in chosen.items():
        print(f"\n=== {speaker}: {len(ids)} clips ===")
        for cid in ids:
            rec, row = cands[cid], lines.get(cid, {})
            print(f"\n{cid}  (installed: {rec.get('installed')})  {row.get('tts_text', '')[:160]}")
            if not args.no_en and row.get("path"):
                print("  EN original")
                play(paths.INPUT / row["path"], args.print_only)
            for take in rec["takes"]:
                print(f"  {take['label']}  wer={take.get('wer')}  hyp={take.get('hyp')!r}  {take['wav']}")
                play(take["wav"], args.print_only)
            if args.pause and not args.print_only:
                input("  [Enter = next clip] ")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
