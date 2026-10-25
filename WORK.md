# WORK.md — outstanding work

`WORK.md` is the single ground truth for work that is not yet proven. It is a
tiered matrix. Columns: **What | Why**.

Rules:

- There is no Proof column: unproven work has no proof to show.
- A row is completed only when proven; then its What and Why move unchanged into
  the structurally equivalent tier in `DONE.md`, where the Proof is filled in.
- Do not invent scope. Work enters here from the mission, the directory
  contract in `AGENTS.md`, or explicit human direction.
- The human owner decides what is worked on next.

### Current checkpoint — 2026-10-25

- **T5.11 is complete within the current catalog:** all 12,728 catalogued clips have resolved verdicts:
  12,006 `translate`, 722 `carry`, **zero `check` and zero `asr`**. The final
  48 flags were resolved through 21 source-linked, acoustically corroborated
  Administrator captions and 27 exact-path owner listening decisions. The
  original work row and proof have moved unchanged into `DONE.md`.
- **T6.1 remains open:** seventeen verified TSV corpora contain 11,107 imported Hungarian rows.
  These imports are not completed listening/quality sign-offs. By owner direction,
  `translation/` keeps TSV only; do not recreate raw TXT archives. Do not
  regenerate packages already handed over. New handovers require zero unresolved
  flags for that speaker and a fresh package-integrity check.
  Demoman's historical 953-ID return was rebound by exact game path to the
  current 950-ID package; only three owner-confirmed wordless entries were
  excluded. Its 26 syllable-budget warnings remain for timing/listening QA.
  Administrator's 802-row return is also imported, with no syllable-budget warnings.
  Engineer's 886-row return is imported unchanged; its 101 syllable-budget
  warnings remain for timing/listening QA. Medic's 654-row return is imported
  unchanged, with nine syllable-budget warnings. Merasmus's 852 rows are imported
  with the two owner-approved damaged-record repairs and 68 syllable-budget
  warnings. Pauling's 343 rows are imported unchanged, with one syllable-budget
  warning. Pyro's 252 rows are imported unchanged, with no syllable-budget warnings.
  Soldier's 1,384 rows are also imported unchanged with no syllable-budget warnings.
  Spy's 899-row return is now available and awaiting validation.
- **T6.7 is complete:** all 18 word-bearing owners have verified packages covering
  12,006 lines. The nine newly cleared packages contain 7,022 lines; the nine
  previously handed-over packages were not rewritten. HHH and MONOCULUS are
  entirely wordless by owner decision and need no translation package. The next
  owner handovers progress T6.1, not transcript research.
- **T3.8 remains open:** the exact selected Drama 3 GGUF is downloaded and
  size/SHA-256 verified. Runtime loading, synthesis, memory, speed, pronunciation,
  and cross-lingual voice identity are still unproven.
- **T3.9 remains open:** 82 deterministic reference candidates cover all 20 voice
  owners; these original references are not synthesized blind-listening stimuli.
- **T6.8 implementation is proven:** all 722 currently selected carry clips have
  byte-identical outputs; unresolved clips are excluded. Evidence supplements are
  recorded in `DONE.md` without replacing the earlier 664-clip proof.
- **T2.1 remains open:** independent audits reproduced the current 12,728-audio /
  46-text extraction scope, but found 49 commentary MP3s, five coach WAVs and three
  map-commentary scripts outside the manifests. These require explicit semantic
  and scope review; the remaining non-VO audio has not been cleared as non-speech.
  Current-catalog transcript completion is not proof of whole-game voice coverage.
- **Owner-agreed voice-production division:** approved Hungarian text and acting
  direction feed Drama 3 to generate the spoken performance; a separately trained,
  character-specific voice-conversion stage then targets the final voice identity;
  QA checks both identity and preservation of Hungarian pronunciation, emotion,
  rhythm, timing and TF2 vibe. This applies to every character/voice owner, not
  only Spy and Heavy; those two are examples, not the scope boundary.
  Conversion is intended to preserve the performance, not assumed to do so perfectly.
  Training means actual learned weights, not reference packs or cached conditioning
  codes. Trained models and provenance belong in `/prod/audiomodels/tf2hu`.
- **Training-data readiness is not training approval:** the audit covers all 20
  currently catalogued voice owners, with counts and measured candidate durations
  independently reproduced. No approved training manifest or holdout split has
  been established. Bot Worker's eight worded clips total about 5.5 seconds;
  the Mann Brothers' 28 shared recordings require speaker-level handling, not a
  fictitious combined voice. HHH/MONOCULUS remain original wordless carries.
  Sparse voices must remain explicit feasibility cases, never silently omitted;
  processed variants and repeated utterances require audition and group-aware
  separation before pooling or splitting training data.
