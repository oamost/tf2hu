# Task mb-two-voice-fix — segment-wise rendering of the 28 Mann Brothers clips

Owner (2026-12-12): the 28 `mann_brothers` clips were rejected because ONE voice spoke both
roles. The TTS request already carries two references (`<|speaker:0|>`/`<|speaker:1|>`,
`pipeline/two_voice.py`, verified on MB-0001), but the RVC step converts the WHOLE clip with
the single `mann_brothers` model (`state/rvc_params/mann_brothers.json`, pitch -1), which
collapses both timbres into one.

## Goal
A fix tool that renders each two-voice line segment-wise: every `<redmond>`/`<blutarch>`
segment gets its own Drama 3 call with its OWN reference clip, its own RVC conversion with
the redmond/blutarch model, and the mastered segments are concatenated (150 ms fade) into
the clip the dashboard and the pack expect.

## Design (keep it inside the existing batch machinery)
1. `run/v3_two_voice_fix.py`:
   - `segments(text)` -> list[(voice, text)]: split on the `<redmond>`/`<blutarch>` markers
     (same regex as `pipeline/two_voice._MARKER`); the `[tag]` groups travel with the
     segment they precede; MB-0027/0028 (single voice, Zepheniah) stay single-segment and
     keep the row's own voice.
   - For every take label K..O and every row: build sub-rows (id `MB-0001~K~seg0`, speaker
     = the segment's voice, path = the row's path, tts_text = the segment text), run them
     through the normal batch steps (tts -> gate -> rvc -> iso -> master) via
     `run/v3_steps.make_steps(ctx)` on a temp batch dir; then concatenate the mastered
     segment wavs IN ORDER into `v3/mastered/<label>/mann_brothers/<rel>.wav`.
   - Write the batch's `entries.json`/`texts.json`/`ids.txt` and all step markers
     (`ready.done` last) so `run.v3_chain.is_ready` sees the fix batch as done and the
     normal chain never re-runs it.
2. Plan/fixes: add `fix-mann_brothers-000` (28 ids) to `state/v3/fixes.json` and
   `fixplan --fixplan add-fixes` ONLY after the tool passes its own tests; the chain will
   skip it because the tool writes ready.done itself. If the tool is not run before start,
   the chain WOULD run it with the standard steps -> so keep it out of the plan until then.
3. References: redmond = `sf13_redmond_spells05.mp3`, blutarch = `sf13_blutarch_misc03.mp3`
   (what `two_voice.select` returns now); RVC models exist (`rvc/models/redmond`,
   `.../blutarch`, `.../mann_brothers`).

## Files
- new: `run/v3_two_voice_fix.py`, `tests/test_v3_two_voice_fix.py`
- touched (read-only otherwise): none; the tool imports `run.v3_steps`, `run.v3_chain`,
  `pipeline.two_voice`, `common.paths`.

## Acceptance
- `cd /project/tf2hu && /data/project/tf2hu/thirdparty/venv/bin/python -m pytest -q tests/test_v3_two_voice_fix.py` -> pass (fake engine: segment split, concat order, single-voice rows unchanged, markers preserved).
- Full suite must not regress: `... -m pytest -q tests` (721 passed before).
- GPU verification (owner's word only): run the tool on `fix-mann_brothers-000`, listen to 3 clips; only then add the batch to the plan.
