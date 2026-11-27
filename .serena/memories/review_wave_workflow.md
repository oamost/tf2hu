# Review wave workflow (2026-11-27) - see agent/HANDOFF.md for the full version

- Owner reviews speaker by speaker in the dashboard (autosave, finals locked). On his report: `run.apply_review finalize --speaker X` (LLM-only), then handle rejects with
  `bash run/apply_review.sh X <round>` (plan/retext/keep/F5/Drama3 candidates/select/rvc/record); text-changing comments need `fix_work/X.r<N>.text_overrides.tsv` (+ also_f5.txt).
- States: grey open, orange note, red rejected, yellow fixed (re-listen), blue accepted, green+lock final. Listening counter = rounds; fix_log = round boundaries.
- Gotchas: F5 is silent for <1 s one-word lines with a forced duration; Whisper gate unreliable on short shouted words; `pkill -f` self-kill; GPU one job at a time (Drama 3 21 GB alone).
- Heavy done (763 final). Other 16 speakers + heavy MvM pending; mastering/encode/install need the owner's approval.
