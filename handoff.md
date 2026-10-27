# Handoff — 2026-10-27 owner audition review

## Read this first

**Full production is blocked by audible, likely systemic quality failures.** The
static viewer is complete; that is an engineering result, not acceptance of the
dub. Do not mistake the completed T6.42 viewer task, a model's round-trip PASS,
the previous 16/18 mechanical readiness count, or successful unit tests for
owner-approved production quality.

The owner's instruction for this handoff was:

> extremely important that the findings unfold problems that is very probably
> true for all the voicelines and common for most voicelines. so they need to be
> treated very seriously.

Treat the audition as evidence of failure classes affecting the corpus, not a
list of 142 isolated files to reroll. Preserve the reviewed takes and diagnose
where each defect enters the chain before proposing broad changes. This
documentation task did not fix or independently listen to the audio: the
perceptual findings below are the owner's observations, not new agent listening
measurements. Causes remain unproven unless explicitly identified as code facts.

Read **all** of `qa/owner_feedback_2026-10-27.tsv`, not just this summary. It
preserves the six exported fields, including spelling, Hungarian examples,
empty notes, literal ok/bad flags and contradictory annotations. The file is
properly CSV-quoted TSV; read it with `csv.DictReader(..., delimiter="\t")`, not
by splitting canonical lines on tabs or stripping quotation marks.

## Operating constraints and next-session startup

- Start a fresh session with `PYTHONDONTWRITEBYTECODE=1 python3 qa/preflight.py
  --new-session`; require every check to pass. Do not truncate the log again
  later in that same session. Read `AGENTS.md` and `WORK.md`, verify Serena's
  project binding, and query Agent Memory before non-trivial work.
- `/private/tf2hu` is the only development checkout. Shared `main`, no worktrees;
  commits are local and nothing was pushed in this session.
- `WORK.md` remains the outstanding-work authority. This handoff is an explicitly
  owner-requested, root-only exception to the usual Markdown restriction, not
  authorization to create more knowledge files or alter frozen `AGENTS.md`.
- The owner intends **Astra high** for the next session. **Model-policy mismatch
  to resolve with the owner before that agent does project work:** frozen
  `AGENTS.md` §12 does not currently list Astra among permitted orchestrators.
  This session did not edit that contract or dispatch Astra.
- Python is the authored implementation language. Dependencies/caches/temp work
  stay under `thirdparty/`; trained models stay in `/prod/audiomodels/tf2hu`.
  Game files and the legacy repository remain read-only; legacy content must
  never be copied. No blanket inspection/cleanup of `bin/`, no ledger resets,
  no deletion of rejected candidates, trained models or historical evidence.
- Use applicable Superpowers skills, especially systematic debugging before
  fixes, TDD, independent review and verification before completion. Do not use
  Qwen without fresh explicit owner authorization.
- Owner-facing listening remains **static HTML, no server**, one HU player
  followed by the original EN player per entry, textbox, ok/bad and feedback
  export. Do not start an HTTP server or silently replace reviewed takes.

## Frozen review evidence

| Item | Recorded state |
|---|---|
| Source checkout before this handoff task | `a7c5fbd`; clean `main`, 8 local commits ahead of origin |
| Listening page | `file:///private/tf2hu/bin/staging/audition/listen.html` |
| Reviewed page SHA-256 | `330f1e5fec1fe13c08e58c6c5517740d5669dabec45883b7a86af3222a9a19e5` |
| Durable full feedback | `qa/owner_feedback_2026-10-27.tsv` |
| Feedback SHA-256 | `ddd62d3c24b9a02b220abbd0420793f7b1861df01f912ac3ce88bc3afe726fbb` |
| Page contents | 178 cards / 18 speakers; 17 speakers × 10, Bot Worker × 8; 356 playable media paths and 178 textboxes verified |
| Owner export | **176 rows: 34 ok, 142 bad**; not 178 explicit judgments |
| Missing exported judgments | `medic:MEDIC-0110`, `pyro:PYRO-0251`; do not invent flags for these |
| Formal speaker sign-offs | `qa/audition_signoff.tsv` still header-only; no speaker-level acceptance or donor-veto record was automatically manufactured from the pasted export |
| Full production inventory | Last verified: **0/11,933** output files, 795 intentional drops, zero carry; bulk production has not begun |
| Last full suite / preflight | **813 tests OK**; **32 preflight PASS**. These prove engineering checks, not listening quality |

