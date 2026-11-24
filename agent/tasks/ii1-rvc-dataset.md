# Task ii1-rvc-dataset: RVC training data per speaker (README II.1)

Notes file: agent/notes/ii1-rvc-dataset.md (your memory across compactions, max 40 lines, not committed).
Repo: /project/tf2hu. Python: `/data/project/tf2hu/thirdparty/venv/bin/python` (run as `-m` modules from the repo root).
Never read the big TSVs whole (12k lines): use `head`, `cut`, `awk`, `sort | uniq -c`. Commit when done; do NOT push.
Use serena/context7 MCPs when they fit (see /etc/opencode/rules/00-core.md 5c). Code/comments/commits in English.

## Goal
`mapping/rvc_dataset.py` (CLI `python -m mapping.rvc_dataset [--speaker S ...] [--jobs N] [--check]`) builds, per speaker, the
dataset that `run/rvc_step.py` reads: `paths.RVC_DATASET/<speaker>/train/*.wav`, `.../val/*.wav`, `.../index.tsv`.

## Input
`paths.STATE/lines.tsv` (tab separated, header): `speaker path id hungarian tags original_duration_sec timing_risk tts_text category rule`.
Original English clip = `paths.INPUT / <path>` (path starts with `sound/vo/`, mp3 or wav).
Use ONLY rows with `category == speech` (words only, no laughs/grunts). Speakers with 0 speech rows (sfx, hhh, bot_worker,
monoculus) are skipped, listed in the report. Pyro is built like the others (its muffled voice is README II.5, not here).

## Rules
1. Convert each source clip with ffmpeg to 48 kHz, mono, s16 WAV (`-ar 48000 -ac 1 -sample_fmt s16`), no normalisation/loudness change, no trimming.
   Skip clips shorter than 0.6 s (list them in the report with reason `short`). Run conversions in parallel (`--jobs`, default 8), idempotent
   (skip when the output exists and the index row says the same source sha256), atomic writes (tmp file then rename).
2. Dedupe byte-identical sources by sha256 of the source file: keep the first by sorted path, list the others in the report (`duplicate_of`).
3. Leak-free split by SOURCE clip, never by slice: a clip goes to `val` iff `int(sha256(speaker + "\0" + path)[:8], 16) % 100 < 3`
   (deterministic), but each speaker with >= 100 clips must end with at least 5 val clips (top up in sha order) and at most 5 % of clips.
   Speakers with < 100 clips: 3 val clips (lowest hash order), rest train. A source clip is in exactly one of train/val.
4. File name: `<speaker>__<sha256(path)[:12]>.wav` (stable, collision-checked).
5. `index.tsv` columns: `split file source_path source_sha256 duration_sec lines_id` (one row per kept clip, sorted by file; `lines_id` = lines.tsv `id`).
6. Report to stdout and `paths.STATE/rvc_dataset.json` (per speaker: train/val clip counts and total minutes, skipped short, duplicates, total minutes).
7. `--check`: verify every index row has its wav on disk with matching sample rate/channels (ffprobe, parallel), no wav without index row, no source
   path in both splits, train/val clip counts per speaker; rc 0 only if all pass.
8. Wire: nothing else in the repo changes (README/STATE are updated by the parent).

## Tests (tests/test_rvc_dataset.py, synthetic data only, no real corpus)
Split determinism and exclusivity, dedupe, min-val top-up, short-clip skip, idempotent rerun (second run converts 0 files), `--check` failure on a deleted wav.
Make ffmpeg use real tiny generated sine WAVs in tmp_path (ffmpeg is installed); the module must accept injectable roots for tests.

## Acceptance (run all, report exit code + last lines)
1. `/data/project/tf2hu/thirdparty/venv/bin/python -m pytest -q tests` -> rc 0.
2. `/data/project/tf2hu/thirdparty/venv/bin/python -m mapping.rvc_dataset --speaker heavy` -> rc 0; then `... --check --speaker heavy` rc 0.
3. `/data/project/tf2hu/thirdparty/venv/bin/python -m mapping.rvc_dataset` (all speakers) -> rc 0, then `--check` rc 0. This takes some minutes; run it in
   the background with output to a log and tail it; it is I/O + ffmpeg bound (16 cores available, leave 4 free).
Report (<= 25 lines) in agent/reports/ii1-rvc-dataset.md: commands, rc, per-speaker table (train/val clips, minutes).
