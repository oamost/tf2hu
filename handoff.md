# CPU implementation handoff — Sol medium + Qwen

Prepared 2026-10-28. Read this together with `AGENTS.md`; this is an execution
brief, not a replacement backlog or a production-audio acceptance record.

## 1. Owner authorization and objective

The owner requested this handoff for a long follow-on session using **GPT-6 Sol
medium or GPT-6.1 Sol medium as orchestrator**, delegating small tasks to local
**Qwen3.8 27B / 64k**. Both medium orchestrators are now allowed by `AGENTS.md`.
The owner explicitly authorizes Qwen for this follow-on queue. The orchestrator
**does not write implementation or test code**; it scopes, reads, reviews, runs
proof commands, records evidence and commits. Qwen writes code/tests.

Keep Qwen working on the next useful bounded unit. One Qwen dispatch at a time;
no other subagents are needed, no DeepSeek, no GPU inference/training/ASR while
Qwen is loaded. If real GPU work becomes necessary, stop and ask the owner to
shut Qwen down, then ask them to restart it afterwards. This queue is CPU-only.
Do not occupy Qwen with repeated audits just to fill time: implementation and
meaningful tests are the queue. A blocked task may receive a narrowly scoped
diagnostic task; do not build a research treadmill.

**Work one parent deliverable at a time, starting with:**
1. **T6.56:** complete content-bound production recipe invalidation.
2. **T6.71:** implement the game-agnostic timed-turn PCM compositor.

Then execute the expanded CPU queues in §8, respecting prerequisites and the
complete WORK coverage register in §9. Finish and verify the current deliverable
before switching; if an external prerequisite makes it impossible, record a
precise BLOCKED checkpoint and take the next independent ready parent. Never
leave a broken unreviewed patch to start another parent. These are existing WORK
tasks. The second component can be built/tested against
synthetic PCM without deciding Mann Brothers ownership. Real scene routing and
auditions remain T6.70/T6.72 and are not authorized by a compositor test pass.
The expanded queue covers all 47 currently outstanding WORK IDs by executable
CPU units, conditional source/owner work, or explicit GPU exclusion. It supports
many sessions rather than stopping after the first two deliverables. It is sized
for substantial multi-hour work, potentially much longer than 6 hours;
duration and completion are not guarantees. Do not manufacture work to meet a
clock. Do not start another parent while the current one has unresolved defects.

**Tracker delegation:** the owner explicitly deferred `WORK.md`/`DONE.md`
updates to the frontier orchestrator after this session. Do not edit either
tracker or mark broad tasks done there. Maintain the execution journal at the
end of this file and save verified Agent Memory notes. Commit coherent verified
increments to `main`; no push, branches or worktrees. No changes to `AGENTS.md`
are needed for this queue.

## 2. Mandatory start and saved state

1. Run `python3 qa/preflight.py --new-session`; stop on any failure.
2. Read `AGENTS.md`, this file, and the selected parent WORK rows. Verify Serena is
   bound to tf2hu and Agent Memory status is OK; search memory for T6.56.
3. Verify actual model IDs via the models tool before model overrides. Allowed
   orchestrators: `openai/gpt-6-sol#medium`, `openai/gpt-6.1-sol#medium`.
   Worker preset: `qwen-atomic64k` (`ollama/qwen3.8:27b-64k`).
4. Read `git status --short`, recent commits and this journal. Preserve unfamiliar
   changes. Do not redo completed units or reset the repository/ledger.
5. Load applicable Superpowers skills, respecting repository artifact and
   delegation rules over skill defaults. Use Serena structurally; never inspect
   `bin/`, even when historical paths are mentioned in old notes.

Starting commits:
- `12ad8c2` — owner's saved `wip`, 29 ordinary-speech MvM exceptions.
- `a885cd0` — accepted external WORK rewrite with partial-fingerprint and
  accent-request wording clarified; T6.56 first.
- **`e89b4b9` — WIP fingerprint implementation, NOT T6.56 completion.**
- `a9e27d2` — medium orchestrators and root handoff exception authorized.

At handoff, the WIP owns `run/generate_dub.py`, `run/production_recipe.py`,
`qa/test_generate_dub.py`, `qa/test_production_recipe.py`. The author reported
200 tests passed in 571 seconds. The parent independently ran the 3 helper tests
and 5 new generator tests: **8 passed in 0.451 seconds**. The broad 200-test claim
has NOT been independently reproduced. Preflight passed 32/32 after AGENTS edit.
No new audio, model training, model acceptance or GPU experiment happened here.

The last GPT planning agent failed with `subscription_sharing_usage_limit_exceeded`.
It produced no plan or changes. Do not retry that failed agent or silently
substitute providers. A new session's available quota is its own responsibility.

## 3. Qwen dispatch discipline

- Fresh context per unit. Never send the whole backlog to Qwen. Give the parent
  objective, this unit's contract, exact one-file write scope, relevant symbol
  names/line ranges and focused proof command. Aim for <12k input context and
  <500 words returned; 64k is a ceiling, not a target.
- The **orchestrator resolves cross-file questions first** and supplies the
  interface facts. Qwen must not roam across modules to infer architecture.
  One writable file per dispatch; a single test file may be read as a fixed
  specification for its implementation partner. Provide targeted excerpts or
  symbols, not whole 1,700-line files. If facts are missing, ask for them.
- Announce every dispatch `[kind][model][effort][task][expected result]` and run
  it in the background. Never overlap writers; no worker delegation or commits.
- Writing workers run `python3 qa/preflight.py` (no new-session). Read-only
  workers inherit the parent's verified preflight and write/run nothing.
- Test-first units intentionally leave RED between a test unit and its paired
  implementation unit. Record the exact expected failures. Pair units into one
  reviewed, passing commit; do not commit a knowingly broken test-only change.
- After the worker returns, the orchestrator inspects the diff and independently
  runs the specified proof. Worker self-review is not independent verification.
  Qwen may inspect a different bounded area while the orchestrator runs tests.
- At most two delegated implementation attempts per unit. On persistent failure,
  record the exact blocker and rescope into smaller units with explicit facts;
  do not ask Qwen to retry the same broad prompt indefinitely. The orchestrator
  still must not write code itself.
- Return contract: files changed; test names and RED/GREEN commands/counts/exit
  codes; assumptions; remaining blocker. No unbounded reports or extra files.
- All logs go to tagged root `log.txt`. No report files, hidden scratch, home
  caches, `/tmp` writes, package installs or downloads. Temporary fixtures use
  `thirdparty/tmp`; clean them after use. Never modify actual runtime/model bytes
  to simulate tampering—use synthetic files.

Common test environment (use it for every Python test):

```sh
env PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=. TMPDIR=/private/tf2hu/thirdparty/tmp thirdparty/venv/bin/python -m unittest MODULE_OR_TEST
```

Capture subprocess output in the existing tagged log format. Run `git diff
--check` before commits. No broad suite per tiny unit: focused RED/GREEN first,
parent integration suite at its gate, broader tests only for a concrete concern.

## 4. T6.56: known defects and implementation decisions

Read the WIP, not just its optimistic report. Key remaining issues:

1. **Drama main model is not measured.** `pipeline/voice_synth.py` calls
   `drama3_adapter.run_sequence` without `check_model_hash`; that API defaults
   False and `verify_pinned_assets` checks size only unless True. The WIP's
   claim that an adapter pin protects actual model bytes is false. Bind the
   actual GGUF digest and enforce its expected pin for usable production
   dependencies. Read-only hashing needs no GPU. Hash once per planning scope,
   never once per line; do not trust size/mtime or an unverified stored digest.
2. `linked_libraries` currently returns `{}` on timeout/error and silently drops
   `not found` lines. Unknown resolution must not look like a verified empty
   dependency set. Resolve under the same loader environment as execution.
3. WIP scans packages selected by a hardcoded list and suffix filter. It does
   not prove all effective dependencies, host-Python NumPy DSP dependencies,
   Python stdlib/extension modules, or dynamically loaded native libraries.
   RVC config selects CUDA/dtype and imports `tools.cuda_graph`; **do not import
   it or Torch to discover dependencies**, because it probes GPU at import.
