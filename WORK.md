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
| T6.3 | Complete per-line QA and regeneration on actual production takes after the voice path is settled. Non-finite verifier metrics now fail closed; retry seeds, rejected-take isolation and atomic output replacement are tested. These engineering guards do not prove the generated corpus passes the calibrated verifier or the owner's ear | Catch mispronunciation, clipping, wrong tone early |
| T6.4 | Prove finalized, QA-accepted coverage of all **11,933 active synthesis targets**, with the **795 deliberate drops** explicitly accounted for across the 12,728 extracted files (currently zero carry). The corrected `qa/dub_qa_loop.py` inventory check rejects missing, empty, non-regular, symlinked and unknown-verdict outputs; file availability is not acceptance. Current inventory is **0 synthesized, 11,933 pending**, so final coverage remains open | No silent English remnants |
| T6.5 | Character continuity pass across the whole corpus | Avoid drifting voice/personality between batches |
| T6.6 | Complete the final listening/spot-check protocol using one Hungarian take plus the English original per card and explicit `ok` approval only. Duplicate/malformed IDs are rejected and newly rendered pages namespace saved feedback by local audio bytes and card identity. Still connect exports to durable git-tracked, audio-bound owner judgments; browser storage alone is not sign-off, and an already-generated static page cannot detect later audio replacement | Human-perceived quality is the real target |
| T6.9 | Resolve the syllable-budget warnings that remain after the nonverbal drop, re-measured rather than inherited: `qa/verify_translation.py` now reports **14** (Heavy 10, Medic 3, Pauling 1), of which 11 are stretched-scream artefacts of the counter (`Raaaaaaaaagh!`, `Csapaaaat, csapaaaat!`) and 3 are genuine short-slot risks — `HEAVY-1275` “Három” 2/1 (**0.399813 s**), `MEDIC-0605` “Három!” 2/1 (**0.321438 s**), `PAULI-0197` “Piró? Pauling.” 5/4 (**0.896188 s**). These original durations are independently re-probed and match `mapping/train_manifest.tsv`; resolve spoken fit through audio timing QA once the voice path is settled and re-run the verifier so the count cannot silently regress. Do not globally collapse repeated vowels or revise translations to silence counter artefacts | The inherited “856 warnings” figure was a pre-T6.24 account and is stale; the current budget table measures 14, so most of the work this row described no longer exists and the remainder is three short slots, not a corpus-wide rewrite |
| T6.14 | Settle the per-speaker accent direction's strength by generating and listening to the corrected **40 subtle-versus-strong raw-Drama-3 pairs** from `qa/accent_directions.py --manifest`; decide whether Demoman's provisional Scottish prefix stands and check stability take to take. Request construction, exact prompt pairing, fixed seed 42, unchanged reference packs and target-reference exclusion are now tested (T6.34); this is not a listening result. Preserve one Hungarian take plus English per owner-facing card and explicit `ok` approval only. Production directions remain subtle and on by default unless `--no-accents` is passed | Owner ruling 2026-10-26: the accent is part of the character, so this is no longer a post-first-output decision and the earlier framing that the accent might never be needed is dead. The plain count of what it now covers: medic 654, heavy 1,411, spy 897 of 899 (two Scout-impersonation exceptions stay bare) and demoman 950 lines, **3,912** of 12,006. The owner's own note on `MEDIC-0301` - "accent missing too" - is the direct evidence that the ear expects it. What is still unmeasured is strength and stability: a heavy prefix slides into caricature and drifts between takes, and that is worse than no accent at all, so it is settled by listening rather than by default |
| T6.15 | Prove the winning post-reframe voice path end to end on the 60 non-dropped benchmark cards (blocked until T6.32 settles whether production uses raw delivery-matched Drama 3 or retrained RVC): synthesize it, gate it with the calibrated T6.29 verifier, match each line's loudness to its English original, and put it in front of the owner's ear before bulk production starts | The 65-card register sweep failed 75% (49/65 bad; 46/60 non-dropped bad, 87% on identity), so proving the old RVC-free path as-is is superseded by the owner-mandated strategy re-frame; no bulk or patch generation starts until the re-framed path passes both the calibrated verifier and the owner's ear on the same benchmark cards |
| T6.16 | Re-derive the 178 lines already produced through the retired conversion stage once the re-framed production voice path (T6.32) is settled (blocked until T6.32 settles the voice path; do not regenerate 178 lines through a path that is about to change) | Those are the files the owner rejected by ear, and their ledger entries are pending again, but regenerating them before the strategy re-frame settles the voice path would waste GPU time on takes that will be replaced when the full corpus is regenerated |
| T6.20 | Re-evaluate all 18 production speakers on the 65-card (60 non-dropped) register-sweep benchmark (`qa/owner_feedback_2026-10-26.tsv`) after the re-framed voice path, data fixes and MvM/mask FX land, comparing directly against the Round 1 baseline (16 ok / 49 bad; 14 ok / 46 bad non-dropped across 17 defect classes) | Round 1 of the all-delivery review is complete and parsed into defect classes (identity 86%, emotion 51%, fx_robot 10%, pronunciation 10%, volume 8%, laugh 6%, nonverbal_contract 6%, translation 6%, whisper_misapplied 6%); keeping the exact same card IDs makes "day and night" measurable against prior human labels rather than a fresh impression |
| T6.22 | Test whether raising reference count is the real identity lever using the already-frozen Medic/Scout duration-controlled replication, not a newly invented benchmark: Agent Memory records 24 lines per speaker, seeds 42/43, disjoint selection/scoring pools and design SHA-256 `abeab3c3eac86026054a9a13d5691a133635d1fabf30a4b0eeb1aba7e04e9565`. Recover that existing design into tracked source after owner authorization to inspect its `bin/` artifact, verify the frozen inputs, synthesize and score the matched-duration contrasts with line-clustered analysis, and adopt a per-speaker reference count only if the gain replicates | The confirmatory test rejected spectral selection (`sim5-A`) but its own numbers put five plain references level with it at 0.156210 versus 0.156044, and both above three references (0.128201). That makes reference *count* (or duration) the live hypothesis, not spectral selection — but it was post-hoc on the same 24 lines and confounds count with total duration (19.7 s vs 17.4 s), so it needs a frozen replication |
| T6.27 | Close the delivery-matched reference experiment (H1) with the owner's ear: the pre-registered 36-line paired test is measured and null, so what remains is the owner's verdict on `bin/staging/reframe_h1_rvc/single_listen.html` — one take per line with the original English alongside, where only cards marked `ok` count as fine (the 12 owner-known benchmark cards, delivery-matched raw Drama 3) — followed by a decision to adopt or retire register-matched references; do not adopt on the objective metrics alone | The paired line-clustered CIs are null on every metric (`reg3 − base3` similarity −0.0119 [−0.0715, +0.0450], identity −0.0046 [−0.0394, +0.0314], negative-control margin −0.0072, asr_pass −0.0417), so H1 has no measurable gain on 36 lines, and it has neither been shown harmful nor been tested on the emotion axis it targets — only listening can settle adoption |
| T6.32 | Retrain the remaining 17 RVC speaker models from the official RVC v2 48k pretrained generator/discriminator (`thirdparty/rvc/assets/pretrained_v2/f0G48k.pth`, `f0D48k.pth`), using the accepted Administrator proof as the gate: each model must round-trip its own training clips at ≥0.80 mean ASR similarity and held-out clips at ≥0.75 with envelope correlation ≥0.50 at `index_rate=0`, then replace the models in `/prod/audiomodels/tf2hu/` and re-score the same 240-take H1/RVC comparison before any voice-path decision. Recovery uses tracked `run/rvc_retrain.py` and `qa/rvc_roundtrip.py`; the monitored 16-speaker queue excludes recovered Administrator and Bombinomicon training. **Revalidate every resulting model with frozen seed 42 before acceptance:** the existing queue retains its legacy loaded protocol. Seeded inference and the complete five-clip Bombinomicon gate now repeat identically (train **0.848926**, holdout **0.877272**); rejected/error verdict history is retained, and same-model revalidation does not repeat training. A subsequent CUDA-OOM validation attempt is an execution error, not a quality verdict. Resolve Bot Worker's **zero held-out clips** without waiving its gate; external-training source/runtime fingerprinting needs a versioned migration that preserves completed training. Exact comparison replay also needs its frozen design recovered into tracked source with owner authorization to inspect the existing `bin/` artifact; do not invent a replacement benchmark | Administrator's 40-epoch proof fine-tune passes the frozen gate (train idx0 **0.8571**, holdout idx0 **0.9516**, envelope 0.90–0.96) where the from-scratch model scored train 0.402 and holdout 0.531, so the training defect is fixed and only the remaining speakers plus the comparative re-score are outstanding; until that re-score, RVC still stays out of the shipped path |

