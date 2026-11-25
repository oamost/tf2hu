# iii5-tts-batch report

## What changed
- `run/tts_batch.py` (new): resumable Drama 3 batch runner.
  - reference selection per row (own English clip + transcript; skips missing/short/ASR-loop/"Subtitles"
    text and a missing clip) -> `state/refs/<speaker>.tsv` (`id path ref_used english reason`).
  - deterministic seed `sha256(id or "id#K")[:8] % 2**31`; `--attempt K`, `--only-ids FILE`.
  - output `tts/<speaker>/<path without sound/vo/ and ext>.wav`; batches of `--batch-size` requests.
  - take lineage per line at `state/lineage/<speaker>/<id>.json` (attempts + raw stage records); a row is
    skipped only when a selected complete attempt and a complete stage match the bytes on disk.
  - replaced audio is moved to `<wav dir>/_takes/<stem>.attempt<K-1>.wav` (K>0) or `.stale.wav`, never deleted.
  - `Request.problems()` rows -> `state/tts_rejected.tsv`; timing -> `state/timing_report.tsv`
    (LONG > 1.15x, SHORT < 0.6x and original > 0.5 s); log lines in `paths.LOG` (events batch/clip/fail).
  - `--cpu-expert-layers` CLI flag (default = adapter default 14); `--dry-run` prints counts, no GPU.
- `tests/test_tts_batch.py` (new, 8 tests, fake `run_sequence`, no GPU): reference rules, seeds,
  resume/tamper, rejected rows, timing classes, dry-run, retake moves the old take, failed batch keeps clips.

## Acceptance
1. `.../venv/bin/python -m pytest -q tests` -> rc 0; tail: `53 passed in 2.80s`.
2. `.../venv/bin/python -m run.tts_batch --speaker heavy --lines /data/project/tf2hu/state/pilot/lines.tsv --dry-run`
   -> rc 0; tail: `speaker=heavy table_rows=10 rows=10 skipped_done=0 no_ref=0 rejected=0 pending=10 batch_size=48 attempt=0`.
3. step 3 not run (GPU reserved).