4. `infer/hubert.py` loads Transformers from `thirdparty/rvc/assets/hubert_base`
   locally. Bind the actual selected weight representation and config/preprocessor
   files, not a guessed `pytorch_model.bin` if installed weights use another format.
   RMVPE loads the caller's `.pt`; DirectML's `.onnx` branch is not this CUDA host's
   execution path. Do not hash unrelated alternative backends as if executed.
5. RVC CLI root is **thirdparty/rvc**, not thirdparty. Its environment can select
   RMVPE/index paths. The adapter prepends PYTHONPATH; Drama prepends its runtime
   directory to inherited LD_LIBRARY_PATH. Loader overrides must either be
   faithfully resolved/bound or rejected explicitly, never silently ignored.
6. Repeated real dependency scans made fixture tests take 571 seconds. Synthetic
   runtime fixtures must isolate tests. Within a single plan deduplicate shared
   file hashing by resolved identity; refresh across planning boundaries. No
   persistent size/mtime cache. Avoid turning this into a new cache service.

**Interface direction (orchestrator may refine with evidence before dispatch):**
keep `fingerprint_paths` for canonical content identity; add explicit dependency
resolution/error representation in `run/production_recipe.py`. Keep producer
selection/integration in existing `_external_tool_fingerprint`, `_recipe_code_hash`,
`_rvc_code_hash`, `_production_recipe_hash` and `plan_speaker`. Helper accepts
explicit paths/environment and is GPU-free. Required unresolved dependencies
block production planning with an actionable reason; diagnostic fixtures use
complete synthetic sets or explicit injected inventories, not relaxed production
validation. No second database, stage scheduler, schema migration or training.

Take selectivity means RVC-only inputs leave non-RVC takes unchanged; individual
source/reference/model changes affect their dependent takes. A shared encoder
change can legitimately invalidate every take. Do not promise symbol-level
selectivity inside a shared source file or reuse intermediate stages here.

### Atomic queue A — finish T6.56

Each row is one dispatch; test/implementation pairs share a commit gate. Before
each pair the orchestrator supplies exact helper signatures based on current
code; record any interface adjustment in the journal, not in a new framework.

| Unit | Only writable file | Exact bounded deliverable and proof |
|---|---|---|
| A01 | `qa/test_production_recipe.py` | Add RED tests for linked-library command failure, timeout and `=> not found`; none may become a verified empty mapping. Keep legitimate non-ELF classification distinct. Run these named tests. |
| A02 | `run/production_recipe.py` | Implement A01's explicit resolution outcome/error contract; preserve resolved sonames and path identities. Pass A01 plus existing helper tests. |
| A03 | `qa/test_production_recipe.py` | Add RED tests that an explicit loader environment reaches discovery, two LD_LIBRARY_PATH selections produce different resolved dependencies, resolved paths containing spaces remain intact, and unresolved/preload overrides cannot be silently omitted. Fake the subprocess, not real installed libraries. |
| A04 | `run/production_recipe.py` | Implement environment-aware discovery using the interface fixed by the orchestrator; reject unsupported ambiguity honestly. Pass A03. No execution of GPU probes. |
| A05 | `qa/test_production_recipe.py` | Add RED content tests for explicitly selected `.bin`/`.safetensors` weights, config changes, required missing paths and same-size replacements. Specify supported directory traversal and symlink behavior explicitly; reject ambiguous cycles/escapes rather than silently dropping members. |
| A06 | `run/production_recipe.py` | Implement selected-asset coverage and deterministic traversal from A05. Use mature hashing/path APIs. No generic extension blacklist pretending to cover executable dependencies. |
| A07 | `qa/test_generate_dub.py` | Add RED fixture demonstrating same-size Drama GGUF mutation changes/blocks the usable recipe, correct actual bytes match expected pin, and missing/wrong model identity blocks. Tiny synthetic GGUF stand-in with fixture expected digest; no real 25 GB scan in tests. |
| A08 | `run/generate_dub.py` | Integrate measured main-model identity once per planning scope, expected-pin validation and failure propagation; remove the untrue pinned-without-measurement comment. Pass A07. No adapter imports that execute inference. |
| A09 | `qa/test_generate_dub.py` | Add RED fixtures for HuBERT's actually selected weight representation, RMVPE selected path/env, nested inference-module changes and effective RVC interpreter/package/native inputs. Include non-RVC unaffected controls. |
| A10 | `run/generate_dub.py` | Complete the selected RVC inventory using the orchestrator's source-backed path/import list; use A06 helper. Do not invent model filenames or include whole training trees. Pass A09. |
| A11 | `qa/test_generate_dub.py` | Add RED fixtures for host-runtime NumPy used by variant F0 DSP, necessary host Python library/extension inputs, and Drama/FFmpeg loader-selected shared libraries. Different execution environments must not silently reuse identical recipe identities. |
| A12 | `run/generate_dub.py` | Bind effective host/Drama/encoder execution dependencies, with exact loader env and actionable missing evidence. Pass A11; retain base/non-RVC selectivity where dependencies truly differ. |
| A13 | `qa/test_production_recipe.py` | Add RED read-count tests: shared asset hashed once within an explicit snapshot; a new snapshot rereads same-size changed bytes; no global stale cache. Test deterministic ordering. |
| A14 | `run/production_recipe.py` | Implement narrowly scoped snapshot deduplication from A13 if not already provided; close/discard it at the planning boundary. Pass A13. Never persist it or key freshness only on metadata. |
| A15 | `qa/test_generate_dub.py` | Add RED integration tests for two plans in one process, dependent versus unrelated takes, unchanged accepted reuse, and history preservation. Replace incidental real dependency scans in this file's fixtures with explicit synthetic inventories without mocking the fingerprint behavior under test. |
| A16 | `run/generate_dub.py` | Finish snapshot lifetime/inventory integration and recipe versioning. Pass A15 and existing resume/eligibility tests. Legacy recipes become stale; ledger history is not rewritten/deleted. |
| A17 | `qa/test_audition.py` | Only if this suite triggers real runtime scans: isolate those fixtures with explicit synthetic runtime identity while preserving actual audition-to-planner forwarding assertions. If already isolated, mark verified-no-change; do not manufacture a patch. |
| A18 | `qa/test_catalog_db.py` | Same bounded fixture isolation for graph planning, preserving BLOCKED/current recipe and owner-review tests. Verify-no-change is allowed. |

**A gate, orchestrator:** review exact execution-path coverage against actual
imports/assets and reject claims based only on a hardcoded list. Ask Qwen one
file at a time for any missing fact; do not repeat the whole audit. Independently
run `qa.test_production_recipe qa.test_generate_dub qa.test_audition
qa.test_catalog_db qa.test_rvc_seed`, preflight and diff-check. Record count,
runtime, commits and the concrete inventory. Fresh failed-resolution and
same-size mutation tests must pass. If a dependency boundary remains unknown,
T6.56 stays open. Repair actionable code defects before switching; if a genuine
external dependency blocks closure, journal it and select an independent queue
such as B. Do not weaken checks to finish it.

## 5. T6.71: game-agnostic timed PCM composition contract

After A's verified gate (or a documented external blocker), build **only** `pipeline/audio_composition.py` and
`qa/test_audio_composition.py`. No mapping ownership data, generation routing,
training exclusions, new downloaded libraries or actual Mann scene output.
This is a standalone reusable component, exactly the T6.71 scope.

The following engineering contract is the handoff author's choice, not an
owner-approved audio recipe. It avoids guessed speech timing and custom codecs:

- Standard-library `wave` handles PCM WAV; NumPy may perform checked mixing.
  Support mono signed PCM16 WAV at an explicitly supplied sample rate. Reject
  compressed, stereo, wrong-rate, truncated or incompatible inputs; no implicit
  resampling, duration stretching or channel conversion.
- Frozen `TimedTurn`: `turn_id: str`, `speaker_id: str`, `audio_path: Path`,
  `audio_sha256: str`, `start_frame: int`, `frame_count: int`. IDs and owners are
  opaque caller labels. Expected digest binds the actual supplied bytes; the
  compositor cannot prove actor ownership and must never claim it does.
