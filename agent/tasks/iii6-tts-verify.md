# Task iii6-tts-verify: Whisper intelligibility gate for the Drama 3 clips (README III.4/P.3, automatic QA, no listening)

Notes file: agent/notes/iii6-tts-verify.md (max 40 lines, not committed). Repo /project/tf2hu. Commit, do NOT push. Code/comments/commits in English.
Needs task iii5-tts-batch finished first (read `run/tts_batch.py`, its report, and the files it writes: `paths.TTS/<speaker>/...wav`,
`paths.STATE/timing_report.tsv`). Python: project venv `/data/project/tf2hu/thirdparty/venv/bin/python` for pure logic/tests;
the real run needs torch + transformers: `/data/project/tf2hu/thirdparty/rvc_env/bin/python` (Whisper large-v3 at `thirdparty/whisper-large-v3`,
model of `mapping/asr_english.py` is the pattern to copy: batching, fp16, DataLoader). Whisper needs ~9.6 GB VRAM; it runs ALONE (never next to Drama 3).

## Goal: `run/tts_verify.py`, CLI `python -m run.tts_verify --speaker S [--lines TSV] [--threshold 0.4] [--limit N] [--max-attempts 3]`
For every accepted TTS clip of the speaker (rows of `lines.tsv` category=speech, or `--lines`):
1. Transcribe the generated wav with Whisper `language="hu"`, `task="transcribe"`, greedy, fp16.
2. Reference text = the row's `hungarian` column normalised the same way as the transcript: lower case, remove `[...]` tags and `<...>` markup,
   strip punctuation, collapse spaces, NFC, keep Hungarian accents (no accent folding).
3. WER = word edit distance / reference words (own implementation, no new dependency). For references with < 3 words use CER instead.
4. Write `paths.STATE/tts_verify/<speaker>.tsv`: `id path ref_text hyp_text wer metric verdict attempt` (verdict `ok` if error <= threshold, else `bad`).
5. Print a summary (clips, ok, bad, mean WER, bad list head).
6. Retry loop helper `--emit-retry FILE`: write the ids with verdict `bad` and attempt < max-attempts, one per line, for
   `python -m run.tts_batch --speaker S --only-ids FILE --attempt K` (attempt counter = highest attempt seen + 1). Ids that are still `bad` after
   max-attempts are written to `paths.STATE/tts_failed.tsv` (`speaker id path best_wer`) and left in place, never deleted.
Clips whose rule is not `tts` are not touched.

## Tests (tests/test_tts_verify.py, no torch, project venv): normalisation, WER/CER edge cases (empty hyp, tags only, accents), verdicts at the threshold,
retry-file logic and the attempt counter, failed-list after max attempts. Inject the transcriber as a function parameter.

## Acceptance (agent/reports/iii6-tts-verify.md, <= 25 lines: exact commands, rc, tails)
1. project-venv `pytest -q tests` rc 0.
2. If `nvidia-smi --query-gpu=memory.used --format=csv,noheader` < 12000 MiB: run under rvc_env python on the pilot clips
   (`--speaker heavy --lines /data/project/tf2hu/state/pilot/lines.tsv`; wavs already in `/data/project/tf2hu/tts/heavy/`) rc 0, report the 10 WERs and the verdicts.
   Otherwise report "GPU busy, not run" and the unit-test result only.
