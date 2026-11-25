# Task vi1-mastering: loudness + duration fit to the original clip (README VI.1)

Notes file: agent/notes/vi1-mastering.md (max 40 lines, not committed). Repo /project/tf2hu, venv python `/data/project/tf2hu/thirdparty/venv/bin/python`. Commit, do NOT push. CPU only (ffmpeg/rubberband), no GPU.
Install tools if missing WITHOUT sudo: check `which rubberband ffmpeg`; ffmpeg must have the `rubberband` filter (`ffmpeg -filters | grep rubberband`) or the `rubberband` CLI must exist;
if neither, report OWNER-needed (system package `rubberband`) and use `ffmpeg -af atempo` (max 2.0 per instance, quality lower) as the fallback, flagged in the table.
Input: `paths.FINAL/<speaker>/<rel>.wav` if the isolator ran, else `paths.CONVERTED/<speaker>/<rel>.wav` (option `--src-root`). Original clips: `paths.INPUT/<path>`. Output: `paths.FINAL/<speaker>/<rel>.wav` is the isolator OUTPUT dir, so
write mastered files to `paths.STATE.parent / "mastered"/<speaker>/<rel>.wav` (i.e. `/data/project/tf2hu/mastered/...`; add `MASTERED` to `paths.py`, create in `DATA_DIRS`).

## Research facts (decisions already made)
- Speech tempo change is audible from about 3-5 %; slowing is less noticeable than speeding; post-hoc stretch degrades quality beyond ~+-15 %; never exceed +-20 %.
- Policy: ratio r = clip_duration / original_duration. 0.92 <= r <= 1.08: fit to the original duration. 1.08 < r <= 1.15 or 0.85 <= r < 0.92: fit too, flag `stretch=strong`.
  Outside 0.85..1.15: do NOT stretch; mark `needs_retake` (loudness is still matched). Tool: `rubberband -3 -D <target_seconds>` (R3 engine, exact target duration), pitch unchanged.
- Loudness: measure integrated LUFS of the original with ffmpeg `ebur128` (or `loudnorm` first pass), apply GAIN ONLY (no compression/limiting except a true-peak ceiling of -1 dBTP via `alimiter`)
  to match the original's LUFS, within +-1 LU, never raising silence; keep leading/trailing silence close to the original's (trim/pad to the original's lead/trail within 20 ms
  by measuring with `silencedetect` at -50 dB).
- Output stays 48 kHz mono s16 WAV here; the final encoding is task vi2.

## Goal: `pipeline/mastering.py`, CLI `python -m pipeline.mastering --speaker S [--src-root DIR] [--limit N] [--jobs 8]`
Per clip write `paths.STATE/mastering/<speaker>.tsv`: `id path ratio stretch_class lufs_orig lufs_in lufs_out gain_db lead_ms_orig lead_ms_out trail_ms_orig trail_ms_out needs_retake`.
Resumable (skip when output newer than input and table row present), atomic writes, parallel jobs (CPU, default 8 of 16 cores). Rows rule=copy are skipped.
`needs_retake` ids are also written to `paths.STATE/mastering/<speaker>.retake.txt` (used by a later duration-aware retake task).

## Tests (tests/test_mastering.py, no GPU, ffmpeg available): ratio classes at 0.84/0.85/0.92/1.08/1.15/1.16, gain-only loudness on a synthetic sine, duration fit within 10 ms
on a synthetic wav, silence trim/pad, resume. Inject the stretch tool as a function for the logic tests; one real ffmpeg/rubberband test skipped if the tool is missing.

## Acceptance (agent/reports/vi1-mastering.md <= 25 lines)
1. venv `pytest -q tests` rc 0. 2. Run on the 10 pilot clips (wavs in `/data/project/tf2hu/tts/heavy/`, use `--src-root /data/project/tf2hu/tts`, `--limit 10`) rc 0, report the table rows.
