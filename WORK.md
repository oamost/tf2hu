# WORK.md — outstanding work

## Tier 0 — Foundation and tooling

| # | What | Why |
|---|---|---|
| T0.15 | Implement `run/run.sh` and its orchestrator modules: environment and dependency detection, automatic game discovery, one shared check module used by both bootstrap and preflight, and the deterministic Qwen on/off switch | A fresh clone must become working through one no-argument entrypoint, and checks must not be duplicated |
| T0.16 | Implement the content-addressed ledger in `state/tf2hu.db` and the closed ASCII workflow graph (`FORCED` / `ON` / `OFF` / `BLOCKED`, honest reasons, double-confirmed force-rebuild) | Staleness must be derived from hashes, never hand-maintained, and the menu must never lie |
| T0.17 | Implement the detached runner and the attaching viewer with a live log pane, surviving terminal close and SSH loss, with a non-TTY plain fallback | The owner both watches runs live and leaves for hours; both must work from one terminal |
| T0.18 | Implement the bootstrap dependency installer: resumable, checksum-verified, offline-safe, confined to `thirdparty/`, never implicit mid-run | Missing dependencies must be fixable without manual steps or surprise multi-GB downloads |
| T0.24 | Design and freeze the catalog schema in `schema.sql`: `line`, `speaker`, `class`, `voice_profile`, `context`, `translation`, `glossary`, `pronunciation`, `model`, `take`, `qa_run`, `qa_result`, `install_map`, `run`, `step_run`, `dependency` | Every later component depends on stable identities and hashes; the schema is the contract the runner, loader and QA build on |
| T0.28 | Agree and record the shared component contracts and exclusive file scopes for the pinned Drama 3 adapter, the RVC stages and the remaining foundation work before any concurrent implementation | Parallel agents share one checkout; an unagreed interface or an overlapping write scope turns parallelism into corruption |
| T0.29 | Adopt the `gpu-unlock` kernel module on the RTX 3090 Ti: pin the source under `thirdparty/`, build the DKMS package with its firmware, wire it into the initramfs ahead of `nvidia`, and after a cold boot verify that the speed selectors are written, that RVC training and local Qwen inference actually get faster, and that no `Xid`/`NVRM` error appears | The 3090 Ti is the only accelerator and this module doubles the FP16/BF16 FMA issue rate, but the gain is capped by the 450 W power limit and only helps compute-bound phases, so the change must be measured and reversible rather than assumed |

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
| T3.8 | Drama 3 self-host feasibility spike: load the highest-precision GGUF that fits 24 GB VRAM plus CPU expert layers, then measure peak memory, real-time factor, Hungarian pronunciation, cross-lingual identity against the original character clips, take-to-take variance, build-format and duration behaviour, and reference-count sensitivity (1 vs 3 vs 5) | The engine choice is made, but no evidence exists that Drama 3 speaks Hungarian well or keeps an English character's identity in Hungarian, and the only runtime that fits is an untested community build; the whole 12,668-line commitment rests on this |
| T3.9 | Build the spike's blind listening set: up to five stimuli per voice owner, chosen for the edge cases the text and filename reveal (question, plain statement, yell or battle cry, laugh or other non-verbal, and one long line), including non-word voices such as Pyro | The spike must exercise every speaker, not a sample of classes; identity drift in the rare voices otherwise surfaces only after the whole batch is generated |

## Tier 4 — Pipeline components (game-agnostic)

| # | What | Why |
|---|---|---|
| T4.1 | Define the generic component interface and dataset manifest contract | Components must work on any conforming dataset, not just TF2 |
| T4.2 | Text ingestion and normalization component | Clean, consistent input for translation and alignment |
| T4.3 | Translation component with a pluggable backend | Allows model swaps and regression testing |
| T4.4 | Voice synthesis component with per-speaker profiles | Core dubbing engine |
| T4.5 | Timing/alignment and duration-fitting component | Preserve pacing, avoid clipped or overlong lines |
| T4.6 | Audio mastering and format-conversion component | Consistent, engine-ready output |
| T4.7 | Package/install-emitter component (target layout supplied by mapping) | Keeps game layout knowledge out of the pipeline |
| T4.8 | Orchestrator with resume, caching and deterministic reruns | 12k+ lines require restartable, efficient processing |
| T4.9 | Unit and integration tests on synthetic fixtures | Prove components without depending on the game |
| T4.10 | Prepare pipeline infrastructure for actual per-speaker RVC training, producing learned weights and persistent provenance | Owner requests distinct learned character identities, not merely reference packs; trained models and provenance must outlive runs outside the repository |
| T4.11 | Prepare a game-agnostic RVC conversion component that applies the selected character's learned model to Drama 3 Hungarian audio, with explicit identity and performance-preservation QA | The owner agreed that Drama 3 supplies the Hungarian performance and trained RVC supplies the final identity; conversion must not sacrifice pronunciation, emotion or TF2 vibe |
| T4.12 | Prove RVC training capability on this host before any production training: an isolated locked environment, the real training command, exported-weight loading, resource fit, and outputs and logs confined to the repository and `/prod/audiomodels/tf2hu` | Selecting a backend is not evidence that it trains here; a half-working trainer would burn GPU days and yield unusable weights |
| T4.13 | Define and run the blind A/B protocol that compares an RVC-converted take against the unchanged Drama 3 take for the same line, scoring identity, Hungarian pronunciation, emotion, timing and artifacts per voice owner | Conversion may change identity but must never cost acting quality; without a fixed comparison a regression reads as a win |
| T4.14 | Implement the pinned Drama 3 adapter: an offline-safe, game-agnostic synthesis backend bound to the selected GGUF identity and hash, with its runtime pinned under `thirdparty/` | The synthesis component needs a real backend whose model identity cannot drift between runs |

