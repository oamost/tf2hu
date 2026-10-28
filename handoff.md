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

**Finish one parent deliverable before starting the next:**
1. **T6.56:** complete content-bound production recipe invalidation.
2. **T6.71:** implement the game-agnostic timed-turn PCM compositor.

These are existing WORK tasks. The second component can be built/tested against
synthetic PCM without deciding Mann Brothers ownership. Real scene routing and
auditions remain T6.70/T6.72 and are not authorized by a compositor test pass.
The queue is sized for a substantial multi-hour session, potentially 6+ hours;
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
2. Read `AGENTS.md`, this file, and the two selected WORK rows. Verify Serena is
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
T6.56 stays open and queue B does not start. Do not weaken checks to finish it.

## 5. T6.71: game-agnostic timed PCM composition contract

After A's verified gate, build **only** `pipeline/audio_composition.py` and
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
- If A cannot close, keep working its bounded remaining units where justified;
  do not claim completion or switch to B to inflate progress. If both gates pass,
  stop with the two deliverables rather than inventing more tasks.
- No translation edits, arbitrary `_mvm_` reclassification, training/model
  promotion, generation permission expansion, install, package download or access
  to historical `bin/` artifacts belongs to this queue.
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
| B01–B16 | Waiting for A gate | — | No compositor files created by this handoff. |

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
