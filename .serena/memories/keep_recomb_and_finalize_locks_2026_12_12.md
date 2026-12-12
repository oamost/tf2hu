# Machine-suggestion re-comb + finalize lock rules (2026-12-12)
- Re-comb (owner: "mark wrongly unmarked ones"): +45 clips via the validated `run.apply_review.suggest_keep_row`
  pattern (nonspeech category OR pure-interjection Hungarian; ja/hé/hahó/na/puff never). Totals: keep_original.tsv
  1380 rows = 666 machine suggestion + 714 owner-confirmed; lines.tsv 1380 `[EN]`/rule=copy rows.
  demoman/engineer non-MvM laughs were ALREADY owner-confirmed keeps (review-v2) - their MS rows are MvM-only by design.
  Excluded from marking: locked (finals: DEMOM-0809, HEAVY-1320) and judged (verdicts/fixes) clips.
  See also `mem:rvc_pitch_clamp_and_keep_suggestions` (the original strategy).
- PLAN GOTCHA: flipping a speech+tts row to rule=copy drops it from `v3_plan.select_rows`, so the frozen plan must
  lose those ids from the OPEN batches (9 ids did) or the batch hits a missing row. `drift()` only verifies FINISHED
  batches (ready.done + ids.txt), so open-batch edits are safe. Edit via `v3_fixplan.load/save`, keep a backup.
- finalize_v3 fixes (owner rule: machine suggestions lock TOO): `owner_keeps` returns every row; rows resolve with
  `run.tts_batch.row_key` - 575 keep rows point at id-less (NS-<sha1>) lines and were silently skipped before;
  `all_speakers(db, table)` = verdict speakers UNION table speakers (21); the chain's `_start` passes the table.
  State: 3778 finals rows locked 2026-12-12 08:48 (3365 accepted + 413 keep); dry-run after the fix: +1092 keeps, 0 missing.
- Dashboard locked-view rules (owner 2026-12-12): `#fStatus` removed; locked view = English + the finalized take only
  (green `.locked-final` outline; take = `változat:` tag else `installed`; keep_original lock shows "en" only),
  only the speaker dropdown stays visible; speaker views exclude locked clips. `CatalogService` blanks word flags for
  mann_brothers (two-voice clips: single-voice ASR misfires "DUPLÁZOTT?"/"mann->man").
- "Eredeti 1-5" on any clip = the K-O five ORIGINAL-text takes of the 15-take feature (owner 2026-12-09); NOT the
  English original (that is the "Eredeti (angol)" player). The MB fix batch renders the same A-O structure.
