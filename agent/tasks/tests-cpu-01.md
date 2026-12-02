# tests-cpu-01: hermetic unit tests for the untested helper functions (pure code, CPU only, no GPU, no real state/)

Notes file: agent/notes/tests-cpu-01.md (your memory; re-read after a compaction). Follow rule 5c (use serena for code reading).
Repo /project/tf2hu. Python: /data/project/tf2hu/thirdparty/venv/bin/python (numpy, pytest). Run from the repo root.
Do NOT change production code (if a function is untestable, skip it and say why). New files only: tests/test_<module>.py. Commit them
(English message), never push. Tests must be hermetic: never read the real `state/` or `/data` (use tmp_path, monkeypatch,
small numpy arrays); no ffmpeg, no GPU, no network, no subprocess to rvc.

## Targets (read each function's body with serena find_symbol include_body=True, then test BEHAVIOR, not implementation)
1. run/preview_master.py -> tests/test_preview_master.py
   band_levels, normalize_db, tone_db, apply_eq (shape/dtype preserved, flat curve ~ identity within a tolerance, a +6 dB band raises
   that band's level), loud_match (output length unchanged, louder target -> larger RMS, returns a 4-tuple), tempo (length shrinks by about the
   factor for target_core < len). Skip `_compress`, `master`, `main` (they call ffmpeg). Use a 1 s 48 kHz-or-SAMPLE_RATE sine/noise.
2. run/pitch_plan.py -> tests/test_pitch_plan.py: semitones (None handling, 12*log2 ratio, sign), propose (rounding, clamping, None).
3. run/pitch_tune.py -> tests/test_pitch_tune.py: is_robot, trial_rows (picks at most n rows of the speaker, respects robot flag),
   offset (median of semitone offsets over pairs, None/0 when no valid pair). Monkeypatch `run.pitch_tune`'s path constants to tmp_path
   for get_pitch/set_pitch (read how they locate state/rvc_params/<voice>.json first) and test the roundtrip.
4. run/gpu_queue.py -> tests/test_gpu_queue.py: `_read` (missing file -> default), `group_pids` / `queue_pid` with monkeypatched
   readers if easy, `status()` shape with all paths monkeypatched to tmp_path (keys: step, paused, running, health, message). Skip pause/resume/verify.

## Acceptance (run exactly)
`cd /project/tf2hu && /data/project/tf2hu/thirdparty/venv/bin/python -m pytest -q tests` -> all pass (currently 389; yours add to it), exit 0.
Also confirm each new test file fails if you break the function (mutation spot check for 2-3 tests, then revert). Final reply <= 12 lines:
files, tests added per file, skipped functions + why, pytest tail.
