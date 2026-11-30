"""Levelled English references for the review v2 dashboard (``out/preview/review_en/<speaker>/<rel>.wav``).

The dashboard plays the English original next to the Hungarian clip of the newest preview pack; the original is
brought to the same loudness chain (``run.preview_master.loud_match`` to ``TARGET_LUFS``, no tempo, no EQ), so
the comparison is not skewed by level.  CPU only, resumable (existing files are kept).

    python -m run.review_en [--jobs 12] [--speaker X]
"""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from common import paths
from pipeline.mastering import _write_pcm16_atomic, decode
from run.preview_master import TARGET_LUFS, loud_match
from run.tts_batch import read_rows, relative_clip


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--jobs", type=int, default=12)
    parser.add_argument("--speaker")
    args = parser.parse_args(argv)
    out_root = paths.DATA / "out" / "preview" / "review_en"
    jobs = []
    for row in read_rows(paths.STATE / "lines.tsv"):
        if args.speaker and row["speaker"] != args.speaker:
            continue
        src = paths.INPUT / row["path"]
        dst = out_root / row["speaker"] / (relative_clip(row["path"]) + ".wav")
        if src.is_file() and not dst.is_file():
            jobs.append((src, dst))
    print(f"pending: {len(jobs)}", flush=True)
    failed = 0

    def work(job):
        src, dst = job
        audio, _, _, _ = loud_match(decode(src), TARGET_LUFS)
        _write_pcm16_atomic(dst, audio)

    with ThreadPoolExecutor(args.jobs) as pool:
        for n, result in enumerate(pool.map(lambda j: _safe(work, j), jobs), 1):
            failed += 0 if result else 1
            if n % 1000 == 0:
                print(f"progress {n}/{len(jobs)} failed={failed}", flush=True)
    print(f"done {len(jobs)} failed={failed} -> {out_root}", flush=True)
    return 1 if failed else 0


def _safe(fn, job) -> bool:
    try:
        fn(job)
        return True
    except Exception as error:   # one bad clip must not stop the batch
        print(f"FAILED {job[0]}: {error}", flush=True)
        return False


if __name__ == "__main__":
    raise SystemExit(main())