## Tier 5 — TF2 mapping bridge

| # | What | Why |
|---|---|---|
| T5.4 | Per-character voice profiles and reference clips | Consistent character identity across thousands of lines |
| T5.5 | Path/naming map from `input/` to `output/` to install target | Guarantees structural equivalence and installability |
| T5.6 | Hungarian glossary: names, weapons, maps, slang, catchphrases | Consistency and recognizable TF2 flavour |
| T5.7 | Pronunciation lexicon for TF2-specific terms | Avoid mangled names in synthesized speech |
| T5.9 | Decide and record how MvM robot lines and competitive callouts are voiced relative to their base class: same profile, robot-variant profile, or separate profile | 4,041 MvM and 926 competitive lines are a third of the corpus and must not be improvised line by line |
| T5.14 | Prepare approved, path-keyed training manifests and group-separated holdouts for every relevant character identity, with explicit treatment of sparse voices, processed variants and multi-speaker recordings | Generic training infrastructure cannot select TF2 speakers or certify data quality; wrong-speaker contamination and duplicate leakage would undermine identity and evaluation |
| T5.15 | Decide and record the training feasibility of the sparse and shared voices: Bot Worker (8 worded clips, ~5.5 s), the Mann Brothers' 28 shared recordings, and the wordless HHH/MONOCULUS pair | Sparse voices must be resolved explicitly rather than silently omitted, and a shared recording cannot be trained as one fictitious speaker |
| T5.16 | Audition the processed variants and repeated utterances per voice owner and freeze group-aware pooling and holdout splitting before any training manifest is approved | Duplicate or contaminated variants would inflate identity scores and hide the quality loss they cause |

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
| T6.11 | Iterate every translation in all eighteen corpora against both QA feedback documents — `qa/translation_review.tsv` (wording, register, meaning, humour, syllable budget; 9,529 ok / 2,477 flag: 282 blocker, 840 major, 1,355 minor) and `qa/translation_drama3_review.tsv` (Drama 3 tag utilization; 11,789 ok / 217 flagged: 66 blocker, 117 major, 34 minor) — speaker by speaker, one speaker per iteration, applying every verdict and suggestion those documents raise for that speaker (blockers first, then majors, then minors), while respecting the original per-line time limit and syllable budget from `bin/staging/packages/<speaker>/lines.md`, keeping every tag inside the documented `pipeline/drama3_tags.py` vocabulary, and keeping the Hungarian natural when spoken by Drama 3. Each iteration is proven by `qa/verify_translation.py <speaker>` (0 errors: header, id order, paths, tags, brackets, ellipsis, balanced scoped tags) plus a syllable-warning count that does not grow, and the corpus is frozen only when every speaker has been iterated and both documents are exhausted | Two independent verdict sets only become a better corpus when they are applied deliberately and re-verified line by line, never merged blindly; the frozen corpus is the input every later synthesis and QA step depends on |

## Tier 7 — Installment and round-trip

| # | What | Why |
|---|---|---|
| T7.1 | Package the dub as a `tf/custom` mod overlay (no core file overwrite) | Safe, reversible installation |
| T7.2 | Installer that writes only the mod subtree | Respects the read-only game rule and keeps removal trivial |
| T7.3 | Idempotent install/uninstall with game-restore verification | Re-running must not corrupt or duplicate state |
| T7.4 | Round-trip proof: extract → install → re-extract and diff | Confirms structural and byte-level idempotency |
| T7.5 | In-game verification checklist | Only the running game proves the dub actually plays |

## Tier 8 — QA and feedback loop

| # | What | Why |
|---|---|---|
| T8.1 | Automated QA harness: duration, silence, clipping, loudness (LUFS), format, Hungarian ASR back-check | Catch defects at scale, not by ear only |
| T8.2 | Define QA thresholds and a scoring model | Consistent pass/fail decisions |
| T8.3 | Feedback loop: QA failures produce pipeline parameter adjustments and re-renders | `qa/` must close the loop, not just report |
| T8.4 | Regression suite for pipeline changes | Protect quality while iterating |
| T8.5 | Subjective QA rubric and sign-off | Final arbiter for spirit and humour |
