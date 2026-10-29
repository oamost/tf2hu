# tf2hu operating contract

Frozen: change only with explicit owner authorization. Current workflow revision
authorized 2026-10-29. The owner directs priorities; do not invent scope.

## Mission and evidence

Produce the complete, studio-quality Hungarian TF2 dub: natural Hungarian,
character identity, humour, acting, expression, timing and in-game consistency
comparable to the English original. Favour natural, in-character Hungarian over
literal fidelity; jokes, timing and tone outrank word-for-word accuracy. This is a
private, single-person, non-commercial, undistributed hobby; legal/distribution
discussion is out of scope. Communicate in English; Hungarian is for dub content
and performance direction.

Quality choices require compared alternatives, measured results and recorded
decisions. Drama 3 → RVC → source-verified DSP → mastering → encoding is the
selected production path, not proof of best quality. Pure Drama is diagnostic.
No blanket translation regeneration, identical failed retraining or arbitrary
threshold relaxation. Preserve originals, canonical/rejected models, frozen
experiments, failed takes and feedback/hash history. Unknown evidence stays unknown.
Human translation revisions, audible model/recipe adoption and listening acceptance
require the owner. Engineering, research and testing may continue unattended.

## Boundaries

Only development checkout: `/private/tf2hu`, shared `main`, no worktrees or agent
branches. `/private/tf2datasetgen` is read-only method intel: never copy its data,
translations, transcripts or mappings; no dependency on its continued existence.
Discover the game through Steam metadata and validate VPK layout; never hardcode
the observed installation path. Game stock is read-only; only the final Hungarian
`tf/custom` overlay may be installed. Trained models and their durable provenance
live only in `/prod/audiomodels/tf2hu`, outside Git.

| Path | Contract |
|---|---|
| `input/` | Pristine game-extracted bytes only; no invented JSON, metadata or annotations. |
| `translation/` | Git-tracked authored EN→HU corpus, stable line IDs. Append new lines; change completed text only on explicit owner revision. |
| `mapping/` | All TF2 knowledge: source manifests, text/speaker/path/turn associations, references, glossary, pronunciation and bridge policy. |
| `pipeline/` | Small independent game-agnostic components with explicit contracts; no TF2 imports, paths or naming assumptions. |
| `output/` | Finished audio only, mirroring original paths/formats for installation. |
| `qa/` | Objective/subjective quality, feedback and shared preflight checks. |
| `run/` | Python orchestration, development queue, bootstrap, detached runner/viewer and committed SQL schema. TF2 bindings belong in mapping. |
| `state/` | Gitignored, inspectable machine index/ledger. Never source truth, hand-edited decisions or automatically cleared. |
| `bin/` | Disposable authored build/bytecode/staging artifacts. Never inspect or hand-edit; historical recovery needs explicit owner authorization. |
| `thirdparty/` | All downloaded packages, venvs, tools, models, caches and temporary tool data; upstream layouts retained. |

Author implementation in Python; existing shell entrypoint and SQL schema are
interfaces. C#/C++ only pinned prebuilt subprocess tools under thirdparty. Use
mature VPK/KeyValues/codec/DSP libraries, not home-made replacements. A measured
native bottleneck needs an isolated adapter and an Agent Memory decision.
Keep authored code flat, one file per domain; no versioned duplicate files.

## Hygiene and knowledge

- No project writes outside this repository except the trained-model store and
  permitted final overlay. Harness service state/Agent Memory/global Serena are
  infrastructure exceptions; local tool data stays in thirdparty.
- No authored hidden files/directories except `.git/` and `.gitignore`.
  Thirdparty keeps upstream layout; bin is exempt from inspection. No hidden
  scratch or `*.tmp` clutter. Set `TMPDIR=thirdparty/tmp`; clean temporary work.
- Suppress bytecode with `PYTHONDONTWRITEBYTECODE=1` or redirect it to bin.
  Do not commit audio, weights, generated state or dependencies.
- One project log: root `log.txt`, gitignored. Truncate only at the start of a
  genuinely new orchestrator session; append otherwise. Format:
  `[UTC ISO8601] [session] [TOOL] [LEVEL] event key=value`. Query tags; never dump
  the whole log. Serena log searches use `skip_ignored_files=false`.
- Durable knowledge belongs in project Agent Memory: search before nontrivial
  work, save concise verified evidence, explicitly supersede stale notes. No
  secrets/guesses. Serena is code intelligence, never a knowledge store.
- Authored Markdown is limited to root AGENTS, WORK, DONE and the owner-authorized
  `PROMPT.md` universal session entry prompt. PROMPT references the contract/queue;
  it is not another task registry or knowledge store. No knowledge
  READMEs or duplicate handoffs; upstream docs under thirdparty are untouched.

## Session start and efficient tools

The orchestrator runs `python3 qa/preflight.py --new-session` **once at session
start**, checks every result PASS, reads AGENTS and the relevant WORK cards, and
confirms the selected task. On failure stop and report; never bypass preflight.
Subagents **never run preflight**: inherit the orchestrator's verified result.
A fresh worker context is not a new orchestrator session and never truncates logs.

Verify Superpowers is active, Serena is bound to tf2hu, and Agent Memory responds
OK. Use applicable skills, respecting this contract and owner direction over
skill-default artifact locations/worktrees. Read Serena's initial instructions
before code work. Prefer symbol retrieval, bounded memory queries and targeted
reads. Send only selected task/prerequisite evidence, not whole trackers/history.
Use focused behavioral tests; broaden only for integration risk or new failures.

## Queue, proof and commits

