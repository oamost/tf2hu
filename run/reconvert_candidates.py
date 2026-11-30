"""Re-run RVC -> isolator -> mastering for every A/B/C candidate in ``state/review/candidates.json`` (after the RVC
models changed).  The Drama 3 takes stay; candidate k's TTS source is ``review_candidates/<k>/tts/...`` (already
copied there by the first run).  Resumable per speaker: ``state/reconvert/<speaker>.done``.

    python -m run.reconvert_candidates
"""
from __future__ import annotations

import collections
import json
from pathlib import Path

from common import paths
from run import apply_review as ar
from run.tts_batch import output_path


def main() -> int:
    data = json.loads(ar.CAND_JSON.read_text(encoding="utf-8")) if ar.CAND_JSON.is_file() else {}
    marks = Path(paths.STATE) / "reconvert"
    marks.mkdir(parents=True, exist_ok=True)
    by = collections.defaultdict(lambda: collections.defaultdict(dict))
    for clip_id, item in data.items():
        for take in item.get("takes", []):
            k = ar.LABELS.index(take["label"])
            if take.get("file") == "current":
                continue                     # A of the +2 variants = the main clip, re-converted by the main pass
            by[item["speaker"]][k][clip_id] = take
    for speaker, slots in sorted(by.items()):
        if (marks / f"{speaker}.done").is_file():
            print(f"skip {speaker}"); continue
        lines = ar.lines_of(speaker)
        for k, takes in sorted(slots.items()):
            sources = {}
            for clip_id in takes:
                if clip_id in lines:
                    src = output_path(speaker, lines[clip_id]["path"], ar.CAND_ROOT / str(k) / "tts")
                    if src.is_file():
                        sources[clip_id] = src
            if sources:
                staged = {i: s.with_suffix(".src.wav") for i, s in sources.items()}
                for i, s in sources.items():       # run_candidate_pipeline copies src -> the same tts path
                    s.replace(staged[i])
                ar.run_candidate_pipeline(speaker, k, staged, lines)
                for p in staged.values():
                    p.unlink(missing_ok=True)
        (marks / f"{speaker}.done").write_text("done\n")
        print(f"reconverted candidates of {speaker}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
