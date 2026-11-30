# RVC pitch clamp (thin voices) and machine keep-English suggestions (2026-11-30)
- `rvc_sweep.estimate_pitch` landed on the +4 semitone clamp for 13/17 speakers; converted heavy is ~+10 st above the
  EN original (scout +5, pyro +6). This is the main cause of "thin" voices; fix the estimate before re-converting.
  Plan + measurements: `agent/tasks/gpu-next.md`; CPU A/B (Praat Change gender): `out/preview/thin_ab/`.
- `run.apply_review suggest-keep --speaker X --apply` writes keep_original fixes with status `suggested`
  (dashboard: yellow, EN audio, never auto-finalized). A reject reverts it (`revert-keep` step). Rule = nonspeech or
  pure interjection (owner pattern, 93 % precision); "ja/hé/hahó/na/puff" excluded (owner kept them Hungarian).
- Whisper transcripts do not reveal duplicated sentences (it collapses repeats): use word timestamps + speech rate.
