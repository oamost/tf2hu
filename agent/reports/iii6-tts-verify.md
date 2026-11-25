# iii6-tts-verify report

## What changed
- `run/tts_verify.py` (new): automatic Whisper intelligibility gate for the Drama 3 clips.
  - rows = `speech`+`rule=tts` of the speaker (reuses `run/tts_batch.py` helpers: `read_rows`,
    `is_speech_tts`, `output_path`, `append_tsv`, `write_tsv`, `SLUG`); a missing wav is counted, not an error.
  - `normalise`: NFC, lower case, `[...]`/`<...>` removed, punctuation/symbols -> word break, accents kept.
  - own Levenshtein WER (reference words); `< 3` reference words -> CER (spaces ignored) in the same `wer` column.
  - `state/tts_verify/<speaker>.tsv` appended (`id path ref_text hyp_text wer metric verdict attempt`), history kept;
    attempt = highest attempt seen + 1 (0 on the first pass).
  - `--emit-retry FILE`: bad ids with `attempt < --max-attempts`, plus `state/tts_failed.tsv`
    (`speaker id path best_wer`, best = lowest error so far) for the exhausted ones; audio is never deleted.
  - `whisper_transcriber()` factory (torch imported inside it): large-v3 `thirdparty/whisper-large-v3`, fp16,
    greedy `language="hu"`, DataLoader batches like `mapping/asr_english.py`. Transcriber is injectable.
- `tests/test_tts_verify.py` (new, 17 tests, fake batch transcriber, no torch): normalisation, WER/CER edges,
  verdicts on the threshold, selection/limit/missing, retry file + attempt counter, failed list, CLI guards.

## Acceptance
1. `/data/project/tf2hu/thirdparty/venv/bin/python -m pytest -q tests` -> **rc 0**; tail: `70 passed in 2.65s`.
2. **GPU reserved, not run** (RVC training ~11.6 GiB + owner may game; the spawner ordered no GPU work, which
   overrides the `< 12000 MiB` branch of the spec). Extra CLI smoke without GPU: `--speaker heavy --limit 0`
   -> rc 0, `speaker=heavy clips=0 ok=0 bad=0 mean_wer=0.000 threshold=0.4 attempt=0 missing=1369 metrics=-`.
   Note: the spec text and the retake rule disagree by one; implemented literally (`attempt < max-attempts`
   retried), i.e. takes 0..max-attempts are synthesised before a line counts as failed.