- `compose_turns(turns, destination, *, expected_turn_ids, sample_rate,
  total_frames, gap_policy="silence", overlap_policy="reject") -> CompositionResult`.
  Freeze the precise types in B02, then use them unchanged in subsequent briefs.
- Expected IDs are unique, ordered, complete. Supplied order must match exactly;
  reject missing, duplicate, unexpected and swapped IDs. Start frames are
  nonnegative integers (reject bool), nondecreasing; declared frame count must
  match decoded frames. No turn may extend past `total_frames`.
- Gap policies: `silence` writes exact zero samples at all uncovered intervals,
  including deliberate leading/trailing gaps; `reject` rejects any gap. Overlap
  policies: `reject`, or explicit `mix` summing in a wider type. With `mix`,
  reject sample sums outside PCM16 range; never wrap, silently clip, normalize,
  or invent a crossfade. Half-open frame intervals define boundary overlap.
- Result includes output path, measured encoded-WAV SHA-256, sample rate, exact
  total frames, chosen policies and ordered per-turn measured source hashes,
  opaque speaker/turn IDs and frame intervals. No wall-clock fields or TF2 names.
- Validate every source and construct the candidate before replacing destination.
  Failure preserves existing destination. Visible uniquely named staging inside
  destination's repository-owned directory; clean on success/failure. No `.tmp`
  suffix, hidden files or outside-repository scratch. Caller supplies destination;
  the reusable component does not hardcode repo paths. Reject destination aliasing
  an input (including same-file links) and unsafe destination symlinks.
- Deterministic bytes and metadata for identical content/order/options. Resource
  limits must fail explicitly rather than truncate. Keep implementation small;
  no custom WAV parser, new scheduler, caching daemon or playback UI.

### Atomic queue B — implement T6.71

| Unit | Only writable file | Exact bounded deliverable and proof |
|---|---|---|
| B01 | `qa/test_audio_composition.py` | RED contract fixtures: one known PCM16 turn, exact ordered ID requirement, valid result fields. Tiny WAVs produced using `wave`; no ffmpeg/GPU. |
| B02 | `pipeline/audio_composition.py` | Add TimedTurn, result structures and minimal one-turn composition satisfying B01. Write down exact public signatures in this handoff journal before the next dispatch. |
| B03 | `qa/test_audio_composition.py` | RED missing/duplicate/unexpected/swapped IDs, empty IDs/owner, invalid policies, bool/negative/noninteger frames and invalid sample rate/total duration. |
| B04 | `pipeline/audio_composition.py` | Add identity/order/basic argument validation. Fail before publication; pass B03 plus B01. |
| B05 | `qa/test_audio_composition.py` | RED two-turn exact-offset samples with leading/internal/trailing silence, touching half-open boundaries and gap-policy reject. Assert samples and frame counts, not merely file presence. |
| B06 | `pipeline/audio_composition.py` | Implement exact frame placement and gap policy; no time floats or resampling. Pass B05. |
| B07 | `qa/test_audio_composition.py` | RED overlaps rejected by default, explicit mix sample sums, >2-way overlap, touching boundaries not overlap, positive/negative overflow rejected without wrap/clipping. |
| B08 | `pipeline/audio_composition.py` | Implement checked wide-precision overlap accumulation and explicit policy; pass B07. No hand-written filter or codec. |
| B09 | `qa/test_audio_composition.py` | RED mismatched digest, same-size source replacement, frame-count mismatch, truncated WAV, stereo, wrong sample rate and unsupported sample width/compression. |
| B10 | `pipeline/audio_composition.py` | Validate actual input hashes and mature-decoder metadata/content against contract. Detect short reads. Pass B09; preserve original sources. |
| B11 | `qa/test_audio_composition.py` | RED end beyond scene, different declared total frames, exact output metadata, stable ordered per-turn evidence and byte-for-byte repeatability with identical inputs. |
| B12 | `pipeline/audio_composition.py` | Complete duration/result evidence and deterministic serialization/output; pass B11. Metadata must report measured hashes, not copy expected hashes unchecked. |
| B13 | `qa/test_audio_composition.py` | RED existing destination survives validation/write/replace failure, staging cleanup, input/destination alias and symlink rejection. Inject IO errors at the real boundary, do not just assert mock calls. |
| B14 | `pipeline/audio_composition.py` | Finish atomic publication and cleanup. Preserve input bytes and prior destination on failure; pass B13. |
| B15 | `qa/test_audio_composition.py` | End-to-end generic three-speaker scene fixture with gap + permitted overlap, exact final PCM and hashes; negative control swaps expected turn IDs. Verify opaque speaker labels survive unchanged in result evidence. Do not claim detecting a wrong actor from waveform bytes. |
| B16 | `pipeline/audio_composition.py` | Only repairs exposed by independent B15 review; if none, mark verified-no-change. Do not add unrelated features. |

**B gate, orchestrator:** independently run `qa.test_audio_composition`, review
all contract cases and prove deterministic output using the fixtures. Run
preflight/diff-check. Record a coherent commit and verified note. T6.71 may be
reported implementation-complete for later tracker reconciliation; T6.70/T6.72
remain unresolved. No Mann Brothers scene has been verified or rendered here.

## 6. Stop conditions and final return

- A failed preflight, exhausted orchestrator quota, a need for GPU, missing owner
  policy, unavailable source evidence or two failed attempts without a smaller
  defensible task is an explicit blocker—not permission to waive checks.
- If a parent cannot close, finish its independently useful CPU slice and record
  the precise remaining GPU/owner/source prerequisite. Move to the next ready
  parent in §8 without claiming broad completion. Stop only when the owner stops
  the session, a mandatory check fails, quota ends, or no ready useful CPU unit
  remains. Do not repeat completed work or invent work to keep Qwen busy.
- No unapproved translation edits, arbitrary `_mvm_` reclassification, actual
  training/model promotion, unapproved generation-permission expansion, live game
  installation, package download or historical `bin/` access belongs to this
  queue. CPU fixture implementations of those boundaries are allowed below.
- The owner/frontier orchestrator will update WORK/DONE later. Return exact
  commits, independent commands/counts, completed units, outstanding failures and
  the next bounded action. Passing CPU fixtures do not mean the dub sounds good.

## 7. Execution journal — orchestrator only

Append one row per reviewed pair/gate. Use `RED recorded`, `implemented`,
`independently verified`, `blocked`, or `verified-no-change`, never ambiguous
`done` without proof. Save durable discoveries to Agent Memory too.

| Unit(s) | Status | Commit(s) | Independent proof / blocker / next action |
|---|---|---|---|
| Baseline | WIP preserved | `e89b4b9` | Parent reproduced 8 focused tests; broad author's 200-test run unverified; main-model identity and dependency-resolution gaps remain. |
| A01–A18 | Not started | — | Begin A01 after new-session preflight and fresh status/memory check. |
| B01–B16 | Waiting for A gate or external-blocker checkpoint | — | No compositor files created by this handoff. |
| C–R | Not started | — | Expanded CPU queues; dispatch only after checking each parent's prerequisites and current implementation delta. |

### Interface rulings and justified scope changes

Append concrete signatures/choices here before workers consume them. Do not
silently change a paired test's contract to make an implementation pass.

Handoff review note: Qwen's final helper review confirmed the already-listed
silent `ldd` failure concern and identified whitespace-sensitive parsing for A03.
Its claim that present and missing file fingerprints are identical is incorrect:
the existing missing-to-installed test passes. The real A05 requirement is to
distinguish **required missing** from **deliberately optional absent**, not redo
already-working change detection. Symlink-directory fixtures must place the
target outside the selected tree (but inside repository temporary space), or a
normal traversal of the target can mask the alias omission. Qwen supplied no
reproducible command/output for its claimed tests; treat these as review findings,
not independently executed proof.

## 8. Expanded CPU execution queues

### How to dispatch these compact atomic cards

The following tables use **paired units**, not multi-file worker scopes. A row
`C01` expands to TWO sequential Qwen dispatches:
- **C01-T:** write only the named test file; add the named behavioral assertions,
  run the smallest new test class and record meaningful RED.
- **C01-I:** write only the named implementation file; consume those frozen test
  assertions and an orchestrator-supplied interface brief; achieve GREEN.

