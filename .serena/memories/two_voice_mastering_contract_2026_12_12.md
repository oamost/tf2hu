# Two-voice fix: the preview_master id contract (2026-12-12)
- `run.preview_master` resolves `--ids` ONLY against `state/lines.tsv`; ids not in that table are silently
  skipped ("clips: 0", exit 0 - a silent no-op, not an error). Segment ids from `run.v3_two_voice_fix`
  (MB-XXXX-<label>-sN) never exist there: segments live only in the batch's per-voice tables and have no
  English original of their own.
- Correct flow (fix, commit 2e6d3a1): per voice rvc_batch + voice_isolator only; then crossfade-concat each
  line's isolated segments into `final/<label>/<batch.speaker>/<rel>.wav` and run preview_master ONCE per
  label with `--speaker mann_brothers --ids <PARENT ids>` - the parent rows ARE in lines.tsv with their
  English originals, giving the right tempo-fit/loudness reference and reusing `eq/mann_brothers.npy`.
- The old per-voice `preview_master --ids <segment ids>` mastered nothing -> "mastered segment missing"
  halt (the 12:22 run, 3 attempts). Unit tests hid it: the fake engine stubs preview_master entirely.
  Regression test: `test_preview_master_ids_are_rows_of_the_table` (spy run_cmd, assert --ids subset of
  ctx.rows) - RED on the old code, GREEN after.
- Resuming a halted chain: `./v3.sh start` clears HALTED and resets the error counter itself (v3_main:252);
  TTS/RVC/isolator skip existing outputs, so only the missing stages re-run.
- Log-line fingerprints: `rows=/selected=/converted=` = rvc_batch; `total=/done=/skipped=` = voice_isolator;
  `clips: N` + `done N errors=N table=` = preview_master.
