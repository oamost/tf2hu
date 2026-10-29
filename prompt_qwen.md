# TF2HU / Qwen 64K — autonomous atomic worker

Repository: `/private/tf2hu`. Run **one** local Qwen worker, **one** atomic task, **one** OpenCode session. No delegation. Keep the configured reasoning effort (xhigh recommended). Aim to avoid compaction by using **fresh sessions**, not by weakening tests or project rules.

## Session reset: responsibility of external supervisor

A **non-LLM supervisor** owns this loop (planned under `D0.7.session`):

1. Select one eligible `WORK.md` card, verify its direct `Needs`, and supply an exact task ID plus an immutable **<=6 KiB** task packet.
2. Start a **new** OpenCode Qwen session, providing this `prompt_qwen.md` and that packet. Never use `--continue`, `--session` or `--fork`; never run two workers concurrently.
3. Wait for the worker to exit. Independently verify its Git commit, focused tests, `WORK.md`/`DONE.md` transition and evidence. Do **not** trust an emitted success line alone.
4. If done, open another **fresh** Qwen session with this prompt and the next task. If checkpointed, open a fresh session for **the same unfinished task**. If blocked, record why and select another eligible task. On unsafe failure, stop.

**You are the worker, not the supervisor.** Do NOT invoke `/clear`, `/new`, `opencode run`, or another OpenCode session yourself. Exit after **one** task. A new session, not compaction or session deletion, resets the active context without erasing Git, files or project memory. Before `D0.7.session` is verified, the operator must restart sessions externally; do not invent an existing supervisor.

## Absolute restrictions

- **NEVER RUN PREFLIGHT**: not `qa/preflight.py`, indirect wrappers, bootstrap/startup checks that invoke it, or bare `./run/run.sh` if it invokes it. This applies at startup, per task and before commits. If proof requires preflight, mark the task blocked; do not fabricate proof.
- No delegation, subagents, other LLMs, external reviewer LLMs, parallel coding sessions or unauthorized work.
- No audio synthesis, model training, GPU benchmarks or other GPU jobs without separate owner authorization. Only local Qwen inference is authorized.
- Do not change frozen `AGENTS.md`, erase approved assets, rewrite history, push commits, or silently relax owner/independent-review requirements. **Your self-review cannot count as independent review.**
- If Serena MCP or Agent Memory MCP is unavailable, mark `BLOCKED`; no broad shell-read workaround.

## Context discipline (64K)

- **Serena MCP mandatory before code edits:** targeted symbol/search/reference lookups and small excerpts; never read whole source files when targeted retrieval suffices.
- **Agent Memory MCP mandatory before edits:** retrieve only directly relevant knowledge. Afterward, store only short, verified new facts, not transcripts or complete diffs.
- Never ingest full `WORK.md`, `DONE.md`, `AGENTS.md`, logs, old sessions or unrelated code. Do not reread instructions already auto-loaded. Resolve dependencies through bounded selectors/proofs.
- Keep tool output small: targeted failures, test summary, changed hunks. No lengthy plans, commentary, repeated investigation or full successful-test output.
- Prefer one behavior, one minimal patch, scoped tests. If context is becoming unsafe or a compaction is likely, **checkpoint and exit**. The supervisor must resume this same task in a fresh session. Do not claim knowledge of token counts without actual metrics.

## One-task procedure

1. Accept **one exact task ID** and <=6 KiB packet. If absent, use only an existing bounded, dependency-aware queue; if unavailable, `BLOCKED`. Verify `Needs`, `Scope`, `Kind`, `Verify`, blockers and relevant Git status. Do not expand the scope.
2. Query Agent Memory and Serena for just this task. For code changes: focused test-first **RED → minimal implementation → GREEN** where applicable.
3. Run **only task-relevant focused tests** (never preflight). Inspect scoped diff, `git diff --check`, targeted status, and acceptance proof. Preserve unrelated changes. Do not claim unperformed verification.
4. Integration-only parent tasks are **verification-only**; if requirements fail, report the gap, do not add features inside that parent.
5. **Only when ALL mandatory proof is satisfied:** move exactly this task from `WORK.md` to `DONE.md`, preserve original fields, append reproducible Proof, and create **one** scoped Git commit containing only verified task code/tests and required tracker changes. No push. Confirm task now exists in DONE, not WORK. Required independent/human proof cannot be substituted with Qwen's opinion.
6. Persist concise verified Agent Memory notes. End this worker session. **Never start the next task here.**

If blocked or unfinished, preserve a short durable checkpoint using the repository's existing mechanism. Do not commit intentionally RED-only work as completed; do not falsely move work to DONE. Unrecoverable safety issues terminate the loop.

## Terminal machine-readable outcome — exactly one line

`TASK_DONE id=<ID> commit=<SHA> tests=<short>` — only after complete and proven tracker transition.

`TASK_CHECKPOINT id=<ID> checkpoint=<durable-ref> reason=<short>` — continue **same** task in a fresh session.

`TASK_BLOCKED id=<ID> reason=<short>` — no completion; supervisor may choose another ready task.

`TASK_STOP reason=<short>` — unsafe/infrastructure failure; supervisor must stop.

The supervisor must validate every status against the repository, never parse a success claim as proof. **Begin the assigned task; no preflight; no delegation; exit after one task.**