The test proof command is the common environment from §3 plus `-m unittest`
and the test file converted to a module name, e.g. `qa.test_take_lineage`.
The orchestrator independently reproduces proof and reviews each pair before
committing. Rows marked **DATA** or **READ** are one bounded dispatch instead.
Do not send a paired row as a two-file writing assignment. If a test needs a
new interface, define its exact signature/result/error schema in the journal
before the test dispatch. Missing cross-file facts are the orchestrator's job.

**Every card starts with a delta check:** confirm the behavior is still absent.
Already-proven behavior is `verified-no-change`, not another implementation.
Paths marked **new** are proposals for one domain file, not a command to create
duplicates; if an equivalent domain already exists when reached, use it and
record the substitution before dispatch. No test-only placeholder production APIs.

Suggested ready-parent order after A/B: C, D, E, F, G, H, I, J, K, L, M, N,
O, P, Q, R. Follow actual dependencies, and skip an externally blocked parent
with an explicit record. Shared files are sequentially owned; no parallel edits.
At every parent gate, run the listed tests once and preflight/diff-check, record
the verified CPU scope, then move on. Mixed parent tasks stay open for their
real-audio/owner obligations. A mock success is never a production result.

### C — T6.57 durable take-stage lineage

Prerequisite: A's recipe identity interface stable, existing take-lineage types
understood. Existing `pipeline/take_lineage.py` already has ArtifactEvidence,
RequestEvidence, StageRecord, AttemptRecord and strict serialization. Reuse them.
`run/schema.sql` already has take/run/model/QA tables. Durable relational stage
and attempt relationships belong in the same SQLite file, never a second DB or
new independent JSON ledger. Existing `dub_ledger.json` compatibility must be
explicit: one authoritative lineage store, imported historical missing fields
remain unknown; never infer old stages from a fresh rerun.

Before C01, orchestrator freezes schema/API: versioned trace identity, take/run
key, request hash, batch ID/parent ID, attempt ordinal, effective seed, status,
ordered stage records and artifact references. Use current stage validation;
do not put audio bytes in SQLite. Migration must preserve existing rows and
foreign keys. If current generator lacks a catalog take binding, add that
binding in its own C06 unit rather than silently inventing a second take ID.

| Pair | Test file | Implementation file | Behavioral slice |
|---|---|---|---|
| C01 | `qa/test_take_lineage.py` | `pipeline/take_lineage.py` | Represent batch parent/child and attempt identity without claiming missing stages complete; reject duplicate IDs, self-parenting, impossible status transitions and invalid actual seeds. Preserve old serialized records. |
| C02 | `qa/test_catalog_db.py` | `run/schema.sql` | Add relational trace/attempt/stage ownership to the existing database: foreign keys, stable order, unique attempt keys, unknown/failed states, no audio blobs. Test fresh schema plus constraints. |
| C03 | `qa/test_catalog_db.py` | `run/catalog_db.py` | Versioned additive initialization/migration of C02; existing take/run/QA/history unchanged, repeated migration idempotent, interrupted transaction rolls back. No live state reset. |
| C04 | `qa/test_take_trace.py` (new) | `run/take_trace.py` (new) | Append/query typed trace evidence through existing DB connection: deterministic JSON only for variable options, content-bound stage chain, conflicting duplicate rejected, identical replay idempotent. |
| C05 | `qa/test_pipeline_components.py` | `pipeline/voice_synth.py` | Preserve adapter request/options/reference/attempt/stage evidence in returned items rather than dropping it; failed RVC stage cannot become skipped success. Synthetic adapters only. |
| C06 | `qa/test_generate_dub.py` | `run/generate_dub.py` | Bind one generation attempt to existing run/take identity and persist raw/RVC records using C04; unknown historical records remain unknown. Failure persists evidence without replacing accepted output. |
| C07 | `qa/test_generate_dub.py` | `run/generate_dub.py` | At actual post-DSP boundary capture measured input/output hashes and applied parameters, including a genuine skipped base-DSP stage. Never reconstruct it from final output. |
| C08 | `qa/test_audio_mastering.py` | `pipeline/audio_mastering.py` | Expose measured mastered-PCM and encoded/decoded-final evidence from actual processing boundaries via a backward-compatible result/callback contract; no metadata sidecars next to output audio. |
| C09 | `qa/test_generate_dub.py` | `run/generate_dub.py` | Persist C08 records after successful boundaries; interrupted mastering/encoding keeps known earlier stages and explicitly failed/unavailable later ones. |
| C10 | `qa/test_generate_dub.py` | `run/generate_dub.py` | Persist recursive batch-split parentage, exact line membership and attempted seeds; children reference failed parent, bounded retries retain every attempt, accepted history survives. |
| C11 | `qa/test_runner_viewer.py` | `run/runner_viewer.py` | Supported read-only take-trace command/view: ordered original/raw/RVC/DSP/master/final identities and statuses; missing take/stage reported unknown. Fixture SQLite, no reads of bin artifacts. |

C gate: `qa.test_take_lineage qa.test_take_trace qa.test_pipeline_components
qa.test_generate_dub qa.test_audio_mastering qa.test_catalog_db
qa.test_runner_viewer`. Round-trip a failed parent/two children trace and a
complete synthetic take; independently verify persistence after reopening DB.
The trace proves recorded boundaries, not subjective quality.

### D — T6.58 incomplete-generation failure propagation

Prerequisite: C's evidence/error contract stable. Existing adapter limit-hit and
unknown-completion rejection is implemented; test its consumers, do not redo it.

| Pair | Test file | Implementation file | Behavioral slice |
|---|---|---|---|
| D01 | `qa/test_pipeline_components.py` | `pipeline/voice_synth.py` | Adapter error carrying actual attempts must retain its evidence/type; valid-looking leftover WAV and missing adapter item cannot become successful synthetic output. |
| D02 | `qa/test_generate_dub.py` | `run/generate_dub.py` | A limit-hit/unknown completion with finite WAV never reaches final accepted publication; preserve earlier accepted bytes, retry seeds and retained failure artifacts. |
| D03 | `qa/test_generate_dub.py` | `run/generate_dub.py` | Resume after failed parent and split retries only reuses genuinely complete current takes; exhausted children stay failed; no unbounded requeue. |
| D04 | `qa/test_audition.py` | `run/audition.py` | Preview export cannot mark incomplete/failed synthesis as validated benchmark evidence; existing file does not override failure. |
| D05 | `qa/test_dub_supervisor.py` | `run/dub_supervisor.py` | Nonzero/incomplete child result and resume retain failure classification; supervisor success requires actual successful terminal result. |
| D06 | `qa/test_dub_qa_loop.py` | `qa/dub_qa_loop.py` | QA inventory consumes generation completion evidence; reject incomplete take despite usable file; distinguish absent legacy evidence from pass. |

D gate: the six consumer modules plus `qa.test_drama3_adapter` and
`qa.test_drama3_binding`; fixture a failed batch through preview, resume and QA.

### E — T6.48 legacy re-attestation compatibility

Use `run/rvc_retrain.py`'s existing migration guard and observed-artifact contract.
This queue implements fixture-tested migration, not live model-store rewriting.
Do not weaken containment or approve arbitrary symlinks. An allowed canonical
index-link representation needs explicit target-root/identity evidence; otherwise
keep it blocked and finish only the supported re-attestation path.

| Pair | Test file | Implementation file | Behavioral slice |
|---|---|---|---|
| E01 | `qa/test_rvc_migration.py` | `run/rvc_retrain.py` | Versioned re-attestation retains original weak v1 record unchanged, appends independently measured full-byte identity, and rejects wrong speaker/kind/root. |
| E02 | `qa/test_rvc_migration.py` | `run/rvc_retrain.py` | Idempotent unchanged re-attestation; same-size changed member requires new observation and cannot silently refresh old approval. Fail unavailable bytes. |
| E03 | `qa/test_rvc_migration.py` | `run/rvc_retrain.py` | Explicit canonical index-link representation only when allowed root and target identity are proven; reject escape, cycle, changed target and link substitution. Generic artifact trees retain existing no-symlink guard. |
| E04 | `qa/test_rvc_retrain.py` | `run/rvc_retrain.py` | Dry-run reports compatibility actions without mutation or launching training; interrupted write preserves original history, retry deterministic. |

