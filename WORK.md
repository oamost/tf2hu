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
| T6.22 | Test whether simply raising the reference count is the real identity lever: replicate `base3` versus `ref5` on a pre-registered second speaker (Medic or Scout) with the same fixed-line, matched-seed, line-clustered design, and adopt a per-speaker reference count only if the gain replicates | The confirmatory test rejected spectral selection (`sim5-A`) but its own numbers put five plain references level with it at 0.156210 versus 0.156044, and both above three references (0.128201). That makes reference *count* the live hypothesis, not reference *selection* - but it was not pre-registered in that test, the paired ref5-minus-base3 interval (+0.0278, CI [+0.0043, +0.0506]) is a post-hoc read of the same 24 lines, and the five-reference pack also carries more total reference audio (19.7 s versus 17.4 s), so it needs its own frozen replication before it touches production |
| T6.23 | Add a duration-ratio guard to the runner beside the intelligibility gate: reject a take whose duration against its English original is >= 2.5x (runaway) or < 0.35x (truncated), keep the 1.6-2.5x band for human review rather than automatic rejection | Measured on the 237-take review set, 10 takes run away and 5 are cut short, and the failure is unambiguous rather than stylistic: DEMOM-0235 "Ha!" produced 6.7 s at 10.5x the source, ENGIN-0270 "Balra!" 5.9 s at 6.6x, SPY-0033 23.8 s against 6.3 s. Runaway generation also drags ASR down, so it is the cheapest objective defect signal we have, needs no GPU, and would have caught five of the seventeen suspects without the owner's ear |

| # | What | Why |
|---|---|---|
| T6.1 | Complete the owner's review sign-off of the 12,006 imported Hungarian lines, speaker by speaker, for humour, register and character voice | Complete Hungarian coverage with preserved humour: a verified import proves the text arrived intact, not that it is good |
| T6.2 | Generate Hungarian voice lines per character | The actual dub |
| T6.3 | Per-line QA and regeneration loop | Catch mispronunciation, clipping, wrong tone early |
| T6.4 | Coverage proof: every extracted input line has a finalized output | No silent English remnants |
| T6.5 | Character continuity pass across the whole corpus | Avoid drifting voice/personality between batches |
| T6.6 | Final listening/spot-check protocol | Human-perceived quality is the real target |
| T6.9 | Resolve the 856 syllable-budget warnings across the eighteen corpora (Sniper 432, Scout 177, Engineer 101, Merasmus 68, Heavy 36, Demoman 26, Medic 9, Blutarch 3, Bot Worker 2, Pauling 1, Redmond 1) through timing QA and owner listening, shortening or retaking the rows that overrun their slot | A line that cannot fit its slot is clipped or rushed in game, and the warning is a measurement rather than a taste |
| T6.14 | Decide and, only if it earns it, implement the per-speaker accent direction in production: run the blind paired A/B that `qa/accent_directions.py --manifest` emits (40 trials, judged by ear on raw Drama 3 output) and integrate only if the accented take wins on being audibly accented, not caricature, and stable take to take, then move the per-speaker table to `mapping/` and the composer to `pipeline/` so synthesis actually applies it | The direction channel is the only place a national colour can go, but an accent is legal by construction and unmeasured, so it is a post-first-output decision rather than a default: once the first full corpus is generated and tested in game it may turn out that the Hungarian performance already carries the character, and then the accent is never needed at all |
| T6.15 | Prove the RVC-free voice path end to end on a bounded sample batch: synthesize it, gate it for intelligibility, match each line's loudness to its English original, and put it in front of the owner's ear before any bulk production starts | The retirement of the conversion stage is committed in the runner and the ledger, but until a batch passes both the gate and the owner's ear the decision is unevidenced in audio, and the owner's ear is the only oracle for whether the voice actually sounds like the character |
| T6.16 | Re-derive the 178 lines already produced through the retired conversion stage, so `output/` holds no take that went through it | Those are the files the owner rejected by ear, and they were produced by the stage measured to destroy intelligibility (Whisper back-check 0.925 before conversion, 0.300 after); their ledger entries are pending again, so they are rebuilt rather than left in place |
| T6.20 | Review every production speaker across all of that speaker's delivery types (statement, question, battlecry, long line, laugh/nonverbal) rather than on a few statements, and turn the owner's flags into defect classes with named fixes | A voice that holds up on a plain statement can fall apart on a battlecry or a laugh, so a review that never varies delivery measures the easy half of the corpus |
| T6.21 | Decide whether speaker identity becomes an acceptance gate alongside intelligibility, and at what per-speaker floor, now that `qa/identity_check` can measure it reproducibly | Intelligibility alone can ship a clear voice that no longer sounds like the character, which is the one failure the owner notices immediately; the floor has to be chosen from measured real-voice calibration, not invented |

## Tier 7 — Installment and round-trip

| # | What | Why |
|---|---|---|

## Tier 8 — QA and feedback loop

| # | What | Why |
|---|---|---|
