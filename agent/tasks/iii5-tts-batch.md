# Task iii5-tts-batch: resumable Drama 3 batch runner (README III.2 + III.4 + III.5)

Notes file: agent/notes/iii5-tts-batch.md (your memory across compactions, max 40 lines, not committed).
Repo /project/tf2hu, python `/data/project/tf2hu/thirdparty/venv/bin/python` (run `-m` from repo root). Commit, do NOT push.
Use serena/context7 MCPs when they fit. Never read big TSVs whole (`head`, `cut`, `awk`). Code/comments/commits in English.
GPU: ONE Drama 3 process at a time. Peak VRAM 18.6 GB with cpu_expert_layers=14 (default), ~10.5 GB with 32 (slower, ~0.9 x realtime).
Another job (RVC training, ~8 GB) may share the GPU: make `--cpu-expert-layers` a CLI flag (default = adapter default).

## Working prototype (READ FIRST, it ran OK): agent/notes/pilot_tts_prototype.py
It builds `Request`s from a lines table, with the line's OWN English clip as the reference (`Reference(audio_path, text)`; transcript =
`english` column), a deterministic seed, and calls `pipeline.drama3_adapter.run_sequence(...)`. Also read `pipeline/take_lineage.py`
(docstring) and how `run_sequence` returns items (`line_id, output_path, audio_duration_ms, x_realtime, attempt_history ...`).

## Goal: `run/tts_batch.py`, CLI `python -m run.tts_batch --speaker S [--lines TSV] [--limit N] [--batch-size 48] [--cpu-expert-layers N] [--dry-run]`
Inputs: `paths.STATE/lines.tsv` (cols speaker path id hungarian tags original_duration_sec timing_risk tts_text category rule),
`paths.STATE/english.tsv` (path english duration_sec; Whisper ASR), `--lines` overrides the row source (same columns + `english`, e.g.
`paths.STATE/pilot/lines.tsv`). Process rows with category=speech and rule=tts only.
1. Reference selection (III.2): reference = own English clip (`paths.INPUT/<path>`) + its `english` text. Skip the reference (plain TTS, record
   `ref=none`) when english is missing, shorter than 4 characters, has a single character making > 50 % of it (ASR loop like "AHAHAHA..."), or the text
   contains "Subtitles". Write the decision per row to `paths.STATE/refs/<speaker>.tsv` (`id path ref_used english reason`), deterministic.
2. Seed: `int(sha256(id if K==0 else f"{id}#{K}")[:8],16) % 2**31` (K = `--attempt`, default 0; same inputs give the same seed); `Sampling(seed=...)`.
   `--only-ids FILE` (one line id per line) restricts the run to those rows and, with `--attempt K>0`, re-synthesises them even if an output exists:
   the previous take is MOVED to `<wav dir>/_takes/<name>.attempt<K-1>.wav`, never deleted (used by the WER gate, task iii6-tts-verify).
3. Output: `paths.TTS/<speaker>/<path without sound/vo/ and extension>.wav`. Resumable: skip rows whose output exists AND whose take-lineage record says accepted
   (use `pipeline/take_lineage.py`; if it has no lookup helper, write a small one in the runner and keep failed takes, never overwrite them).
4. Batches of `--batch-size` requests per `run_sequence` call (model load costs ~20 s); a failed batch must not lose finished clips; log to `paths.LOG`
   style lines (see `run/rvc_train.py` `emit`) with event=batch/clip/fail.
5. Rows whose `Request.problems()` is non-empty (28 mann_brothers rows with `<redmond>` slot tags) are NOT synthesised: list them in
   `paths.STATE/tts_rejected.tsv` (`id reason`) and continue.
6. Timing report (III.4): after each batch append to `paths.STATE/timing_report.tsv` (`speaker id path original_sec generated_sec ratio risk`),
   risk = `LONG` if generated > original * 1.15, `SHORT` if generated < original * 0.6 (and original > 0.5), else `OK`. No stretching/shrinking, no regeneration here.
7. `--dry-run` prints counts (rows, skipped done, no-reference, rejected) without touching the GPU.

## Tests (tests/test_tts_batch.py, no GPU): inject a fake `run_sequence` (parameter) and synthetic tables in tmp_path.
Cover: reference rules (ASR loop, missing, "Subtitles"), deterministic seeds, resume skips accepted outputs, rejected rows listed, timing risk classes, dry-run.

## Acceptance (report exact rc + tails in agent/reports/iii5-tts-batch.md, <= 25 lines)
1. `/data/project/tf2hu/thirdparty/venv/bin/python -m pytest -q tests` rc 0.
2. `... -m run.tts_batch --speaker heavy --lines /data/project/tf2hu/state/pilot/lines.tsv --dry-run` rc 0.
3. DO NOT do this step now (the GPU is reserved for RVC training; the parent runs it later). Skip and write "step 3 not run (GPU reserved)" in the report.
   (Original step, for the parent:) Real run on the pilot lines ONLY if `nvidia-smi --query-gpu=memory.used --format=csv,noheader` shows < 12000 MiB, with `--cpu-expert-layers 32`:
   `... -m run.tts_batch --speaker heavy --lines /data/project/tf2hu/state/pilot/lines.tsv --cpu-expert-layers 32` rc 0 -> 10 wavs under
   `/data/project/tf2hu/tts/heavy/`, a second identical run does 0 synthesis. (Existing pilot wavs from a prototype may be there: the first run may redo them.)