- **Owner-selected conversion backend: RVC.** The owner selected its trained
  character-identity stage after reviewing the alternatives and their risks.
  Seed-VC is excluded from the implementation plan; do not install, download or
  train it without new owner direction. Backend selection is not local capability
  or quality proof: validate the real training command, exported-weight loading,
  resource fit and filesystem/logging compliance before production training.
  Compare RVC output against the unchanged Drama 3 performance for identity,
  Hungarian pronunciation, emotion, timing and artifacts. An identity gain must
  not conceal worse acting or content; failed converted takes are not published.
- **Other owner-directed parallel work:** prepare the pinned Drama 3 adapter and
  outstanding Tier 0/Tier 2 foundation work. Shared contracts and exclusive file
  scopes must be agreed before concurrent implementation; the architecture
  agreement is not proof of a working trainer or approval of a training run.

---

## Tier 0 — Foundation and tooling

| # | What | Why |
|---|---|---|
| T0.15 | Implement `run/run.sh` and its orchestrator modules: environment and dependency detection, automatic game discovery, one shared check module used by both bootstrap and preflight, and the deterministic Qwen on/off switch | A fresh clone must become working through one no-argument entrypoint, and checks must not be duplicated |
| T0.16 | Implement the content-addressed ledger in `state/tf2hu.db` and the closed ASCII workflow graph (`FORCED` / `ON` / `OFF` / `BLOCKED`, honest reasons, double-confirmed force-rebuild) | Staleness must be derived from hashes, never hand-maintained, and the menu must never lie |
| T0.17 | Implement the detached runner and the attaching viewer with a live log pane, surviving terminal close and SSH loss, with a non-TTY plain fallback | The owner both watches runs live and leaves for hours; both must work from one terminal |
| T0.18 | Implement the bootstrap dependency installer: resumable, checksum-verified, offline-safe, confined to `thirdparty/`, never implicit mid-run | Missing dependencies must be fixable without manual steps or surprise multi-GB downloads |
| T0.24 | Design and freeze the catalog schema in `schema.sql`: `line`, `speaker`, `class`, `voice_profile`, `context`, `translation`, `glossary`, `pronunciation`, `model`, `take`, `qa_run`, `qa_result`, `install_map`, `run`, `step_run`, `dependency` | Every later component depends on stable identities and hashes; the schema is the contract the runner, loader and QA build on |

## Tier 1 — Legacy method intel (`tf2datasetgen`)

| # | What | Why |
|---|---|---|

## Tier 2 — Game extraction into `input/`

| # | What | Why |
|---|---|---|
| T2.1 | Inventory all TF2 voice content: VPK index, sound paths, soundscripts, response rules, closecaption/localization files | Extraction must be driven by a complete, verifiable inventory |
| T2.7 | Baseline idempotency: reinstall original audio into a `tf/custom` sandbox and re-extract; expect byte-identical files | Proves the extract/install loop is lossless before any dubbing |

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

## Tier 5 — TF2 mapping bridge

| # | What | Why |
|---|---|---|
| T5.4 | Per-character voice profiles and reference clips | Consistent character identity across thousands of lines |
| T5.5 | Path/naming map from `input/` to `output/` to install target | Guarantees structural equivalence and installability |
| T5.6 | Hungarian glossary: names, weapons, maps, slang, catchphrases | Consistency and recognizable TF2 flavour |
| T5.7 | Pronunciation lexicon for TF2-specific terms | Avoid mangled names in synthesized speech |
| T5.9 | Decide and record how MvM robot lines and competitive callouts are voiced relative to their base class: same profile, robot-variant profile, or separate profile | 4,041 MvM and 926 competitive lines are a third of the corpus and must not be improvised line by line |
| T5.14 | Prepare approved, path-keyed training manifests and group-separated holdouts for every relevant character identity, with explicit treatment of sparse voices, processed variants and multi-speaker recordings | Generic training infrastructure cannot select TF2 speakers or certify data quality; wrong-speaker contamination and duplicate leakage would undermine identity and evaluation |

## Tier 6 — Dubbing production

| # | What | Why |
|---|---|---|
| T6.1 | Translate the full script with review passes | Complete Hungarian coverage with preserved humour |
| T6.2 | Generate Hungarian voice lines per character | The actual dub |
| T6.3 | Per-line QA and regeneration loop | Catch mispronunciation, clipping, wrong tone early |
| T6.4 | Coverage proof: every extracted input line has a finalized output | No silent English remnants |
| T6.5 | Character continuity pass across the whole corpus | Avoid drifting voice/personality between batches |
| T6.6 | Final listening/spot-check protocol | Human-perceived quality is the real target |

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