The feedback TSV also records the reviewed **model hash, HU take hash, original
EN hash and page hash per row**. These were bound while the exact reviewed page
and take bytes were still present and were verified against the existing
audition sidecar. Added hashes are agent-derived provenance, not fields present
in the owner's clipboard export. Re-serializing the TSV preserved every original
six-field cell exactly, including trailing spaces and the empty Wheatley note.
All supplied IDs/speakers/variants matched the frozen selection, without duplicates.

The evidence file is git-tracked human judgment and must survive loss of generated
state. `bin/staging/audition/` is generated, not durable truth. Preserve the
reviewed page/audio and the hashes; do not treat the root log as the only record.
The six-field clipboard format alone cannot prove which take was heard; do not
rebind these old findings to later audio or newly promoted model bytes.

### Mechanical voice state, not subjective approval

The settled path remains **Drama 3 → RVC → variant DSP → mastering**. Pure Drama
3 is not an alternative production path by owner ruling; it may be useful as a
diagnostic stage/control. The next task is to make the combined path sound right,
not silently reopen the product decision or weaken gates.

- Last mechanical report: 16/18 production speaker paths ready/current-validator
  (`be74feae…`): 15 own identities and Bot Worker borrowing Scout.
- Administrator's reviewed takes use its **current-data candidate** model
  `5a6d7298…`, not the stale installed model. Candidate directory:
  `/prod/audiomodels/tf2hu/_candidates/administrator/8d14355e9046d9927122753ebe6e20a71226bb22a4992058dfc489870b8c8d1c`.
  The candidate genuinely failed its held-out gate: train **0.811111**, holdout
  **0.681509** against 0.75. It remains unpromoted. Positive identity comments
  on some plain takes do not erase rejected MvM takes or justify a gate waiver.
- Pyro's reviewed candidate model is `7eed2c30…`, directory:
  `/prod/audiomodels/tf2hu/_candidates/pyro/c116feee36cf603972786bea1c6a2aa45e4991534b086e4828a4406b93a31e1f`.
  Pyro acceptance is **by owner ear only**, never a fabricated ASR PASS.
  Two mask takes marked perfect do not accept seven rejected robot takes or the
  missing tenth judgment. Candidate remains unpromoted.
- Bot Worker used Scout's `07e62cb2…` donor identity plus its own robot DSP. The
  owner rejected **all eight** takes for identity. Do not present this donor
  choice as owner-approved or rerun the same insufficient-data training blindly.
- The page's 178 finished-audio ASR/timing diagnostics were **133 pass / 45 fail**.
  These are explicitly not the full production verifier. Identity embeddings
  scored 172 takes; six Bot Worker barks were below the 0.5 s minimum and left
  unscorable. Neither diagnostic agreed well enough with the owner's overall
  judgment to justify a release gate based on those headline numbers.
- Bad timing takes were deliberately made audible under an explicit
  staging-only `audition_only` path. Their failed verdicts stay failed and the
  ledger marker is excluded from normal production completion. Playing a take
  on the page never meant it passed QA.

## Owner results: exact flags, not inferred approvals

| Speaker | Exported | ok | bad | Missing of selected |
|---|---:|---:|---:|---:|
| administrator | 10 | 5 | 5 | 0 |
| blutarch | 10 | 2 | 8 | 0 |
| bombinomicon | 10 | 0 | 10 | 0 |
| bot_worker | 8 | 0 | 8 | 0 |
| demoman | 10 | 2 | 8 | 0 |
| engineer | 10 | 0 | 10 | 0 |
| heavy | 10 | 1 | 9 | 0 |
| mann_brothers | 10 | 0 | 10 | 0 |
| medic | 9 | 1 | 8 | 1 |
| merasmus | 10 | 0 | 10 | 0 |
| pauling | 10 | 7 | 3 | 0 |
| pyro | 9 | 2 | 7 | 1 |
| redmond | 10 | 0 | 10 | 0 |
| scout | 10 | 1 | 9 | 0 |
| sniper | 10 | 2 | 8 | 0 |
| soldier | 10 | 3 | 7 | 0 |
| spy | 10 | 1 | 9 | 0 |
| wheatley | 10 | 7 | 3 | 0 |
| **Total** | **176** | **34** | **142** | **2** |

