# WORK.md — outstanding work

## Tier 0 — Foundation and tooling

| # | What | Why |
|---|---|---|

## Tier 1 — Legacy method intel (`tf2datasetgen`)

| # | What | Why |
|---|---|---|

## Tier 2 — Game extraction into `input/`

| # | What | Why |
|---|---|---|
| T2.1 | Inventory all TF2 voice content: VPK index, sound paths, soundscripts, response rules, closecaption/localization files | Extraction must be driven by a complete, verifiable inventory |
| T2.7 | Baseline idempotency: reinstall original audio into a `tf/custom` sandbox and re-extract; expect byte-identical files | Proves the extract/install loop is lossless before any dubbing |
| T2.8 | Decide and record whether the 49 `sound/commentary` MP3s, five `sound/coach` WAVs and three `maps/*_commentary.txt` scripts outside the manifests are in dub scope | The inventory stops at the voice archive; a scope decided by omission is decided by accident, and only the owner can choose |
| T2.9 | Audit the non-VO audio in `tf2_sound_misc_dir.vpk` (3,229 entries) and clear each clip as non-speech or bring it into scope | "12,728 voice lines" is only an honest coverage claim if everything outside it is explicitly cleared, not assumed silent |

## Tier 3 — Research and selection

| # | What | Why |
|---|---|---|
| T3.1 | Build a Hungarian reference corpus and style guide: official localization (if any), community translations, character voice traits, humour conventions | Natural, in-character Hungarian needs a target style, not literal translation |
| T3.2 | Evaluate ASR/forced-alignment options on TF2 clips (e.g. WhisperX, whisper.cpp, MFA) with a fixed benchmark set | Accurate text↔audio alignment and back-checks are needed for QA |
| T3.3 | Evaluate Hungarian TTS / voice-cloning systems on the same fixed test set (quality, expressiveness, clone fidelity, speed, local operation) | This is the single highest-impact quality decision |
| T3.4 | Evaluate translation approaches (LLM prompting, glossary-constrained, human review loop) for humour and personality preservation | Literal translation would destroy the game's character |
| T3.5 | Research engine playback requirements and post-processing (sample rate, channels, loudness, ducking, compression, clipping) | Output must sit correctly in the game mix |
| T3.6 | Define objective quality metrics and a subjective listening protocol | "Done" needs measurable, repeatable acceptance criteria |
| T3.7 | Write decision records with measurements and rejected alternatives | Evidence-based selection, no inherited assumptions |

## Tier 4 — Pipeline components (game-agnostic)

| # | What | Why |
|---|---|---|
| T4.1 | Define the generic component interface and dataset manifest contract | Components must work on any conforming dataset, not just TF2 |
| T4.2 | Text ingestion and normalization component | Clean, consistent input for translation and alignment |
| T4.3 | Translation component with a pluggable backend | Allows model swaps and regression testing |

## Tier 5 — TF2 mapping bridge

| # | What | Why |
|---|---|---|
| T5.9 | Decide and record how MvM robot lines and competitive callouts are voiced relative to their base class: same profile, robot-variant profile, or separate profile | 4,041 MvM and 926 competitive lines are a third of the corpus and must not be improvised line by line |

## Tier 6 — Dubbing production

| # | What | Why |
|---|---|---|
| T6.1 | Complete the owner's review sign-off of the 12,006 imported Hungarian lines, speaker by speaker, for humour, register and character voice | Complete Hungarian coverage with preserved humour: a verified import proves the text arrived intact, not that it is good |
| T6.2 | Generate Hungarian voice lines per character | The actual dub |
| T6.3 | Per-line QA and regeneration loop | Catch mispronunciation, clipping, wrong tone early |
| T6.4 | Coverage proof: every extracted input line has a finalized output | No silent English remnants |
| T6.5 | Character continuity pass across the whole corpus | Avoid drifting voice/personality between batches |
| T6.6 | Final listening/spot-check protocol | Human-perceived quality is the real target |
| T6.9 | Resolve the 856 syllable-budget warnings across the eighteen corpora (Sniper 432, Scout 177, Engineer 101, Merasmus 68, Heavy 36, Demoman 26, Medic 9, Blutarch 3, Bot Worker 2, Pauling 1, Redmond 1) through timing QA and owner listening, shortening or retaking the rows that overrun their slot | A line that cannot fit its slot is clipped or rushed in game, and the warning is a measurement rather than a taste |
| T6.14 | Decide and, only if it earns it, implement the per-speaker accent direction in production: run the blind paired A/B that `qa/accent_directions.py --manifest` emits (40 trials, judged by ear after RVC conversion) and integrate only if the accented take wins on being audibly accented, not caricature, and stable take to take, then move the per-speaker table to `mapping/` and the composer to `pipeline/` so synthesis actually applies it | The direction channel is the only place a national colour can go, but an accent is legal by construction and unmeasured, so it is a post-first-output decision rather than a default: once the first full corpus is generated and tested in game it may turn out that RVC identity plus the Hungarian performance already carries the character, and then the accent is never needed at all |

## Tier 7 — Installment and round-trip

| # | What | Why |
|---|---|---|
| T7.4 | Round-trip proof: extract → install → re-extract and diff | Confirms structural and byte-level idempotency |
| T7.5 | In-game verification checklist | Only the running game proves the dub actually plays |

## Tier 8 — QA and feedback loop

| # | What | Why |
|---|---|---|
| T8.1 | Automated QA harness: duration, silence, clipping, loudness (LUFS), format, Hungarian ASR back-check | Catch defects at scale, not by ear only |
| T8.5 | Subjective QA rubric and sign-off | Final arbiter for spirit and humour |