E gate: migration/retrain/provenance/readiness tests; no real re-attestation or
promotion without a separate authorized operational step.

### F — T6.50 durable source-to-training-product provenance

Preserve existing decoded-WAV/feature/F0/sampler reconciliation. Do not implement
it again. Persist missing source ownership and consumption evidence; never launch
training or index building. Synthetic product files can exercise boundaries.

| Pair | Test file | Implementation file | Behavioral slice |
|---|---|---|---|
| F01 | `qa/test_rvc_dataset.py` | `mapping/rvc_dataset.py` | Deterministic source-to-slice identity with original source hash, verified intervals/group, exclusions; missing/ambiguous source ownership explicit, not inferred from basename alone. |
| F02 | `qa/test_rvc_step.py` | `run/rvc_step.py` | Carry F01 ownership into reconciliation output for decoded slices/features/F0; unexplained missing product fails, verified current unvoiced exclusion preserved. |
| F03 | `qa/test_rvc_step.py` | `run/rvc_step.py` | Persist effective filelist and actual-byte sampler inclusion/exclusion identities with exact reasons; preserve established sampler boundaries. |
| F04 | `qa/test_rvc_step.py` | `run/rvc_step.py` | Bind retrieval vector membership to observed feature identities and index bytes; shuffled/stale/missing products cannot masquerade as same index provenance. Mock index computation, not membership assertions. |
| F05 | `qa/test_rvc_provenance.py` | `run/rvc_provenance.py` | Versioned provenance accepts F01–04 evidence, rejects contradictory hashes/counts/ownership and preserves legacy unknown fields without invention. |
| F06 | `qa/test_rvc_step.py` | `run/rvc_step.py` | Completed-training/export provenance carries validated reconciliation; failed/interrupted runs retain evidence without claiming completion. Fixtures only. |

F gate: dataset, step, provenance, retrain tests; source→slice→sampler/index
reconstruction must survive serialization. Actual trained models remain untouched.

### G — T6.82 training identity migration

Prerequisites E/F and A's dependency helpers. Do not retroactively claim current
code trained historical weights. Unknown historical runtime remains unknown.

| Pair | Test file | Implementation file | Behavioral slice |
|---|---|---|---|
| G01 | `qa/test_rvc_retrain.py` | `run/rvc_retrain.py` | Version training identity from effective source/exclusion, preprocessor/trainer/feature/index code, pretrained bytes and executed runtime. Same-size changes stale only affected identity. |
| G02 | `qa/test_rvc_retrain.py` | `run/rvc_retrain.py` | Compatibility record links old identity to independently proven unchanged content, retaining completed/rejected candidate history; unprovable old identity stays explicit. |
| G03 | `qa/test_rvc_step.py` | `run/rvc_step.py` | Bind index construction seed/shuffle/clustering parameters and feature recipe; filename-only reused index cannot pass changed-input check. No index computation. |
| G04 | `qa/test_rvc_readiness.py` | `run/rvc_readiness.py` | Consume compatibility evidence without auto-promoting models or forcing unchanged retraining; affected stale identity is reported with reason. |

G gate: retrain/step/provenance/readiness tests. Report compatibility capability,
not completion of live migrations or acceptance of any candidate.

### H — T6.79, then T6.4 accepted-output consumers

Complete T6.79's CPU integration before T6.4's reconciliation layer. Reuse the
existing decoded-final verifier, production-decision evaluator and final hashes.
Do not author a second acceptance policy. Missing owner policy/evidence blocks
real release but does not prevent fixture-tested consumers.

| Pair | Test file | Implementation file | Behavioral slice |
|---|---|---|---|
| H01 | `qa/test_signoff.py` | `qa/signoff.py` | One current-final-byte eligibility result binds line/text/recipe/model/variant, quality result and required owner decision; stale/tampered/missing verdict rejected, preview remains non-approvable. |
| H02 | `qa/test_audition_verdicts.py` | `qa/audition_verdicts.py` | Review/export consumes H01 and captured page/audio identities; old ok never transfers to a replacement file or different fallback-format encode. |
| H03 | `qa/test_dub_qa_loop.py` | `qa/dub_qa_loop.py` | Separate physical coverage from accepted current-hash coverage via H01; failed/unknown/pending files counted honestly. No presence-based full PASS. |
| H04 | `qa/test_install_dub.py` | `run/install_dub.py` | Build deterministic complete accepted manifest from current mapping and H01; reject symlinks, absent rows, changed model/recipe/final bytes, duplicate paths and dropped-file output. |
| H05 | `qa/test_install_dub.py` | `run/install_dub.py` | Normal install/verify requires H04 full manifest. Any permitted diagnostic partial mode explicitly non-final; test only in synthetic game directories, never real Steam. |
| H06 | `qa/test_pipeline_report.py` | `run/pipeline_report.py` | Report physical/accepted/pending/drop counts separately; any stale/missing approval blocks complete/installed status. |
| H07 | `qa/test_dub_qa_loop.py` | `qa/dub_qa_loop.py` | T6.4 exact set reconciliation: every active path once, explicit drops, no unexplained carry/extras; derive live counts, use 11,933/795/12,728 only as dated checkpoint controls. |
| H08 | `qa/test_install_dub.py` | `run/install_dub.py` | Fixture overlay round trip checks every installed hash, stale/orphan paths, reinstall/resume and unchanged stock-VPK fingerprints. No claim of real in-game verification. |

H gate: signoff/audition-verdicts/dub-QA/install/report suites. Full real T6.4
requires accepted production bytes and owner in-game checks; that remains blocked.

### I — T6.6 and T6.41 owner-review evidence

This queue closes durable review mechanisms, not judgments. Never fabricate the
absent MEDIC-0110/PYRO-0251 judgments or resolve SPY-0571's bad/perfect conflict.
No actual owner-approved benchmark-to-bulk policy exists merely because code can
represent one. Keep the existing line-scoped rule until the owner chooses.

| Pair | Test file | Implementation file | Behavioral slice |
|---|---|---|---|
| I01 | `qa/test_audition_verdicts.py` | `qa/audition_verdicts.py` | Frozen feedback import preserves 176 records/142 bad/34 ok and explicit absent/conflicting cases, refuses malformed quoted TSV and stale capture bindings. Reuse completed classifier. |
| I02 | `qa/test_signoff.py` | `qa/signoff.py` | Explicit human correction record cites prior judgment and exact capture; absent/conflicting history cannot be silently overwritten or accepted by inference. |
| I03 | `qa/test_listening_page.py` | `qa/listening_page.py` | Immutable page/export binding for one actual HU take plus EN source, textbox and ok/bad; changed audio/page changes identity, exported unknown not accepted. |
| I04 | `qa/test_qa_rounds.py` | `qa/qa_rounds.py` | Ingest review only against exact round/page/take hashes; preserve criticism and previous decisions; interrupted import idempotent. |
| I05 | `qa/test_signoff.py` | `qa/signoff.py` | T6.41 exact Pyro textless owner-ear decision distinguished from ordinary short lexical audio; no ASR/train/holdout PASS manufactured. |
| I06 | `qa/test_rvc_readiness.py` | `run/rvc_readiness.py` | Consume I05 only for matching audition/candidate/model hashes and explicit owner-ear basis; stale candidate and donor veto remain blocked. |

I gate: review/signoff/rounds/readiness tests. Journal the three owner questions
once. Do not keep asking or rerendering to fill worker time. Policy expansion is
deferred to an explicit owner choice, not delegated to Qwen.

### J — T6.80 verifier enforcement without fabricated calibration

Prerequisites H and D; use current policy, preserve its uncertainty. Calibrating
new recognizers (T6.75) is excluded. Production with uncalibrated evidence must
remain blocked/review, while diagnostic preview stays explicitly non-approvable.

