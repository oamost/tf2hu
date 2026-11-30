# gpu-next: GPU queue once the GPU is free (owner: do NOT start while another session holds it)

Prepared 2026-11-30 (CPU only). Order matters; one GPU step at a time (AGENTS.md).

## 1. Pitch / thin voice (RVC transpose), pilot first
- Finding: `state/rvc_params/*.json` has pitch +4 (the sweep clamp, `PITCH_LIMIT`) for 13/17 speakers.
  Measured converted-vs-EN median f0 (librosa yin, 40 clips/speaker, CPU):
  heavy +10.3 st, pyro +5.7, scout +5.2, mann_brothers +2.8, sniper +2.7, blutarch +2.6, pauling +1.9,
  administrator -1.8, soldier -3.2, the rest within +-1.5.
- Suspect `pipeline/rvc_sweep.py: estimate_pitch / reference_f0s` (check the f0 of the ORIGINAL clips: sample rate,
  octave errors on shouted lines). Fix it, add a test, then: new_pitch = old_pitch - round(measured offset), no +-4 clamp
  hit silently (log it).
- Pilot: heavy + scout, 20 clips each, rvc_batch into a temp root; measure f0 again (rmvpe) and give the owner an A/B
  (EN / current / new). CPU A/B already made with Praat "Change gender": `out/preview/thin_ab/` (A=EN, B=now,
  C=formant 0.94/0.97 only, D=pitch -6/-2 st + formant). The owner picks the direction.
- Re-converting a reviewed/finalized speaker changes delivered files (finals-check drift): only with the owner's
  explicit go-ahead; then `unfinalize` + timbre re-listen pass. Unreviewed clips: re-convert freely before review.
- Fallback for finalized clips: CPU post-process in mastering (parselmouth Change gender, pitch + formant), no re-review of words.

## 2. Machine pre-scan of not-yet-judged clips (before or alongside the owner's review)
- Duplicated sentence: Whisper text and duration did NOT find the 28 owner-flagged cases (Whisper collapses repeats;
  those clips were already fixed). Use word timestamps with `condition_on_previous_text=False` on the CURRENT converted
  clip + speech-rate check (core sec / chars vs speaker median >= 1.9) -> flag list.
- "Angolul mondja" (English-accent Hungarian): run `run.pron_check --scan-ok` (generic + Hungarian Whisper consensus,
  already in the repo) on the unreviewed speakers' current takes.
- Optional third ASR A/B (200 clips): nvidia/parakeet-tdt-0.6b-v3 or canary-1b-v2 (both list Hungarian, CC-BY-4.0,
  ~2-6 GB). Use disagreement (ROVER-style) only as a flag, never as a verdict.
- Flagged clips go to regeneration (apply_review drama3/f5) only if the owner has not accepted them.

## 2b. Pronunciation lexicon A/B (after word-lexicon-01 is merged)
- Finding (44k ASR transcripts): word-final "c" is right in only 27 % of takes (heard k 90x, cs 44x, g 23x):
  harminc, szanitéc, harc, nyápic... Also őrtorony 21 %, francba 35 %, férgek 36 %, őrgépágyú ~4 %.
- For every `mapping/tts_lexicon.tsv` row with respell candidates: Drama 3, 2 carrier sentences x each tts_form x 4 seeds
  (one speaker voice each, e.g. engineer + soldier), score with BOTH ASRs (generic + whisper-large-v3-hu); give the owner
  a short A/B page/folder; he approves -> status approved -> `common/tts_lexicon.apply` uses it in every new synthesis.
- `replace` rows (synonyms like szanitéc -> doki) change the line: owner approval per word.
- Then regenerate the affected not-yet-accepted clips; accepted/finalized ones only with the owner's explicit go-ahead
  (`state/review/suspect_accepted.tsv` = rough CPU list, noisy: names and ASR spelling inflate it; re-check with both ASRs).

## 3. Owner's review waves
- 198 open rejects now (administrator 72, sniper 43, soldier 41, demoman 21, engineer 10, spy 8, pauling 3) + new waves:
  `bash run/apply_review.sh <speaker> <round>` per speaker. No retry cap (owner: Drama 3 sometimes needs many seeds).
- Machine keep-English suggestions (621 clips, status `suggested`, yellow): rejected ones are reverted by the
  `revert-keep` step of apply_review.sh; accepted ones finalize as keep_original.

## 4. Missing / silent takes, then preview rebuild
- ENGIN-0483 (no take), 5 near-silent takes (SCOUT-0676, SCOUT-1081, SCOUT-0534, MEDIC-0416, MERAS-0128): F5 or D3 retry.
- Then `python -m run.preview_master` (CPU) + encode_final with `out/preview/lines_v4.tsv` regenerated from the new lines.tsv
  (copy -> tts relabel) + install (owner asked: move old to backup, copy new).
