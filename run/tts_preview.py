"""Play random finished TTS clips next to their English originals (read-only).

    python -m run.tts_preview                # 20 random clips, original then Hungarian
    python -m run.tts_preview -n 10 --speaker heavy --seed 3
    python -m run.tts_preview --per-speaker 5   # 5 random clips of EVERY speaker, speaker by speaker
    python -m run.tts_preview --print-only   # list the picks without playing

Each clip: prints id, tags, English/Hungarian text and both durations, plays the
original (``input/``), then the Hungarian take (``tts/``). ``q`` skips the file
that is playing; Ctrl-C stops the whole preview.
"""

from __future__ import annotations

import argparse
import csv
import random
import subprocess
import sys

import paths
from run.tts_batch import is_speech_tts, load_english, output_path, read_rows


def finished_rows(speaker: str | None) -> list[dict]:
    rows = []
    for row in read_rows(paths.STATE / "lines.tsv"):
        if speaker and row["speaker"] != speaker:
            continue
        if not is_speech_tts(row):
            continue
        wav = output_path(row["speaker"], row["path"])
        original = paths.INPUT / row["path"]
        if wav.is_file() and original.is_file():
            rows.append({**row, "wav": wav, "original": original})
    return rows


def generated_seconds() -> dict[str, tuple[str, str]]:
    path = paths.STATE / "timing_report.tsv"
    if not path.is_file():
        return {}
    with path.open(encoding="utf-8", newline="") as fh:
        return {r["id"]: (r["original_sec"], r["generated_sec"])
                for r in csv.DictReader(fh, delimiter="\t")}


def play(path) -> None:
    subprocess.run(["ffplay", "-nodisp", "-autoexit", "-loglevel", "error", str(path)],
                   stdin=subprocess.DEVNULL, check=False)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("-n", type=int, default=20, help="number of clips (default 20)")
    parser.add_argument("--speaker", default=None, help="only this speaker")
    parser.add_argument("--per-speaker", type=int, default=0, metavar="N",
                        help="N random clips from every speaker (overrides -n)")
    parser.add_argument("--seed", type=int, default=None, help="reproducible pick")
    parser.add_argument("--print-only", action="store_true", help="list, do not play")
    args = parser.parse_args(argv)

    pool = finished_rows(args.speaker)
    if not pool:
        print("no finished clips yet", file=sys.stderr)
        return 1
    rng = random.Random(args.seed)
    if args.per_speaker > 0:
        by_speaker: dict[str, list[dict]] = {}
        for row in pool:
            by_speaker.setdefault(row["speaker"], []).append(row)
        picks = []
        for speaker in sorted(by_speaker):
            group = by_speaker[speaker]
            picks += rng.sample(group, min(args.per_speaker, len(group)))
    else:
        picks = rng.sample(pool, min(args.n, len(pool)))
    english = load_english(paths.STATE / "english.tsv")
    seconds = generated_seconds()
    print(f"{len(pool)} finished clips, playing {len(picks)}\n")
    try:
        for i, row in enumerate(picks, 1):
            orig_s, gen_s = seconds.get(row["id"], ("?", "?"))
            print(f"{i:>2}/{len(picks)} {row['speaker']} {row['id']} {row['tags']}  "
                  f"eredeti {orig_s}s -> generalt {gen_s}s")
            print(f"    EN: {english.get(row['path'], '-')[:110]}")
            print(f"    HU: {row['hungarian'][:110]}")
            if args.print_only:
                continue
            print("    > eredeti")
            play(row["original"])
            print("    > magyar")
            play(row["wav"])
    except KeyboardInterrupt:
        print("\nmegszakitva")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
