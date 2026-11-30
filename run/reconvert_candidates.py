"""Re-run RVC -> isolator -> mastering for the A/B/C candidates in ``state/review/candidates.json`` that were converted
before the current RVC models / pitch existed (bulk round 1 = round 30; later rounds already use the new models).

The Drama 3 takes stay: candidate k's TTS take is ``review_candidates/<k>/tts/...``.  It is COPIED to a staging dir
first (``run_candidate_pipeline`` copies its sources onto that same path), so an interrupted run never loses a take.
Resumable per speaker and slot: ``state/reconvert/<speaker>.<k>.done``.

    python -m run.reconvert_candidates [--rounds 30]
"""
from __future__ import annotations

import argparse
import collections
import json
import shutil
from pathlib import Path

from common import paths
from run import apply_review as ar
from run.tts_batch import output_path


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--rounds", default="30", help="comma-separated candidate rounds to re-convert")
    args = parser.parse_args(argv)
    rounds = {int(x) for x in args.rounds.split(",") if x.strip()}
    data = json.loads(ar.CAND_JSON.read_text(encoding="utf-8")) if ar.CAND_JSON.is_file() else {}
    marks = Path(paths.STATE) / "reconvert"
    marks.mkdir(parents=True, exist_ok=True)
    by = collections.defaultdict(lambda: collections.defaultdict(set))
    for clip_id, item in data.items():
        if int(item.get("round", 0)) not in rounds:
            continue
        for take in item.get("takes", []):
            if take.get("file") == "current":
                continue                     # A of the +2 variants = the main clip, re-converted by the main pass
            by[item["speaker"]][ar.LABELS.index(take["label"])].add(clip_id)
    for speaker, slots in sorted(by.items()):
        lines = ar.lines_of(speaker)
        for k, ids in sorted(slots.items()):
            done = marks / f"{speaker}.{k}.done"
            if done.is_file():
                print(f"skip {speaker} {ar.LABELS[k]}"); continue
            stage = Path(paths.TMP) / "reconvert_stage" / speaker / str(k)
            shutil.rmtree(stage, ignore_errors=True)
            sources = {}
            for clip_id in sorted(ids):
                if clip_id not in lines:
                    continue
                src = output_path(speaker, lines[clip_id]["path"], ar.CAND_ROOT / str(k) / "tts")
                if src.is_file():
                    dst = stage / f"{clip_id}.wav"
                    dst.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(src, dst)
                    sources[clip_id] = dst
                else:
                    print(f"WARNING {speaker} {clip_id} {ar.LABELS[k]}: candidate TTS take missing ({src})")
            if sources:
                ar.run_candidate_pipeline(speaker, k, sources, lines)
            shutil.rmtree(stage, ignore_errors=True)
            done.write_text("done\n")
            print(f"reconverted {speaker} {ar.LABELS[k]}: {len(sources)} clips", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
