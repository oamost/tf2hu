"""Play random RVC-converted clips next to their originals (read-only; safe while the conversion runs).

    python -m run.rvc_preview                       # 15 random clips of EVERY finished speaker
    python -m run.rvc_preview -n 15 --speaker heavy --seed 3
    python -m run.rvc_preview --good-only           # only clips whose RVC gate verdict is ok
    python -m run.rvc_preview --bad-only            # only clips the gate rejected (see what "bad" sounds like)
    python -m run.rvc_preview --no-tts              # skip the pre-RVC Hungarian take
    python -m run.rvc_preview --print-only          # list the picks, do not play

Per clip: prints id, texts, gate verdict + reasons, then plays: original (English) -> Hungarian TTS (before RVC)
-> RVC result.  A speaker counts as finished when its rows are in ``state/rvc_prosody/<speaker>.tsv`` (the gate ran).
``q`` in ffplay skips the file that is playing; Ctrl-C stops the preview.
"""

from __future__ import annotations

import argparse
import csv
import random
import subprocess
import sys
from pathlib import Path

import paths
from run.tts_batch import is_speech_tts, output_path, read_rows


def gate_rows(speaker: str) -> list[dict]:
    table = paths.STATE / "rvc_prosody" / f"{speaker}.tsv"
    if not table.is_file():
        return []
    with table.open(encoding="utf-8", newline="") as fh:
        return list(csv.DictReader(fh, delimiter="\t"))


def play(path: Path) -> None:
    subprocess.run(["ffplay", "-nodisp", "-autoexit", "-loglevel", "error", str(path)],
                   stdin=subprocess.DEVNULL, check=False)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("-n", type=int, default=15, help="clips per speaker (default 15)")
    parser.add_argument("--speaker", default=None, help="only this speaker")
    parser.add_argument("--seed", type=int, default=None, help="reproducible pick")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--good-only", action="store_true", help="only gate verdict ok")
    group.add_argument("--bad-only", action="store_true", help="only gate verdict not ok")
    parser.add_argument("--no-tts", action="store_true", help="do not play the pre-RVC Hungarian take")
    parser.add_argument("--print-only", action="store_true", help="list, do not play")
    args = parser.parse_args(argv)

    lines = {r["id"]: r for r in read_rows(paths.STATE / "lines.tsv")}
    speakers = sorted(p.stem for p in (paths.STATE / "rvc_prosody").glob("*.tsv") if not p.stem.endswith(".asr")) if (paths.STATE / "rvc_prosody").is_dir() else []
    if args.speaker:
        speakers = [s for s in speakers if s == args.speaker]
    rng = random.Random(args.seed)
    picks: list[tuple[str, dict, dict]] = []
    for speaker in speakers:
        pool = [r for r in gate_rows(speaker) if r["id"] in lines and Path(r["path"]).is_file()]
        if args.good_only:
            pool = [r for r in pool if r["verdict"] == "ok"]
        elif args.bad_only:
            pool = [r for r in pool if r["verdict"] != "ok"]
        picks += [(speaker, g, lines[g["id"]]) for g in rng.sample(pool, min(args.n, len(pool)))]
    if not picks:
        print("no converted + gated clips yet (a speaker appears here after its gate step finished)", file=sys.stderr)
        return 1
    print(f"finished speakers: {', '.join(sorted({p[0] for p in picks}))}; {len(picks)} clips\n")
    try:
        for i, (speaker, gate, row) in enumerate(picks, 1):
            print(f"{i:>3}/{len(picks)} {speaker} {row['id']} {row['tags']}  gate={gate['verdict']} {gate.get('reasons', '')}"
                  f"  sim_z={gate['sim_z']} wer={gate['wer'] or '-'} f0={gate['f0_corr'] or '-'}")
            print(f"    HU: {row['hungarian'][:110]}")
            if args.print_only:
                print(f"    {gate['path']}")
                continue
            print("    > eredeti (angol)")
            play(paths.INPUT / row["path"])
            if not args.no_tts and is_speech_tts(row):
                print("    > magyar TTS (RVC elott)")
                play(output_path(speaker, row["path"]))
            print("    > RVC utan")
            play(Path(gate["path"]))
    except KeyboardInterrupt:
        print("\nmegszakitva")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