| T6.38 | Resolve the rejected Pyro and Merasmus RVC candidates without weakening the acceptance gate: revalidate the same retained checkpoints and frozen clips at seed 42, distinguish masked/short-source ASR ambiguity from actual model failure, then make one evidence-based training/data correction at a time if needed. CPU results are diagnostic, not GPU production acceptance. The 2026-10-27 session status check finds **11/18 pretrained fine-tunes completed or recovered**: nine canonical models plus retained Pyro/Merasmus candidates; seven speakers still have only older models. **No training or validation process is running.** All 18 canonical weight hashes match provenance, but this is not seeded acceptance: four canonical passes explicitly record `legacy-unseeded`, four omit protocol, and Bombinomicon's latest attempt is an execution error. Pyro/Merasmus remain unaccepted. Before resuming, resolve the checkpoint-destructive `--fresh` retry path and Pyro candidate's malformed JSON provenance without discarding checkpoints or diagnostic history | Explicit owner instruction to resolve Pyro and Merasmus; a failed quality gate requires investigation and a controlled retry, not silent retirement, arbitrary threshold relaxation or repeated identical training |

## Tier 7 — Installment and round-trip

| # | What | Why |
|---|---|---|

## Tier 8 — QA and feedback loop

| # | What | Why |
|---|---|---|