| Pair | Test file | Implementation file | Behavioral slice |
|---|---|---|---|
| J01 | `qa/test_generate_dub.py` | `run/generate_dub.py` | Remove short-token automatic pass as a sufficient condition: wrong/English/missing/non-speech one/two-token fixtures and ASR error cannot pass; nonlexical Pyro stays separate. |
| J02 | `qa/test_verifier.py` | `qa/verifier.py` | Explicit short-form REVIEW/owner-ear-required result when positive calibrated evidence absent; return reason and final identity, never substitute a synthetic score. |
| J03 | `qa/test_generate_dub.py` | `run/generate_dub.py` | Direct production entrypoint cannot default to verifier off or waive current checks; explicit isolated preview records non-acceptance; preserve custom-gate test seam without production bypass. |
| J04 | `qa/test_dub_supervisor.py` | `run/dub_supervisor.py` | Forward verifier policy/version on start and resume; reject stale/off-policy production resume. |
| J05 | `qa/test_step_dispatch.py` | `run/step_dispatch.py` | Graph synthesis/QA dispatch enforces same policy and final eligibility; diagnostic flags cannot leak into install/complete. |

J gate: generator/verifier/supervisor/dispatch/signoff tests. Benchmark-to-new-line
authorization implementation waits for an owner-selected versioned scope; record
that precise remaining requirement. No unilateral mass-approval mechanism.

### K — T6.47 closed one-entrypoint graph

Prerequisites H/J stable. Reuse existing RVC retrain and owner-audition handlers.
For each declared remaining step, orchestrator identifies existing callable/CLI
and argument contract before dispatch; never ask Qwen to infer the whole graph.

| Pair | Test file | Implementation file | Behavioral slice |
|---|---|---|---|
| K01 | `qa/test_catalog_db.py` | `run/catalog_db.py` | Zero-carry mapping produces verified no-op carry step with dependencies intact; nonzero fixture cannot silently skip required carry. |
| K02 | `qa/test_step_dispatch.py` | `run/step_dispatch.py` | Bind existing synthesis command to declared graph inputs/output identity and policy; execute injected fixture command only. |
| K03 | `qa/test_step_dispatch.py` | `run/step_dispatch.py` | Bind final QA and accepted-manifest generation; failed/unknown verdict blocks dependent install. |
| K04 | `qa/test_step_dispatch.py` | `run/step_dispatch.py` | Bind permitted install/verify to H manifest; owner-review remains ON/BLOCKED, no fabricated success. Synthetic overlay only. |
| K05 | `qa/test_catalog_db.py` | `run/catalog_db.py` | Reconcile all declared steps against actual handlers and truthful status reasons; stable hashes, stale downstream invalidation and no silently unbound required stage. |
| K06 | `qa/test_runner_viewer.py` | `run/runner_viewer.py` | No-argument launch, non-TTY output, interrupted detached-run attach/resume and blocked owner evidence through injected commands. Never invoke real production during fixture proof. |

K gate: catalog/dispatch/viewer/supervisor suites; fixture end-to-end path plus
deliberate interruption. Real accepted production smoke run remains GPU-blocked.

### L — T6.59 source-grounded routing, and T6.66 DSP engineering

Recount current unresolved paths; 400 is a checkpoint, not a target to force.
Evidence work is one source family / at most ten paths per worker. Orchestrator
supplies exact relevant source snippets/path identities so Qwen does not traverse
multiple code/data files. Sound ownership uncertain from text remains unresolved.

| Unit | Write scope | Deliverable and proof |
|---|---|---|
| L01-READ | None | Derive current unresolved `_mvm_` paths and preserved 29 exceptions using supported mapping APIs; orchestrator runs census, Qwen reviews one speaker slice. Save measured counts in Memory. |
| L02-DATA[n] | `mapping/variant_ownership.tsv` (new, one file) | At most ten paths: exact source hash/location, proposed actual owner/variant, evidence and verified/unresolved status. Do not adopt from filename or MvM subject alone. Orchestrator independently checks each cited source; unresolved rows cannot drive routing. |
| L03-T/I[n] | test: `qa/test_variant_profiles.py`; implementation: `mapping/variant_profiles.py` | Separate dispatches: consume one reviewed L02 family; change only explicitly verified paths, preserve all ordinary/robot/giant/mask/Bot Worker/competitive controls. Recount before/after. |
| L04-T/I | test: `qa/test_variant_profiles.py`; implementation: `mapping/variant_profiles.py` | T6.66 diagnostic options support pitch-only/filter-only/combined and measured unity/upward ratios without changing production defaults. Synthetic F0 signals and command fixtures; finite/domain validation. |
| L05-T/I | test: `qa/test_audio_qa.py`; implementation: `qa/audio_qa.py` | Report delivered post-DSP F0 separately from source/commanded ratio where existing CPU estimator provides valid evidence; unvoiced/tiny clips unknown, not successful pitch matching. |

L gate: variant/audio-QA suites plus current census and explicit unresolved list.
T6.59 only complete if all remaining paths have verified ownership. T6.66 audible
recipe selection needs identical post-RVC controls and owner listening; no DSP
default changes from synthetic signals.

### M — T6.70 turn ownership, then T6.72 scene integration

Requires B complete for composition integration. Ownership data can be authored
before B but cannot be guessed. Each of 28 recordings is its own bounded DATA
unit; split a long scene further if needed. MB-0027/0028 explicitly require
father/impersonation evidence. No audio-generation work in this queue.

| Unit | Write scope | Deliverable and proof |
|---|---|---|
| M01-T/I | test: `qa/test_dialogue_turns.py` (new); implementation: `mapping/dialogue_turns.py` (new) | Separate dispatches: loader validates line/text/source hashes, ordered turn IDs, owner, EN interval, HU span, pauses/overlap and verification state; ambiguous/missing ownership blocks scene. |
| M02-DATA[MB-ID] | `mapping/dialogue_turns.tsv` (new, one file) | One scene's source-backed intervals/text spans/owner evidence; exact-source excerpts supplied by orchestrator. If hearing is necessary, record unresolved/owner-ear-required, never fabricate intervals or actors from dashes. |
| M03-T/I | test: `qa/test_train_manifest.py`; implementation: `mapping/train_manifest.py` | Exclude verified mixed-ownership scene sources from solo identity training; preserve source groups/holdouts, no inferred clean solo slices. |
| M04-T/I | test: `qa/test_spike_drama3.py`; implementation: `mapping/reference_set.py` | Exclude verified mixed-owner sources from solo reference packs and use only verified turn-owned references; sparse pools fail explicitly. |
| M05-T/I | test: `qa/test_generate_dub.py`; implementation: `run/generate_dub.py` | Resolve one verified turn's HU span/reference/RVC owner into existing request contracts; missing/stale turn map blocks only that scene. Mock synthesis. |
| M06-T/I | test: `qa/test_generate_dub.py`; implementation: `run/generate_dub.py` | Compose returned per-turn PCM through B, preserving offsets, identities, evidence and final gate; missing/swapped/failed turn prevents publication. |

M gate: dialogue/train/reference/generator/compositor tests. Verified fixture
integration is distinct from 28 fully adjudicated scenes and real rendered output.

### N — T6.73 position-aware performance cues

Pinned backend support is a prerequisite, not an assumption. Orchestrator reads
installed syntax/serializer source without invoking GPU and freezes only supported
constructs. Unsupported point/region cues are rejected, not serialized optimistically.
This does not perform T6.74 auditions.

| Pair | Test file | Implementation file | Behavioral slice |
|---|---|---|---|
| N01 | `qa/test_synthesis_request.py` | `pipeline/synthesis_request.py` | Typed cue with lexical-text hash, position/span, kind and direction; validate anchors, ordering and stale text, keep lexical content unchanged. |
| N02 | `qa/test_drama3_binding.py` | `pipeline/drama3_binding.py` | Serialize only proven runtime syntax at correct supported positions, not all prepended; reject unsupported kinds/placements. Assert exact request bytes. |
| N03 | `qa/test_performance_cues.py` (new) | `mapping/performance_cues.py` (new) | TF2 cue loader binds stable line/text/source/owner evidence, separates proposed from approved and rejects stale anchors. Reuse existing equivalent domain if present. |
| N04 | `qa/test_generate_dub.py` | `run/generate_dub.py` | Approved cues reach actual requests and recipe identity; changed cue invalidates only affected take, unapproved cue never silently applied. |
| N05 | `qa/test_synthesis_request.py` | `pipeline/synthesis_request.py` | Chunking preserves cue/word positions and separate pause beats; no cue text leaks into lexical text or is silently lost at chunk boundaries. |