By exported variant: base **25 ok / 77 bad**, competitive **7 ok / 17 bad**,
MvM normal **0 ok / 37 bad**, MvM giant **0 ok / 11 bad**, Pyro mask **2 ok / 0 bad**
with one mask take absent. Thus **all 48 MvM normal/giant cards are bad**. Most
cite identity mismatch; some cite wrong content or inaudibility. Do not claim all
48 notes specifically diagnose identity or that this non-random sample measures
the exact failure rate of all 11,933 targets.

There is no wholly clean speaker audition. Even `ok` may carry an explicit
defect or requested revision. `spy:SPY-0571` is **bad** with note **“perfect”**:
preserve the conflict and ask the owner before changing that judgment.
`WHEAT-0126` is explicitly ok with an empty note, not unjudged.

These are take/path judgments, **not evidence that every RVC model must be
retrained**. The runner's mechanical readiness may still say 16/18 because this
documentation task deliberately did not mutate formal model/donor decisions.
That must not be used to bypass the owner's rejection of the current results.
Before any production attempt, reconcile the durable feedback with the actual
owner-decision guards; do not invent approvals or silently promote candidates.

Importer detail: `qa.audition_verdicts.summarise_flags()` can validate the bound
TSV rows directly against the frozen sidecar. Its CLI currently overwrites the
model column from explicit `--model-sha256` arguments; it does not automatically
trust the added column. If using that CLI later, supply the **captured hashes in
this feedback file**, never hashes guessed from newly installed models. Do not
pass `--write-signoffs` just to get counts or resolve an ambiguous note.

## Corpus-wide defect classes to investigate

These observations establish serious listening failures. The causal branches in
the last column are **investigation questions**, not established explanations.

| Failure class | Owner evidence / controls | Scope and causal question |
|---|---|---|
| **Robot/MvM identity collapses** | All 48 robot-variant cards bad, including Administrator, Bot Worker, every sampled normal/giant class variant and all seven Pyro robot takes. Plain Demoman and masked Pyro have positive controls | Audit variant classification, pitch estimation, pitch ratio and robot processing against each actual EN original; compare post-RVC before and after DSP. Do not assume every path containing `mvm` should receive identical robot treatment or that the RVC model itself is necessarily wrong |
| **Echo / “beaming” / unclear layer** | Recurrent across Blutarch, Bombinomicon, Merasmus, Redmond, Mann Brothers, plus Administrator. Owner repeatedly says identity is perfect but clarity is not. `BLUTA-0104` has a conspicuous 0:05–0:10 noisy/no-speaking region and excessive loudness | Localize the layer across source/reference audio, raw Drama 3, RVC, effects and mastering. Baked source reverb/noise, reference contamination, conversion artifacts and effects are hypotheses; do not declare one proven or retrain everything by reflex |
| **Wrong Hungarian phonemes, vowels and dropped endings** | “A” → English-like “E”; `Siker` → `Sziker`; `verseny`/`versenyképes` → `verszeny`/`verszenyképes`; `Semmi` → `szemmi`; `Sorba` → `Szorba`; lost final consonants in `futárt`, `őrült`, `ezt`, `fiúk`, `dobj`; “Éjdzsél” instead of “Éjfél”, “orem” instead of “urak” | Inspect language conditioning, actual prompts/reference text, accent/pronunciation treatment and phoneme preservation through conversion. These are not all translation mistakes. Measure before/after each stage using the same Hungarian text and source identity |
| **Flat punctuation / absent acting** | Repeated `?` heard as statement, `!` heard as statement; missing yelling, fear, emotion, energy, breathing, pauses and pacing across most speakers | Punctuation is not a proven delivery control. Compare to the original's delivery and inspect the composed request, tags/reference selection, and what conversion preserves. Envelope correlation alone cannot prove the intended acting survived |
| **English or wrong lexical content** | `ENGIN-0217` and `SCOUT-1721`: owner hears the English original. `PAULI-0335`: “hé it's pauling” instead of “hé, itt pauling”. `MEDIC-0196`: not the expected “Ez a fal a robotok halála!” | Audit text-to-card/output routing, actual generated language, reference leakage and stale/misbound artifacts. The owner heard English; it is not yet proven whether an original file was substituted or the generator spoke English |
| **Repeated speech, timing, silence, level** | Duplicated line within `BLUTA-0045` and `REDMO-0019`; excessive/noisy gaps and level in `BLUTA-0104`; `ENGIN-0743` exceeds its five-second slot; `SPY-0744` and `SPY-0317` inaudible; `HEAVY-0073` too deep; `SCOUT-0060` too quiet | Inspect repetition/stop behavior, actual source-slot timing, silence/tail handling and per-line loudness after all DSP. Do not truncate words or time-stretch blindly to make a permissive ratio pass |
| **Two-speaker Mann Brothers incorrectly treated as one voice** | All ten MB cards rejected. Owner: both Blutarch and Redmond speak, voices must be distinguished, with correct turns/tone and without echoes | The corpus needs a TF2-specific turn/speaker representation and verified routing, not an averaged/blended dialogue identity. A possible approach is per-turn synthesis/conversion and timed composition, but actual turn ownership and timing must be derived/confirmed, not guessed from dashes |
| **Source non-speech contaminates synthesis** | `WHEAT-0128`: paper/book sweeping; `WHEAT-0127`: music. Other Wheatley samples largely positive | Audit the full relevant source/reference/training selection for music, foley, overlap, reverberation and non-speech. Determine which stage inherits it; two line-specific noise filters are not a corpus-level solution |
| **Missing special delivery** | `HEAVY-0495` is sung in English but not Hungarian; `SCOUT-1539` lacks breathing and exclamatory delivery; `SNIPE-0988` loses pauses | Preserve singing, breaths, spacing and performance where required. Do not use the deliberate pure-nonverbal drop policy to remove lexical-line performance cues |

