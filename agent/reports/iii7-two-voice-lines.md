# iii7-two-voice-lines report

## What changed
- `pipeline/two_voice.py` (new, pure): `has_markers` / `primary_name` / `rewrite_markers` (author
  `<redmond>`/`<blutarch>` -> `<|speaker:0|>`/`<|speaker:1|>`, tags and whitespace untouched); `select`
  picks one reference per voice from `lines.tsv` (speaker, category speech, 4.0-10.0 s, existing reference
  rules via injected `reference_decision`, lowest `sha256(id)`) and returns slot order [redmond, blutarch].
- `run/tts_batch.py`: two-voice rows get the rewritten text + two ordered references (single-clone path
  untouched); per-line `problem` field so a missing voice rejects the row; refs table now writes one row per
  reference (`reason=slot0:redmond` / `slot1:blutarch`); `merge_rejected(..., resolved=)` drops rows that
  became valid.
- Third voice: `<zepheniah>` (MB-0027/0028, no clip in `lines.tsv`) is read with the row's own slot
  (`primary_name`), per the owner's answer to the open question.
- Tests: `tests/test_two_voice.py` (6 tests); 2 fixtures in `tests/test_tts_batch.py` use `<narrator>`
  instead of `<redmond>` (that text is a valid two-voice row now, not an invalid one).

## Acceptance
1. `/data/project/tf2hu/thirdparty/venv/bin/python -m pytest -q tests` -> **rc 0**, tail `75 passed in 2.62s`.
2. `... -m run.tts_batch --speaker mann_brothers --dry-run` -> **rc 0**, tail
   `speaker=mann_brothers table_rows=12728 rows=28 skipped_done=0 no_ref=0 rejected=0 pending=28 batch_size=48 attempt=0`.
   Side effects on real state: `state/refs/mann_brothers.tsv` 56 rows (2 per line), `state/tts_rejected.tsv`
   now header only. Chosen references: redmond `sf13_redmond_spells05.mp3` (REDMO-0079), blutarch
   `sf13_blutarch_misc03.mp3` (BLUTA-0101).
3. Regression: heavy pilot dry run into a temp state root -> `rows=10 ... rejected=0 pending=10` (as iii5).
4. No GPU used; every engine-backed test uses the fake runner. Commits: `e1f88ec` + third-voice fix, not pushed.

## For the parent
- Run one MB line for real, e.g. `--only-ids` with `MB-0001`, to confirm the engine accepts
  `<|speaker:N|>` followed by `[tag]` groups; MB-0027/0028 exercise the mapped third voice.