N gate: request/binding/cue/generator fixtures including sung-phrase, internal
breath and separated-pause structure. Actual acting quality requires T6.74 GPU
audition and owner decision. If backend cannot express a required cue, record
that blocker instead of inventing IPA/SSML support.

### O — T6.76, T6.77, T6.78 source-grounded mastering

Complete each sub-parent's CPU slice before moving to the next. Use mature
existing audio/DSP tooling, synthetic signal fixtures and authorized original
inputs; no neural denoising, ASR or model loading. Production threshold/recipe
adoption needs measured source controls and any required owner approval.

| Pair | Test file | Implementation file | Behavioral slice |
|---|---|---|---|
| O01 | `qa/test_audio_mastering.py` | `pipeline/audio_mastering.py` | T6.76 explicit preserve-leading/trailing-beats and breath/consonant-safe trim policy; synthetic quiet onsets/tails plus noise-only gap controls. Do not pretend amplitude alone identifies a phoneme. |
| O02 | `qa/test_generate_dub.py` | `run/generate_dub.py` | Propagate per-take approved trim/silence policy into mastering and recipe/lineage; missing policy uses conservative declared behavior. |
| O03 | `qa/test_timing_budget.py` | `qa/timing_budget.py` | T6.77 distinguish total slot, verified active spans and intentional pauses; unknown spans stay unknown, malformed/overlapping spans rejected. |
| O04 | `qa/test_audio_mastering.py` | `pipeline/audio_mastering.py` | Timing policy rejects corrections that violate supplied pause/active-span envelopes; preserve existing bounded duration behavior. Synthetic long-vowel/short-slot controls cannot alone approve HU intelligibility. |
| O05 | `qa/test_generate_dub.py` | `run/generate_dub.py` | Consume O03 timing evidence at final decoded gate and retain REVIEW for unfit takes; target_seconds remains wired, no global threshold relaxation. |
| O06 | `qa/test_audio_qa.py` | `qa/audio_qa.py` | T6.78 active-speech/short-form level and decoded true-peak measurement via existing mature tools; distinguish insufficient samples/unknown activity from silence/pass, test intersample peak and noisy gaps. |
| O07 | `qa/test_audio_mastering.py` | `pipeline/audio_mastering.py` | Consume explicit source-matched measured level targets without normalizing noise/gaps as speech; bound gain and decoded peak, preserve original defaults until evidence supports adoption. |
| O08 | `qa/test_generate_dub.py` | `run/generate_dub.py` | Bind measured final level/peak verdict and source-control identity into final checks; fallback MP3/WAV decode must use actual final bytes. |

O gate: mastering/generator/timing/audio-QA suites. CPU measurements on a bounded
source set can be recorded once; actual HU length contrasts, breaths and perceived
loudness still need the specified listening/calibration evidence.

### P — T6.81, T6.1 and T6.9 text/source review

Qwen can prepare contextual proposals, not approve its own Hungarian. Small
contexts: one targeted line or at most ten related corpus lines, never 50 full
scenes. Historical review TSVs are evidence, not an instruction to reapply old
edits. The orchestrator supplies current/source/history hashes and context in
each brief; Qwen need not reason across repository files.

| Unit | Write scope | Deliverable and proof |
|---|---|---|
| P01-T/I | test: `qa/test_verify_translation.py`; implementation: `qa/verify_translation.py` | Separate dispatches: deterministic current-corpus reconciliation by ID/text/tag/source hashes; classify historical suggestion already-addressed/still-valid/uncertain/rejected without changing translation. |
| P02-DATA[ID] | `qa/translation_current_review.tsv` (new) | Exactly one of ADMIN-0554, ENGIN-0049, HEAVY-0084, PAULI-0325, SCOUT-1644, SCOUT-0060, BLUTA-0045, SCOUT-1539: contextual exact proposal, source/current hash, slot constraint, owner-request versus new suggestion, unresolved question. No unapproved corpus edit. |
| P03-DATA[speaker,batch] | `qa/translation_current_review.tsv` | Cover current active corpus in stable speaker/scene order, max ten lines per unit; track reviewed current hashes and status, meaning/addressee/register/humour/idiom and proposed revision where necessary. Source ambiguity explicitly uncertain. Never regenerate completed translations. |
| P04-DATA[approved-ID] | one exact `translation/<speaker>.tsv` | ONLY after owner explicitly approves exact revision: apply one bounded change preserving IDs/other rows/history; independently run verify_translation tests and verifier. Without approval this unit is BLOCKED, not automatically queued. |
| P05-READ[ID] | None | T6.9 one of HEAVY-1275, MEDIC-0605, PAULI-0197: verify current text/source duration and any authorized current-take timing evidence, distinguish genuine spoken-fit unknown from counter artifact. No rendering. |
| P06-T/I | test: `qa/test_verify_translation.py`; implementation: `qa/verify_translation.py` | Only if still absent: retain explicit classifications of 11 stretched-scream warnings versus three spoken-slot risks; fail count/text drift honestly without rewriting text to silence warnings. |

P gate: validator tests, actual corpus reconciliation counts, hashes and review
cursor saved in journal/Memory. T6.1/T6.81 remain open wherever owner revision or
spoken fit is outstanding. Do not label Qwen proposals human-reviewed.

### Q — T6.68 source contamination and conditional T6.69 cleanup

No synthetic claim that music/reverb caused a defect. Source hashes, group
membership and selected-reference membership can be proven on CPU; actual
contamination/perceptual judgments may require owner listening. Do not inspect
historical bin outputs or import GPU models to resolve them.

| Unit | Write scope | Deliverable and proof |
|---|---|---|
| Q01-READ[group] | None | One bounded implicated source group: establish original paths/hashes, train/index membership and actually selected TTS refs. Start WHEAT-0127/0128 group 2b5614a4587c8918, then one echo-affected speaker per unit. |
| Q02-DATA[group] | `mapping/source_quality.tsv` (new) | Exact source interval, observed/evidenced contamination class, confidence and source citation; distinguish measured signal facts from owner-heard diagnosis and unknowns. No unverified exclusion flag. |
| Q03-T/I | test: `qa/test_train_manifest.py`; implementation: `mapping/train_manifest.py` | Consume explicitly verified, reviewed exclusions with hash invalidation and grouped-holdout preservation; test no blanket source deletion. Conditional on approved exclusion evidence. |
| Q04-T/I | test: `qa/test_spike_drama3.py`; implementation: `mapping/reference_set.py` | Apply same approved source exclusion to selected references, preserve controls/sparse-pool failure and recipe invalidation. |
| Q05-READ | None | T6.69 only after localized repeatable class: compare clean selection/exclusion baseline with ONE evidence-justified already-installed CPU cleanup method, predeclare matched controls and stop rule. If method needs GPU/download or repeatable evidence unavailable, record BLOCKED; do not implement a new denoiser. |
| Q06-DATA[authorized-comparison] | `mapping/source_quality.tsv` | Record exact original/derived hashes, method/version/settings and measured consonant/breath/identity control results from an authorized bounded CPU comparison. No adoption without required listening; no training run. |

Q gate: source evidence independently traced and applicable tests; null result
retained, no repeat identical experiment. Future source-to-output propagation or
retraining can remain GPU-blocked even after source audit is complete.

### R — remaining CPU evidence/probe/continuity slices

These are bounded deltas, not permission to repeat frozen experiments or build
speculative tooling. Skip existing capabilities after verifying their evidence.

