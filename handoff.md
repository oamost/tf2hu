# Qwen-first workflow — design for owner approval

2026-10-29. Replaces the historical CPU-only handoff; its full text remains in
Git at `4442385:handoff.md`. `WORK.md` will be the only execution queue.

## Outcome and authority

Reach a complete, studio-quality Hungarian TF2 dub through an evidence-driven,
one-entrypoint pipeline. This change first establishes efficient development:
compact rules, atomic outstanding tasks, fresh-context local execution and
verified recovery when cloud quota is unavailable.

The owner has authorized engineering to continue unattended: research from
available sources, implementation, testing, independent fresh-session review,
commits and immediate tracker reconciliation. Translation revisions, audible
voice/recipe adoption and listening-dependent acceptance still require the owner.
Skip an externally blocked task in favor of another ready task; do not fabricate
decisions or repeat work to keep a worker busy.

## Execution design

- Default worker: `ollama/qwen3.8:27b-64k-mtp3`; verified installed, configured
  `num_ctx=65536`, `draft_num_predict=3`. The reported 60 tokens/s is not a measured
  acceptance criterion. Verify tool use and effective context through the harness.
- At most two subagents: one Qwen and optionally one OpenAI Sol/Luna medium/high
  or DeepSeek v4.1 Flash high. Cloud orchestrators: Astra/Sol/Luna medium/high or
  DeepSeek v4.1 Flash high. Resolve actual available IDs; never silently substitute.
- Keep Qwen on useful ready work whenever the GPU is not reserved for audio/model
  work. Before GPU execution, finish/checkpoint its current task, unload the exact
  model and verify release; resume Qwen after the GPU process terminates, including
  failure. Explicit owner stop wins. Do not kill unrelated processes.
- One shared checkout, exclusive assigned write scopes, serialized commits. A
  worker delivers a coherent behavioral slice with its tests, not arbitrary
  one-file fragments. One implementation writer at a time is the default; a second
  worker reviews or investigates an independent question.
- Fresh worker context per task. Supply the selected card, prerequisite evidence,
  exact writable paths, relevant symbols, verification command and stop condition.
  Load compact AGENTS, applicable skills, Serena and project Agent Memory; do not
  inject the entire backlog, DONE history or past conversation.
- A Python development supervisor uses documented OpenCode CLI/API sessions;
  model instructions alone are not a failover mechanism. Persist task claim,
  session IDs, base/commit identity, phase and verification result in the existing
  SQLite state database. Task definitions remain in tracked WORK, not a second
  authored registry.
- The supervisor owns scheduling and GPU/commit leases, so loss of a cloud model
  does not lose the queue. Stop retrying an exhausted provider, record the event,
  and continue eligible tasks on local Qwen without requiring a cloud reply.
  Unfinished changes are reconciled against the recorded scope before recovery.
- Offline cycle: fresh Qwen implementer, actual focused proof command, fresh
  read-only Qwen reviewer, corrections if needed, serialized scoped commit, move
  the exact task into DONE with evidence, then a fresh task session. A fresh
  same-model review is separate context, not diverse-model assurance or human
  listening. Failed verification never becomes DONE. At most two repair attempts
  before rescoping or recording a blocker.
- Commands have bounded execution and honest error handling. Never interpret a
  model's prose, process exit alone or an existing file as proof of acceptance.
  Resume avoids duplicate workers/commits; stop leaves a recoverable checkpoint.

## Tracker and contract design

- Condense AGENTS while retaining mission, directory/data purity, Python policy,
  filesystem/logging hygiene, preflight/MCP/skills, evidence, irreversible owner
  decisions, runtime/SQLite invariants and the new worker/commit policy.
- WORK becomes one flat table of atomic tasks, with stable ID, What, Why,
  dependencies, exact write scope, execution class (CPU/GPU/HUMAN), verification
  requirement and blocker. No essays, tier headings or duplicate execution matrix.
  A verification requirement is not claimed proof.
- Split mixed CPU/GPU/HUMAN parents into independently closable units. Preserve
  parent IDs in child IDs and carry all 47 existing outstanding parent obligations
  forward. Bounded repeated corpus/scene work names its selected IDs and cursor;
  completion requires full coverage, not a completed sample.
- Keep DONE's historical What/Why/proof intact. Append new atomic completions;
  add dated clarification where historical engineering proof could be mistaken
  for current language/audio acceptance. Preflight must validate the flat queue,
  unique IDs, dependency integrity and DONE separation instead of tier symmetry.
- Handoff remains a short temporary design/progress note, never another backlog.
  Completed items move to DONE as soon as independently proven and committed.

## Quality assessment and resulting priorities

Fresh census: 12,728 source paths, 11,933 active, 795 drops, zero carry, zero mapping
errors, 12,006 translation rows and zero nonempty regular active output files.
Frozen October 27 feedback has 142 bad / 34 ok judgments; it judges those captured
takes, not all future outputs. Eight specifically cited translation rows still
contain the wording under review.

Drama 3 → RVC → source-matched DSP → mastering → final encoding is the selected
production candidate, not proven best or studio-ready. Preserve existing work;
compare alternatives only through controlled, hardware-feasible, held-out tests
when current-path failures justify them. Structural translation checks, English
RVC round trips, objective similarity and model readiness do not prove natural
Hungarian acting. The existing backlog covers the principal quality categories;
its main defects are mixed scopes and missing executable development automation.

Priorities: reliable provenance and failure propagation; source/speaker/turn
ownership; contextual Hungarian review; controlled raw-synthesis and RVC/DSP
experiments; pronunciation/short-form/timing/loudness calibration; immutable
owner review; full-chain held-out validation; then incremental bulk production,
whole-corpus continuity, accepted-byte installation and actual in-game listening.
Complete bootstrap/offline/resume/graph integration before claiming one-click
production. Human review pauses are explicit, not automatic success.

## Verification and preserved work

- Start baseline: `python3 qa/preflight.py --new-session`: 32 PASS.
- Existing user/prior-agent work: uncommitted A05 fingerprint tests in
  `qa/test_production_recipe.py`; preserve them. A01–A04 are already committed
  through `4442385`; do not redo them. T6.56 remains incomplete.
- Verify tracker migration preserves every outstanding obligation and every
  historical DONE row. Check compact-contract invariants and actual model config.
- Exercise supervisor with fixture sessions for quota exhaustion, fresh contexts,
  failed tests, scoped commits, interruption/resume, owner-blocked tasks, two-slot
  limit and GPU unload/resume. Then run a bounded real local task through tools,
  proof, review and commit; network-disabled continuation needs an explicit test.
- No production-quality claim follows from development-controller tests.

## Status

Design awaiting owner approval. Both read-only audits were consumed. Qwen's
finding that only retraining/audition handlers are bound is supported by source;
plan exit 0 is not itself a false production-success claim, and evidence-current
verification without retraining is legitimate. Distinguishing per-step evidence
from whole-workflow success needs explicit coverage, not unconditional reruns.
The cloud review's historical inventory assertion was replaced by the fresh
census above. No implementation has been started for this design.