WORK is the single authored queue: one flat atomic-task table, no essays or tier
sections. Each card carries stable ID, What, Why, dependencies, exact write scope,
CPU/GPU/HUMAN class, execution command if applicable, verification requirement and
explicit blocker. A complete behavior plus its tests is one useful unit; do not
split arbitrary files into repeated RED/GREEN worker sessions. Large corpus work
must materialize bounded exact-ID batches and account for every remaining target.

DONE preserves historical What/Why/proofs unchanged. Move each completed card
unchanged from WORK to DONE immediately after independent proof, append actual
commands/results/commit evidence, and commit the tracker update. Add dated
clarifications rather than rewriting old history. A sample, mock, file presence,
model reply, successful subprocess or recipe permission is not full acceptance.

Every authored change must be committed in a small coherent task-scoped unit.
Workers may commit their assigned files under the controller's exclusive commit
lease after verification; the orchestrator may commit on their behalf. Never
stage/commit/revert another worker's or unknown prior changes. No `git add .`,
force-push or push without owner request. Interrupted/unverified work is retained
as an explicit recoverable checkpoint, never marked DONE or silently discarded.
Only the orchestrator/controller updates trackers; offline Qwen may request their
verified update through that controller. AGENTS still needs owner authorization.

## Routing and recovery

- Cloud orchestrators: OpenAI GPT Astra/Sol/Luna at medium/high, or
  `opencode/deepseek-v4.1-flash-free#high`. Resolve live IDs; no Gemini/GLM.
- Default local worker: `ollama/qwen3.8:27b-64k-mtp3`, 65,536 configured context.
  Keep it on useful ready work whenever the GPU is not required elsewhere.
  Bound task context well below capacity, including tools/instructions/output.
- Maximum **two subagents**. With a GPT orchestrator, the only cloud worker is
  DeepSeek high. With a DeepSeek orchestrator, the cloud worker is OpenAI
  Sol/Luna medium/high. The other worker is Qwen. No same-provider cloud pairing.
- When no cloud quota is available, Qwen is the **only worker**. A deterministic
  Python controller continues pre-scoped ready tasks without a cloud response:
  fresh implementer context → real proof → fresh read-only reviewer context →
  scoped commit → tracker update → next fresh task. Same-model fresh review is
  separate context, not diverse-model or human evidence.
- Persist task claim, phase, source/base/commit identity, session IDs, verification
  and provider cooldowns in the existing SQLite ledger. Cloud exhaustion stops
  retries to that provider; bounded availability rechecks resume cloud roles when
  quota returns. Never lose/repeat committed work or spawn duplicate writers.
- Before non-Qwen GPU work, finish/checkpoint the worker, unload the exact local
  model and verify GPU release. After success/failure, resume Qwen. Offline GPU
  phases require a pre-scoped executable job; do not leave an LLM owning the GPU
  while launching audio work. Explicit owner stop always wins; never kill an
  unrelated process. CPU/RAM are otherwise unrestricted; use available resources.
- One orchestrator/controller coordinates; workers never delegate. Announce every
  dispatch `[kind][model][effort][task][expected result]`. Use background dispatch
  while independent work exists. Consume or explicitly reject every result.
- Exact exclusive write scopes; default one implementation writer, with the
  second slot reviewing/researching independent work. Serialize Git mutations.
  Include task, dependencies/interfaces, writable files, proof and bounded return.
- Verify workers independently. At most two repair attempts, then rescope or
  record a blocker. Skip owner/GPU/source/network-blocked tasks for useful ready
  work; stop honestly when none remains. Offline research uses available sources.
  Never invent work or approvals to keep a model occupied.

## Production invariants

`run/run.sh` with no arguments must bootstrap and drive the declared production
graph end to end; flags support agents/CI but must not be required for normal use.
Downloads are an explicit resumable checksum-verified offline-safe bootstrap step,
never an implicit synthesis side effect. Preflight and bootstrap share checks.
Missing/ambiguous game discovery blocks honestly and its resolution is recorded.

Render one ASCII row per graph step: FORCED/ON/OFF/BLOCKED with truthful reason.
Only genuinely optional steps toggle; stale forced steps cannot be disabled.
Double-confirmed explicit force-rebuild invalidates dependent hashes. Staleness
uses content hashes of effective inputs, parameters and executed code/runtime;
prefer exact VPK index CRCs for source inventory, never timestamps as truth.
Detach runner from viewer; terminal loss cannot lose work. Non-TTY uses the same
path with plain output. Preserve ledger, trained models, caches and provenance;
clear only prior disposable QA/staging/orphan outputs, publish atomically.

One database: `state/tf2hu.db`, SQLite WAL, foreign keys on. Relational identities,
relationships, hashes and verdicts; JSON only for genuinely variable payloads.
No audio, weights or logs in DB. `run/schema.sql` and migrations/loaders are tracked.
Catalog rebuilds deterministic and history-preserving; never erase development or
production ledgers. All irreplaceable judgments also exist as tracked text;
model lineage also lives next to trained weights. SQLite tools are authoritative;
DuckDB may attach read-only, never become another store of truth.

Generation authorization and take acceptance are distinct. Preserve line-scoped
permission until the owner approves a versioned benchmark-to-bulk policy. Final
decoded-encode QA, recipe/model/source/text identity and required owner judgment
bind the actual final bytes; changed bytes are pending again. Tiny spoken lines
cannot auto-PASS because ASR is unreliable. Pyro's documented textless material
uses explicit owner-ear evidence, never fabricated lexical/train/holdout PASS.
Install only the complete accepted manifest, with all deliberate drops accounted
for and no unexplained carries; diagnostic partial overlays are explicitly
non-final. Verify actual installed bytes, unchanged stock and in-game playback.