| Unit | Write scope | Deliverable and proof |
|---|---|---|
| R01-T/I | test: `qa/test_rvc_roundtrip.py`; implementation: `qa/rvc_roundtrip.py` | T6.83 versioned HU probe-manifest validation: source-group disjointness, speaker/delivery coverage, exact text/reference/raw-WAV/model/index/config identities; retain English round-trip separately. No model execution. |
| R02-T/I | test: `qa/test_rvc_readiness.py`; implementation: `run/rvc_readiness.py` | Consume independent HU production-probe evidence only when exact parameters/hash/version match; missing HU evidence does not invent production readiness or erase English diagnostic history. Actual promotion criterion needs owner agreement. |
| R03-READ[speaker] | None | T6.49 current Administrator, then Pyro: compare candidate/installed identities, captured criteria and exact owner evidence through supported read-only paths. One speaker per unit; no promotion, GPU scoring or threshold waiver. |
| R04-READ[case] | None | T6.67 eight Bot Worker failures or T6.38 seven Pyro robot/two mask controls: one exact case at a time, reconcile frozen judgment and known stage/model/donor identities; unretained stage unknown. No new takes, no bin access. |
| R05-T/I | test: `qa/test_dub_qa_loop.py`; implementation: `qa/dub_qa_loop.py` | T6.3 retake manifest selects only current rejected/review final-hash cases, preserves reasons/history and isolates stage cause when measured; does not regenerate or relabel unknown cause as proven. |
| R06-T/I | test: `qa/test_audio_qa.py`; implementation: `qa/audio_qa.py` | T6.5 continuity consumes accepted final encodes only, groups speaker/variant/scene/batch, reports current level/timing/pronunciation evidence and unknowns without automatic identity/acting acceptance. CPU measurements only. |
| R07-T/I | test: `qa/test_dub_qa_loop.py`; implementation: `qa/dub_qa_loop.py` | Cross-batch continuity report retains controls and identifies measured outliers for owner review; changed final bytes invalidate old continuity verdict. Synthetic accepted-take fixture, no fake real corpus PASS. |
| R08-T/I | test: `qa/test_qa_rounds.py`; implementation: `qa/qa_rounds.py` | T6.3/T6.6 bounded final-hash review round resume: exact take identity, pending/negative persistence and no accidental take approval from recipe permission. |

R gate: relevant roundtrip/readiness/dub-QA/audio-QA/rounds suites. Actual probe
scoring, regeneration, voice judgments and complete-corpus continuity remain
blocked until the required actual audio/evidence exists.

## 9. Complete WORK coverage and excluded operations

This register covers **every one of the 47 top-level outstanding IDs** in the
2026-10-28 WORK snapshot. It maps work once; execution-contract references are
not extra tasks. Reconcile against current WORK on later sessions and never
reopen DONE items. `CPU slice` means useful implementation/review is executable,
not that the entire mixed task can be completed without GPU/owner evidence.

| WORK ID | CPU queue / status | Excluded or unresolved completion requirement |
|---|---|---|
| T6.56 | A | Actual dependency completeness must pass review; no GPU needed. |
| T6.57 | C | Actual future takes populate trace; historical unknown stages stay unknown. |
| T6.58 | D | CPU failure propagation proof; no new synthesis needed. |
| T6.59 | L01–03 | Unverifiable ownership needs source/owner adjudication, not guessed routing. |
| T6.63 | GPU excluded | Frozen top-k 30/4097 generation/comparison; do not recreate completed selection or invent a replacement experiment. |
| T6.64 | GPU excluded | Engine chunk comparison after T6.63 conditional signal. |
| T6.65 | GPU excluded | Matched RVC retrieval/protection conversions and listening. |
| T6.66 | L04–05 CPU slice | Identical post-RVC real controls and owner recipe selection remain required; generation/conversion excluded. |
| T6.67 | R04 CPU evidence slice | Stage-controlled donor experiment and owner donor/own-model decision. |
| T6.68 | Q01–04 | Perceptual contamination and output propagation may need listening/GPU. |
| T6.69 | Q05–06 conditional CPU-only | No cleanup before localized evidence; GPU method/retraining excluded. |
| T6.70 | M01–02 | Unresolved actor/interval/translation ownership requires actual evidence/owner. |
| T6.71 | B | Standalone component and fixtures can complete on CPU. |
| T6.72 | M03–06 CPU slice | Real verified turn rendering needs GPU and completed ownership. |
| T6.73 | N | Unsupported runtime cue semantics are a blocker; acting proof is T6.74. |
| T6.74 | GPU excluded | Full-chain acting auditions and owner listening. |
| T6.75 | GPU excluded | Whisper/HU/CTC acoustic calibration; no CPU fallback to evade GPU pause. Short-form enforcement is J, not calibration completion. |
| T6.76 | O01–02 CPU slice | Source/performance listening needed before subjective trim acceptance. |
| T6.77 | O03–05 CPU slice | Actual Hungarian length/slot/pause listening remains. |
| T6.78 | O06–08 CPU slice | Calibrate against appropriate originals/accepted short-form controls; no acceptance from arbitrary thresholds. |
| T6.79 | H01–06 CPU integration | Calibration and actual owner verdict consumers must use current evidence. |
| T6.80 | J | Owner benchmark-to-new-line policy decision and calibrated recognizer evidence remain. |
| T6.81 | P02/P04 | Exact owner wording approval and spoken fit; no automatic translation rewrites. |
| T6.82 | G | Live compatibility operations require verified actual evidence; no training. |
| T6.83 | R01–02 CPU contract | Actual source-disjoint HU probe generation/conversion/scoring and owner listening excluded. |
| T6.84 | GPU excluded; unopened | Only after persistent held-out raw failures and prior controls; no speculative backend install/rewrite. |
| T6.1 | P01/P03/P04 | Full corpus reviewed proposals are not human approval; only approved edits applied. |
| T6.2 | GPU excluded | Bulk synthesis requires actual model/recipe/benchmark/authorization gates. |
| T6.3 | R05/R08 CPU integration | Actual final-audio QA/re-render/owner review still required. |
| T6.4 | H07–08 CPU reconciliation | Full accepted output and real overlay/in-game round trip unavailable until production. |
| T6.5 | R06–07 CPU integration | Actual accepted whole-corpus identity/acting/continuity and owner outliers. |
| T6.6 | I and R08 | Three historical questions, held-out listening, owner policy decision remain. |
| T6.9 | P05–06 | Three genuine spoken-slot verdicts require current matched takes/listening. |
| T6.14 | GPU excluded | Generate/listen frozen 40 accent pairs; preserve existing request-pair tests. |
| T6.15 | GPU excluded | Full settled chain on 65-card/60-active frozen benchmark and owner approval. |
| T6.41 | I05–06 CPU decision path | Actual exact Pyro owner-ear verdict; never synthetic ASR pass. |
| T6.46 | GPU excluded; quality-gated | Production throughput measurement after recipe approval; no speculative worker/cache implementation. |
| T6.47 | K | Real accepted production smoke run GPU-blocked; fixture graph can complete. |
| T6.48 | E | Unverifiable artifact/link stays blocked; no live model rewrite in queue. |
| T6.49 | R03 and I06 CPU evidence | Actual Administrator diagnosis/Pyro owner-ear and model promotion decisions. |
| T6.16 | GPU excluded | Re-derive retired-stage output only after recipe acceptance. |
| T6.20 | GPU excluded | Same frozen full-speaker benchmark re-audition; no new convenient sample set. |
| T6.22 | Owner-access + GPU excluded | Historical bin design access needs specific permission; frozen replication must not be reinvented. |
| T6.27 | Owner-access/listening blocked | Existing measured-null experiment needs owner's ear; no repeat analysis or bin access. |
| T6.32 | Owner-access + GPU excluded | Recover exact frozen 240-take design only with permission, then replay; no new experiment. |
| T6.38 | R04 CPU evidence slice | Same-candidate stage experiment and exact Pyro owner-ear decision. |
| T6.50 | F | Source-to-product persistence can be fixture-proven; no actual training. |

### Long-run continuation rule

The next orchestrator may continue through every ready CPU card and repeat only
the indexed DATA units needed for new, unreviewed source paths/scenes/corpus rows.
Record stable cursors (task, speaker/group/IDs, current source/text hashes) in the
journal. A completed card is revisited only for changed inputs or a demonstrated
regression. Review can cover the entire current corpus in small batches, but
language uncertainty must remain explicit and owner approval is never delegated.

At pause: finish or safely preserve the current atomic pair, commit coherent
verified work, record exact RED if a test pair is incomplete, and list remaining
units/blockers. At resume: continue that pair before dispatching another writer.
No WORK/DONE edits in the medium/Qwen session; the owner/frontier orchestrator
will reconcile the journal and proofs afterwards.
