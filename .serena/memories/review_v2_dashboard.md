# Review v2 (2026-11-30): reset + QA dashboard
- Review tables were reset (backup state/backup_review_reset_20261130_0226/review.db). keep-English rules live in
  mapping/keep_original.tsv (note "machine suggestion" = unconfirmed machine pick; apply_review.suggested_keeps reads it).
- review.html v2 plays only two variants: "en" (out/preview/review_en, levelled by run.review_en) and "hu" (the newest
  preview pack out/preview/tf2hu_hungarian_vo = 1:1 with the game). HU length from out/preview/src_current (symlink).
- Pass = HU played to the end with no flag (auto accept). Flags = verdict reject + tags (reason chips, "érzelemszegény",
  "magyar legyen"); apply_review.classify(comment, tags) maps them; F5 is abolished (step is a no-op).
- Played seconds: table listens2 (/api/listen, /api/listen-sums). Readiness: run.review_ready -> state/review/ready.json
  (isolator done, |pitch offset| <= 1.5 st from state/review/pitch_offsets.json, no F5 take, src_current/FROM_FINAL).
- Word risk: mapping/tts_lexicon.tsv (only respell+approved rows change TTS input) + run.word_flags -> word_flags.tsv.
- Second failure rule: apply_review.sh `reword` gate (exit 3) -> LLM writes 3 reworded tts_text variants per clip in
  fix_work/<sp>.r<N>.text_overrides.tsv; the 3 Drama 3 candidates of the round use them (one each).
