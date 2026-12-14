# Owner rules recorded 2026-12-14

1. Phase 3 (`./v3.sh derive`, derived MvM) may start ONLY when every rejected clip is fixed (0 open rejects). Never earlier, no override.
   Enforced in code: `run.v3_derive_db.open_rejects(db)` (verdict reject and not in finals) + `run.v3_main._derive_blocked()` guards both
   `derive` and `derive-run` (prints REFUSED, exit 2). Tests: tests/test_derive_guard.py. Never run `./v3.sh derive` to "test" it:
   test `_derive_blocked()` directly.
2. At the very end (all material done, 0 rejects) apply a mild echo/reverb post-process to administrator, bombinomicon, blutarch,
   mann_brothers, redmond (their English originals have echo). Plan in README 4.7 / task V3.7: do NOT touch the locked (SHA-256) mastered
   files; apply the effect to the delivered files in the final build step before encode (V3.6), tune decay/wet against the English
   originals on our clips, re-match LUFS (rule 4.4), owner approves before install.
3. Locked-view layout: `.stickywrap` pins the clip card + texts + both players; charts are at the bottom.
