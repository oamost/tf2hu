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
| # | What | Why |
|---|---|---|
| T6.1 | Complete the owner's review sign-off of the 12,006 imported Hungarian lines, speaker by speaker, for humour, register and character voice | Complete Hungarian coverage with preserved humour: a verified import proves the text arrived intact, not that it is good |
| T6.2 | Generate Hungarian voice lines per character | The actual dub |
| T6.3 | Per-line QA and regeneration loop | Catch mispronunciation, clipping, wrong tone early |
| T6.4 | Coverage proof: every extracted input line has a finalized output | No silent English remnants |
| T6.5 | Character continuity pass across the whole corpus | Avoid drifting voice/personality between batches |
| T6.6 | Final listening/spot-check protocol | Human-perceived quality is the real target |
| T6.9 | Resolve the 856 syllable-budget warnings across the eighteen corpora (Sniper 432, Scout 177, Engineer 101, Merasmus 68, Heavy 36, Demoman 26, Medic 9, Blutarch 3, Bot Worker 2, Pauling 1, Redmond 1) through timing QA and owner listening, shortening or retaking the rows that overrun their slot | A line that cannot fit its slot is clipped or rushed in game, and the warning is a measurement rather than a taste |
| T6.14 | Fix the per-speaker accent direction's *strength*, now that the channel itself is decided and on by default: run the blind paired A/B that `qa/accent_directions.py --manifest` emits (40 trials, judged by ear on raw Drama 3 output) to settle subtle versus strong, decide whether Demoman's provisional Scottish prefix stands, and check stability take to take; the composition already exists and `run/generate_dub.py` applies it to every line of the four accented speakers unless `--no-accents` is passed | Owner ruling 2026-10-26: the accent is part of the character, so this is no longer a post-first-output decision and the earlier framing that the accent might never be needed is dead. The plain count of what it now covers: medic 654, heavy 1,411, spy 897 of 899 (two Scout-impersonation exceptions stay bare) and demoman 950 lines, **3,912** of 12,006. The owner's own note on `MEDIC-0301` - "accent missing too" - is the direct evidence that the ear expects it. What is still unmeasured is strength and stability: a heavy prefix slides into caricature and drifts between takes, and that is worse than no accent at all, so it is settled by listening rather than by default |
| T6.15 | Prove the winning post-reframe voice path end to end on the 60 non-dropped benchmark cards (blocked until T6.27 and T6.28 settle whether production uses delivery-matched Drama 3 alone, RVC, or two-pass RVC-conditioned references): synthesize it, gate it with the calibrated T6.29 verifier, match each line's loudness to its English original, and put it in front of the owner's ear before bulk production starts | The 65-card register sweep failed 75% (49/65 bad; 46/60 non-dropped bad, 87% on identity), so proving the old RVC-free path as-is is superseded by the owner-mandated strategy re-frame; no bulk or patch generation starts until the re-framed path passes both the calibrated verifier and the owner's ear on the same benchmark cards |
| T6.16 | Re-derive the 178 lines already produced through the retired conversion stage once the re-framed production voice path (T6.27/T6.28) is settled (blocked until then; do not regenerate 178 lines through a path that is about to change) | Those are the files the owner rejected by ear, and their ledger entries are pending again, but regenerating them before the strategy re-frame settles the voice path would waste GPU time on takes that will be replaced when the full corpus is regenerated |
| T6.20 | Re-evaluate all 18 production speakers on the 65-card (60 non-dropped) register-sweep benchmark (`qa/owner_feedback_2026-10-26.tsv`) after the re-framed voice path, data fixes and MvM/mask FX land, comparing directly against the Round 1 baseline (16 ok / 49 bad; 14 ok / 46 bad non-dropped across 17 defect classes) | Round 1 of the all-delivery review is complete and parsed into defect classes (identity 86%, emotion 51%, fx_robot 10%, pronunciation 10%, volume 8%, laugh 6%, nonverbal_contract 6%, translation 6%, whisper_misapplied 6%); keeping the exact same card IDs makes "day and night" measurable against prior human labels rather than a fresh impression |
| T6.21 | Calibrate and enforce speaker identity as a hard acceptance gate alongside intelligibility, with a per-speaker floor derived from real-clip disjoint-halves calibration (`qa/identity_check.py`) and validated against the 40/46 identity failures in the owner's benchmark | Identity is 86% of the failure mass in the 65-card sweep (and 100% of failures on Engineer, Medic, Merasmus and Sniper), while `identity_score` was previously computed on only 12 of 237 takes; without a calibrated per-speaker identity gate, the runner ships voices that do not sound like the character |
| T6.22 | Test whether simply raising the reference count is the real identity lever: replicate `base3` versus `ref5` on a pre-registered second speaker (Medic or Scout) with the same fixed-line, matched-seed, line-clustered design, controlling for total reference duration, and adopt a per-speaker reference count only if the gain replicates | The confirmatory test rejected spectral selection (`sim5-A`) but its own numbers put five plain references level with it at 0.156210 versus 0.156044, and both above three references (0.128201). That makes reference *count* (or duration) the live hypothesis, not spectral selection — but it was post-hoc on the same 24 lines and confounds count with total duration (19.7 s vs 17.4 s), so it needs a frozen replication |
| T6.23 | Add a duration-ratio guard to the runner beside the intelligibility gate: reject a take whose duration against its English original is >= 2.5x (runaway) or < 0.35x (truncated), keep the 1.6-2.5x band for human review rather than automatic rejection | Measured on the 237-take review set, 10 takes run away and 5 are cut short, and on the 65-card benchmark a >2x cut catches 12% of failures at 100% precision (6 bad, 0 ok). It is the cheapest objective defect signal we have and needs no GPU |
| T6.24 | Introduce a `drop` verdict for pure nonverbal lines and remove them from `output/`, the install map, the coverage accounting (`EXPECTED_FILES`, `carry_available`) and the QA carry checks, so the game keeps its own audio for those files: the 722 currently `carry` records (717 with empty English text plus 5 `sfx` records such as `burp02.mp3`) and the 80 translated lines whose English is nothing but a sound description ("Short laugh", "Evil Laughter 3", "laughs a hearty laugh"), which must be audited line by line before they move | Owner ruling 2026-10-26, verbatim: nonverbals are dropped, not carried. That reverses the earlier policy of copying the English file through. The cost of the old policy is measured: the sweep verbalised `Short laugh` into `Ha!` and produced 6.7 s against a 0.63 s source, 10.5x, the worst take in the 237 and one of the three the owner flagged as a contract breach. Dropping is also the honest output — the sound is language-neutral, so the game's original file is already correct and the overlay should say nothing about it — and it removes 722+ files from the install surface |
| T6.25 | Add the robot voice stage for MvM lines, which is 3,740 of the 12,006 translated lines (31%), plus the masked voice stage for Pyro (252 lines): reproduce the pitch shift and character FX baked into the English source instead of leaving it to the engine, deriving the MvM target per line as f0(english original) / f0(speaker normal baseline) rather than one constant, handle the 1,305 giant (`_m_`) lines separately because they sit lower still, and validate the MvM chain against the 2,438 same-name plain/MvM pairs before it touches production | Owner ruling by implication 2026-10-26: the defects found in the 65-sample sweep apply globally. Measured: `mvm/norm/` median F0 159.8 Hz, `mvm/mght/` 104.3 Hz, ordinary lines by the same speakers 230.2 Hz, and the soundscript sets `PITCH_NORM`, so the robot character is in the file, not applied by the engine. We replace that file, so 3,740 lines currently ship sounding human where the game expects a robot — a third of the dub, and the reason DEMOM-0719, SOLDI-0183, SOLDI-0534, SPY-0119 and SNIPE-0152 were charged with "lack robot voice" (and PYRO-0050, PYRO-0166 with missing mask muffled FX) |
| T6.26 | Audit and fix the corpus-wide data and routing defects exposed by the 65-line sweep across all 12,006 lines: (a) the `MERAS-0207` Bombinomicon speaker-routing bug, (b) the 42 `[whispering]` tags (all five sampled cards failed, three whispering where the English shouts), (c) the 80 translated pure nonverbals (`Short laugh`, `Evil Laughter 3`, etc.), (d) interjection borrowings like `MEDIC-0025` (`aus aus` → `gyerünk! gyerünk!`), and (e) a pronunciation lexicon derived from corpus-wide/237-take ASR disagreements rather than guessed | Owner statement 2026-10-26: the issues found in the sample apply globally, so patching 65 cards would leave the same defects on 12,006 lines. All five are deterministic text/mapping work, need no GPU, can complete in parallel before the voice path settles, and eliminate entire defect classes regardless of which synthesis strategy wins |
| T6.27 | Re-frame the voice-line production strategy around delivery-matched reference conditioning (H1): classify line `delivery` metadata into the seven performance registers, select per-line conditioning references from matching registers of the same speaker (including MvM vs plain pools), and run a pre-registered paired experiment against the content-blind per-speaker reference pack (`mapping/reference_set.py`) with matched seeds, line-clustered bootstrap CIs, identity/verifier scoring and blind owner listening | Identity (86%) and emotion/register mismatch (51%) dominate the 65-card sweep because 41 of the 54 current production reference clips have no tag at all and only 1 has `[laughs]` (Bombinomicon, who scored 2/3 ok). Conditioning a diabolical laugh (`ADMIN-0726`) or whispered/urgent line on flat announcements starves Drama 3 of both register and character identity |
| T6.28 | Re-evaluate the 18 trained RVC v2 models (`/prod/audiomodels/tf2hu/<speaker>/`) on *clean* Drama 3 input in a pre-registered multi-speaker test: compare raw Drama 3 against RVC (`index_rate` ∈ {0.5, 0.75}, F0 method variants) and two-pass RVC-conditioned Drama 3 references across 24+ fixed lines (Administrator + zero-pass speakers such as Medic/Engineer), stating the ECAPA feature-replay caveat and gating on both intelligibility preservation and blind owner preference | Owner mandate 2026-10-26: re-evaluate RVC properly because the 18 models are already trained and paid for, and the earlier RVC retirement was measured on already-bad Drama 3 audio while identity mismatch (86% of failures) is the exact problem RVC was trained to solve |
| T6.29 | Research, implement and benchmark a multi-signal QA verifier calibrated against the owner's 60 non-dropped ground-truth verdicts in `qa/owner_feedback_2026-10-26.tsv`: combine per-speaker ECAPA identity (`qa/identity_check.py`), duration/speaking-rate ratio and loop/repetition detection, acoustic alignment/confidence (`avg_logprob`, `no_speech_prob`, multi-decoder or forced alignment), and lexicon/proper-noun checks to reach AUC >= 0.85 with reported confusion matrices, precision, recall and human-readable rejection reasons | Today's `asr_similarity` gate scores AUC 0.406 against the owner's ear (worse than a coin flip) and passes 40 of 49 condemned takes. Without a verifier that hears identity, pacing, loops and garbled phonetics on CPU, automated gating cannot protect `output/` at 12,006-line scale |

## Tier 7 — Installment and round-trip

| # | What | Why |
|---|---|---|

## Tier 8 — QA and feedback loop

| # | What | Why |
|---|---|---|
