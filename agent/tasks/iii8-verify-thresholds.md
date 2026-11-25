# Task iii8-verify-thresholds: length-aware verdicts + keep the best take (README III.4 / P.3, owner asked to research the 0.4 threshold)

Notes file: agent/notes/iii8-verify-thresholds.md (max 40 lines, not committed). Repo /project/tf2hu, venv python `/data/project/tf2hu/thirdparty/venv/bin/python`.
Commit, do NOT push. NO GPU use at all (Drama 3 runs for ~12 h): tests with injected fakes only. Read `run/tts_verify.py`, `run/tts_batch.py` (`_takes/` rule: a retake moves the old wav to `<wav dir>/_takes/<stem>.attempt<K-1>.wav`) and `agent/reports/iii6-tts-verify.md` first.

## Research result (why): a flat 0.4 is lenient (published ASR-based filters use 0.10-0.20), per-clip WER on 1-3 word references is quantised
(0/1, 0/.5/1), and Whisper large-v3 itself has ~17.5 % WER on Hungarian FLEURS, so the checker is noisy on short shouted clips.

## 1. Length-aware verdict (replace the single `--threshold` default; keep `--threshold X` as an explicit override applying to all lengths)
Reference length n = words after `normalise`:
- n == 1: `ok` iff hypothesis == reference after normalise, else CER <= 0.20 (metric `cer`).
- n 2..3: `ok` iff WER <= 0.34 (metric `wer`).
- n 4..8: `ok` iff WER <= 0.25.
- n >= 9: `ok` iff WER <= 0.20 AND CER <= 0.15 (record the larger relative violation as the error value).
Write the metric name AND the applied limit into the table (new column `limit`; keep old columns, add at the end; old tables stay readable).
Keep `evaluate()`'s return shape compatible; add the length rule in a small pure function `limit_for(ref_words)` so tests can pin it.

## 2. Keep the best take (never leave a worse retake as the final file)
After a retake round is verified: compare the new take's error with the best error among earlier takes of the same id (table rows, `best_error`).
If the new error is HIGHER than the best earlier one, swap: move the new wav to `_takes/<stem>.attempt<K>.wav` and move the best earlier take back
to the final path (find it by attempt number in `_takes/`). Never delete audio. Record `swapped=1` in a new last column. `tts_failed.tsv` stays as is
(`best_wer` already reports the best error). Idempotent: running verify twice must not swap twice (state = table rows + files).

## 3. Optional confidence (only if it is a clean change in `whisper_transcriber`, otherwise skip and say so in the report)
Record `avg_logprob` per clip (mean token log-prob from `generate(..., output_scores=True)` + `compute_transition_scores`) as extra column; no verdict change in this task.

## Tests (tests/test_tts_verify.py additions, no torch)
`limit_for` buckets at 1/2/3/4/8/9 words, 1-word exact vs CER 0.2, n>=9 needs both limits, explicit `--threshold` override, swap logic with fake files in tmp_path
(worse retake swapped back, better retake kept, idempotent second run), old tables without the new columns still load.

## Acceptance (agent/reports/iii8-verify-thresholds.md <= 25 lines: exact commands, rc, tails)
1. `/data/project/tf2hu/thirdparty/venv/bin/python -m pytest -q tests` rc 0.
2. `/data/project/tf2hu/thirdparty/venv/bin/python -m run.tts_verify --speaker heavy --limit 0` rc 0 (CLI smoke, no GPU).
