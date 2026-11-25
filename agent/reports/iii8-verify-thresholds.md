# iii8-verify-thresholds report

## What changed
- `run/tts_verify.py`: length-aware verdict via the pure `limit_for(ref_words)` -> `Limits(metric, wer, cer)`
  (0-1 words: CER <= 0.20; 2-3: WER <= 0.34; 4-8: WER <= 0.25; 9+: WER <= 0.20 AND CER <= 0.15). `evaluate()`
  keeps its shape and adds `limit`; for 9+ words the error is the larger relative violation
  (max(wer/0.20, cer/0.15), 1.0 = on the limit), metric `wer+cer`. `--threshold X` is an optional explicit
  override for all lengths (default: length-aware).
- Table: `COLUMNS` = old 8 + `limit` + `swapped`; `ensure_columns()` pads an older table once (only when rows
  are appended), so old tables stay readable and no evidence is lost.
- Best take kept: `best_earlier()` + `keep_best_take()`; when the new take's error is higher, the new wav goes
  to `_takes/<stem>.attempt<K>.wav` and the best earlier `_takes/<stem>.attempt<A>.wav` returns to the final
  path (`swapped=1`). No audio deleted; a second pass cannot swap twice (the archived take is gone).
- `tests/test_tts_verify.py`: 25 tests (was 17): buckets at 0/1/2/3/4/8/9/20 words, 1-word exact vs CER 0.20,
  9+ needs both limits (CER side and WER side), explicit override (evaluate + CLI), old 8-column table,
  worse retake swapped back, better retake kept, idempotent second run.
- Item 3 (avg_logprob) SKIPPED: not a clean change (transcriber contract list[str] -> (text, logprob)) and the
  `output_scores`/`compute_transition_scores` path cannot be verified while the GPU runs the 12 h TTS job.
- Known limit: a swap plus two more retakes of the id can archive the restored take as `-2`, skipping a later swap.

## Acceptance
1. `/data/project/tf2hu/thirdparty/venv/bin/python -m pytest -q tests` -> rc 0; tail `83 passed in 3.41s`.
2. `/data/project/tf2hu/thirdparty/venv/bin/python -m run.tts_verify --speaker heavy --limit 0` -> rc 0; tail
   `speaker=heavy clips=0 ok=0 bad=0 mean_wer=0.000 threshold=auto attempt=0 missing=240 metrics=-`
   (nothing written to state/; `py_compile` under rvc_env python 3.12 ok, the job's verify interpreter.)
