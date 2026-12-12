# verdict-clear-normal-batch

Task spec (full text in the subagent prompt). Goal: move clear_verdicts from run/v3_two_voice_fix.py into
run/v3_steps.step_ready so every v3 batch clears the verdicts of its own regenerated clips (finals keep theirs).
A) module-level clear_verdicts in run/v3_steps.py (same SQL/semantics, sqlite3 imported at point of use).
B) step_ready.run: entries=_wd_json(wd,'entries.json'); data.update(entries); n=clear_verdicts(ctx.review_db, list(entries)); print(f'{batch.id}: verdicts cleared: {n}') before the atomic write.
C) remove the local helper and the call+print from run/v3_two_voice_fix.py, no dead import.
D) TDD: new test in tests/test_v3_steps.py clears exactly its own clips, keeps a finalized clip's verdict;
   the existing test_fix_batch_clears_the_verdicts_of_the_regenerated_clips must keep passing.
Constraints: no dashboard/ or review.html changes, same SQL semantics, ~40 changed lines, commit (no push).
Acceptance: /data/project/tf2hu/thirdparty/venv/bin/python -m pytest -q tests (737 passed expected).
