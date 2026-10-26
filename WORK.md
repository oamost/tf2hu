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
| T2.8 | Decide and record whether the 49 `sound/commentary` MP3s, five `sound/coach` WAVs and three `maps/*_commentary.txt` scripts outside the manifests are in dub scope | The inventory stops at the voice archive; a scope decided by omission is decided by accident, and only the owner can choose |

## Tier 3 — Research and selection

| # | What | Why |
|---|---|---|

## Tier 4 — Pipeline components (game-agnostic)

| # | What | Why |
|---|---|---|

## Tier 5 — TF2 mapping bridge

| # | What | Why |
|---|---|---|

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
| T6.15 | Retire the RVC voice-conversion stage: ship the Drama 3 voice as the production path, remove the RVC dependency from the runner, and prove a clean sample batch end to end | Owner decision of 2026-10-26, taken after measurement showed the stage destroys intelligibility (Whisper back-check 0.925 before conversion, 0.300 after, 0.559 at the best setting) while Drama 3 is already cloned from the character's own recorded clips; "keep RVC but fix it" is retained only as a fallback if the RVC-free path misses the quality bar |
| T6.16 | Gate every synthesized line on ASR intelligibility against its Hungarian text before it may reach output/, and re-derive the 178 lines already produced through the retired stage | The previous acceptance gate passed a take scoring 0.103 because it only measured loudness envelope, duration and clipping, so a whole class of failure could ship unnoticed |
| T6.17 | Make a rejected line actually retry: derive the sampling seed per attempt from the run seed and a recorded attempt count, and keep that count in the ledger, so a line the intelligibility gate refuses is re-rolled instead of reproduced bit-identically forever | Synthesis is deterministic for a fixed seed, so a rejected line regenerates the same take on every run and would sit pending for ever; the gate must be able to change its material, not just say no |

## Tier 7 — Installment and round-trip

| # | What | Why |
|---|---|---|

## Tier 8 — QA and feedback loop

| # | What | Why |
|---|---|---|
