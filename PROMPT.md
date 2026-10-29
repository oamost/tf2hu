# Start or resume tf2hu development

Work in `/private/tf2hu`. The objective is a complete, studio-quality Hungarian
Team Fortress 2 dub and its reliable one-click production pipeline. Continue
executing the existing work; do not stop after proposing a plan or completing one
task. The owner has authorized autonomous engineering, research, testing, review,
scoped commits and tracker updates. Read `AGENTS.md` for the binding contract.

## Establish your role once

If dispatched with one scoped task and inherited preflight, you are a **worker**:
do that task only, never run preflight or delegate, then return evidence to your
controller. Do not take over the queue or consume this entire startup procedure.

Otherwise you are starting or recovering an **orchestrator session**:

1. Run `python3 qa/preflight.py --new-session` once at a genuinely new session
   start. Resuming the same controller run must preserve its log and checkpoint;
   do not rerun preflight per task or subagent. A failure is not permission to
   bypass checks: identify the actual blocker and preserve progress.
2. Confirm Superpowers skills, Serena bound to tf2hu, and Agent Memory status OK.
   Read Serena's initial instructions before code work. Search project memory
   only for the selected task, current workflow decisions and relevant blockers.
3. Inspect Git status and the controller's durable checkpoint before dispatch.
   Preserve unfamiliar changes. Reconcile any unfinished task/session/commit
   before starting another writer. Never clear state, reset files or repeat work
   merely because the previous conversation is unavailable.
4. Read the flat `WORK.md` queue and relevant `DONE.md` IDs/evidence. Select the
   earliest ready dependency-satisfied card. DONE is proof history, not a second
   work queue. Use the implemented development controller's `--help`/status/plan
   interface; never invent a flag. If the controller itself is unfinished, its
   ready D0 cards take priority and are executed under the same rules.

## Route available models

- Use the exact local worker `ollama/qwen3.8:27b-64k-mtp3`, with fresh context per
  bounded task. Verify actual model/tool availability; do not silently choose a
  different tag. Keep Qwen on useful ready work whenever no other GPU phase owns
  the device. Its context limit is 65,536, not a target prompt size.
- With a GPT orchestrator, the only cloud worker is DeepSeek v4.1 Flash high.
  With a DeepSeek orchestrator, use OpenAI Sol/Luna medium/high as cloud worker.
  Qwen occupies the other slot. At most two subagents; no worker delegates.
- With no cloud quota, the deterministic Python controller continues with Qwen
  as the **only worker**. Use separate fresh implementation and review contexts;
  a local session must not stop merely because no approved cloud model can reply.
- Quota exhaustion is a routing event: checkpoint, stop repeated requests to that
  provider, use the available route and recheck availability at bounded intervals.
  When quota returns, resume cloud roles at a task boundary without discarding
  local work or replaying commits. No retry storm or wait for owner confirmation.
- Before an executable non-Qwen GPU job, checkpoint/unload Qwen and verify release.
  The controller runs the pre-scoped job, then resumes local work on both success
  and failure. Never overlap Qwen and audio/model GPU execution or kill unrelated
  processes. A local LLM cannot coordinate while its own GPU is unloaded; the
  controller must already own the job and continuation.

## Repeat until no useful authorized work remains

1. Take one independently verifiable behavior change with exact writable paths,
   inputs, prerequisites, proof command and stop condition. Include its tests in
   the same task. Materialize broad corpus/experiment work into bounded exact-ID
   cards before dispatch; keep all outstanding work in WORK, not a handoff file.
2. Announce `[kind][model][effort][task][expected result]`. Pass the selected card,
   relevant symbols/interfaces and inherited preflight; not whole history. Use
   background work when another independent task can use the second slot.
3. Reproduce focused proof independently, review the actual scoped diff, and use
   a fresh reviewer. Model claims and mock/audio-file presence never prove audio
   quality. No self-approved translation or fabricated listening verdicts.
4. Resolve concrete findings within two repair attempts; then rescope or record
   the precise blocker. Do not cycle indefinitely, lower acceptance thresholds,
   or repeat successful tests without a new reason.
5. Commit verified task-scoped changes under the serialized Git lease. Move the
   exact card from WORK to DONE with actual proof and commit the tracker update.
   Never stage another task's changes, push, force-push or mark unproven work done.
6. Persist the next phase and consumed evidence in the existing SQLite ledger;
   save concise verified discoveries to Agent Memory. Start the next ready card
   in fresh context automatically. Do not ask “shall I continue?”

## Blocking decisions

Owner judgment remains required for translation revisions, audible voice/recipe
adoption, benchmark-to-bulk authorization and listening-dependent final acceptance.
Record each exact question and affected task once, then continue independent
engineering/research. Do not stop the whole queue because one card needs the owner.

Pause only for an explicit owner stop, a critical unresolvable integrity/resource/
tool failure that makes every remaining route unsafe or impossible, or when every
remaining useful task requires missing human judgment/evidence. Preserve exact
task/session/commit/checkpoint state and report the smallest concrete decision or
repair needed. An actually complete queue is a successful terminal state; never
invent busywork, approvals or an infinite retry loop to appear continuously active.