### Explicit translation requests — capture, do not silently rewrite now

| ID | Owner request |
|---|---|
| `ADMIN-0554` | Prefer “Szép játék!” over “Jó játék!” |
| `ENGIN-0049` | “nem tudom ki hogy van vele, de én versenyképes vagyok!” would be a better translation, **taking the time budget into account**; also fix pronunciation/energy |
| `HEAVY-0084` | “Tölts fel!”; owner explicitly says the translation also is not good enough |
| `PAULI-0325` | “szia, pauling beszél” |
| `SCOUT-1644` | “ki akar egy hátast?” |
| `SCOUT-0060` | Prefer “kerülök” (fragment as supplied; resolve in full context rather than inventing the rest) |

Existing translations are append-only unless the owner explicitly revises them;
these supplied requests are evidence for targeted revisions, not permission to
regenerate the translation corpus. Keep pronunciation/output defects distinct
from translation changes and preserve the full original note in the TSV.

### Positive controls worth preserving

Do not throw away the success cases when isolating a shared failure:

- Administrator has good/perfect identity on several base/competitive takes,
  even though some of those still have phonetic or clarity defects.
- `BLUTA-0127`, `BLUTA-0126`, `DEMOM-0136`, `DEMOM-0811`, `HEAVY-0011`,
  `MEDIC-0114`, `SCOUT-0046`, `SNIPE-1088`, `SNIPE-0076`, `SOLDI-0009`,
  `SOLDI-0901`, `SOLDI-0061` are explicit positive examples.
- Pauling is 7/10 ok, but has question/exclamation and English-leak failures;
  Wheatley is 7/10 ok, with source contamination and a tone failure.
- `PYRO-0157` and `PYRO-0214` masked takes are “perfect”; all seven exported
  robot Pyro takes are bad. This is an especially useful within-speaker contrast,
  not blanket acceptance of Pyro.
- Bombinomicon's notes consistently praise identity despite all ten flags being
  bad because of echo/clarity/question/pronunciation defects. Do not solve the
  wrong problem by sacrificing identity to hide an artifact.

## Suggested next-session investigation, subject to owner priorities

1. Verify the frozen evidence and read every raw note. Keep the reviewed page,
   audio hashes and good controls fixed. Ask about the two absent rows and the
   SPY-0571 contradiction rather than inventing judgments.
2. Use a small, explicitly chosen subset of these **same reviewed IDs** to trace
   the original EN → composed Hungarian request/references → raw Drama 3 → RVC
   → variant FX → mastered/card output. Preserve seeds/model identities and
   collect the real parameters. Compare one factor at a time. Proposed anchors:
   Administrator MvM vs plain, Pyro mask vs robot, a clear positive plain take,
   `BLUTA-0104`, `BLUTA-0045`, `BOMBI-0012`, an s/sz failure, `ENGIN-0217`, a
   Mann dialogue and the two contaminated Wheatley clips. This is a diagnostic
   subset, not a replacement benchmark or the invention of a new production path.
3. For each failure class, prove its entry stage and corpus reach before a fix.
   Distinguish mapping/source defects from reusable synthesis/conversion/DSP
   defects. TF2 routing/turn ownership belongs in `mapping/`, not `pipeline/`.
4. Write a failing regression first, fix the demonstrated cause, and compare the
   same bad examples **and positive controls** before/after. Re-audit all affected
   targets, not only the sampled cards. Preserve failed candidates and avoid
   identical retraining loops or arbitrary threshold relaxation.
5. Re-present corrected HU + original EN cards to the owner with all failures
   visible and collect explicit judgments. Do not count embedding similarity,
   the 133 diagnostic passes, model round-trip acceptance, a file's existence,
   or an `ok` carrying unresolved criticism as complete release approval.
6. Only after corpus-wide issues and owner acceptance are settled, complete
   the fixed T6.15/T6.20 benchmark obligations and remaining QA/translation/accent
   gates before bulk production. T6.46 performance work remains open; its old
   ~90-hour whole-corpus estimate is not a new benchmark or a reason to generate
   the bad path faster. Existing frozen experimental designs must not be replaced
   or recovered from old `bin/` artifacts without the required owner authorization.

## Code and artifact map

| Area | Files / named artifacts |
|---|---|
| Owner truth from this review | `qa/owner_feedback_2026-10-27.tsv` (all 176 notes plus take/model/page bindings) |
| Work tracking | `WORK.md` T6.53 for systemic review remediation; T6.1/3/4/5/6/9/14/15/20/41/46/49 remain relevant. `DONE.md` T6.42/T6.52 prove viewer/recovery machinery only |
| Audition generation and bindings | `run/audition.py`; named `bin/staging/audition/listen.html`, `selection.json`, `audition.tsv`, `ledger.json`, `gate-verdicts.json`, `identity.json` |
| Static UI and feedback export | `qa/listening_page.py` |
| Judgments / model acceptance | `qa/audition_verdicts.py`, `qa/signoff.py`, `qa/audition_signoff.tsv`, `run/rvc_readiness.py` |
| Selection / reference and delivery routing | `mapping/sample_selection.py`, `mapping/reference_set.py`, `mapping/train_manifest.tsv`, `mapping/roster.py`, `qa/accent_directions.py` |
| TF2 robot/mask variant routing and FX | `mapping/variant_profiles.py`; inspect per-line pitch provenance in the audition ledger |
| Request / synthesis / conversion | `run/generate_dub.py`, `pipeline/synthesis_request.py`, `pipeline/drama3_binding.py`, `pipeline/voice_synth.py`, `pipeline/rvc_convert.py`, `pipeline/rvc_seed.py` |
| Mastering / QA | `pipeline/audio_mastering.py`, `qa/audio_qa.py`, `qa/audio_intel.py`, `qa/verifier.py`, `qa/audition_identity.py`, `qa/dub_qa_loop.py` |
| Model data currency / retraining | `mapping/rvc_dataset.py`, `run/rvc_train.py`, `run/rvc_step.py`, `run/rvc_retrain.py`, `qa/rvc_roundtrip.py`; model bundles under `/prod/audiomodels/tf2hu` |
| Graph / dispatch | `run/catalog_db.py`, `run/step_dispatch.py`, `run/runner_viewer.py`, `run/run.sh` |

Some older WORK rows contain historical state (especially T6.32/T6.38/T6.47).
For example, identity retrain/audition graph steps and dispatch code now exist;
do not redo them merely because T6.47's old prose describes the pre-implementation
state. Verify the remaining one-entrypoint proof and current graph honestly.

Useful non-generating checks (set `TMPDIR=thirdparty/tmp` and disable bytecode):

```bash
PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=. TMPDIR=thirdparty/tmp thirdparty/venv/bin/python -m run.rvc_readiness --json
PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=. TMPDIR=thirdparty/tmp thirdparty/venv/bin/python -m qa.dub_qa_loop --coverage
```

The coverage command intentionally returns nonzero while production is empty;
do not report that as a unit-test regression. Do not run the audition renderer
or regenerate its metadata just to inspect status: the static feedback storage
namespace includes card metadata and audio, and changing the page can strand
the owner's browser-local notes. The export in git is now the durable record.

## What this handoff task changed — and did not

Created this owner-requested handoff and the durable, audio-bound feedback TSV;
added outstanding systemic-remediation work and recorded verified facts in Agent
Memory. No synthesis, retraining, model promotion, translation revision, new
subjective sign-off, audio replacement, gate relaxation or push was performed.
Do not edit `AGENTS.md` or convert the pasted review into blanket model approvals.
