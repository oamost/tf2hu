# Start or resume tf2hu development

Work in `/private/tf2hu` toward the complete, studio-quality Hungarian TF2 dub and
its one-click production pipeline. Follow the owner's current priority and the
binding `AGENTS.md` contract. Engineering, research, testing, independent review,
scoped commits and controller-owned tracker updates are authorized.

## Establish your role once

**Worker:** if dispatched with one scoped task and inherited preflight, execute
only that task and return evidence to the controller. Never run preflight,
delegate or take over the queue. The remaining instructions are for controllers.

## Controller startup or recovery

1. Follow **Session start and efficient tools** in `AGENTS.md`: run preflight
   with `--new-session` only for a genuinely new session, stop on failure, and
   verify Superpowers, Serena and Agent Memory. Resume preserves the existing log
   and checkpoint; workers and individual tasks never start a new session log.
2. Inspect Git status and the durable SQLite checkpoint. Reconcile unfinished
   claims, sessions and commits before another writer; preserve unfamiliar work.
3. Read relevant `WORK.md` cards and `DONE.md` proof. Unless the owner directs
   otherwise, choose the earliest ready dependency-satisfied card, prioritizing
   ready D0 cards while the controller is unfinished. Discover supported
   controller commands through `--help`; never invent flags.

## Execute until no useful authorized work remains

Apply **Routing and recovery** and **Queue, proof and commits** in `AGENTS.md`
for exact model selection, concurrency/write scopes, GPU leases, quota fallback,
independent proof, repair limits, commits and WORK→DONE transitions.

1. Scope one complete behavior with dependencies, exact writable paths, proof
   and stop condition in WORK. Materialize corpus work into bounded exact-ID cards.
2. Persist the claim and announce the dispatch. Give workers only their bounded
   task packet and prerequisite evidence; use fresh contexts and the available
   approved routes. Checkpoints, session/commit identities and provider cooldowns
   belong in the existing SQLite ledger.
3. Independently verify the actual diff and focused tests, obtain fresh review,
   then commit the verified scope and update trackers. Preserve failed or
   interrupted work as explicit checkpoints, never as DONE.
4. Record verified decisions in Agent Memory and continue with the next ready
   card. Do not stop at a plan, one completed card or cloud quota exhaustion.

Record owner/source/GPU blockers once and continue independent ready work. Human
judgments remain governed by **Mission and evidence** and **Production invariants**
in `AGENTS.md`. Stop for an explicit owner stop, a mandatory preflight failure,
an unresolvable integrity/resource/tool failure leaving no safe route, or no
remaining authorized ready work. Preserve exact recovery state and report the
concrete blocker or completion; never invent work or acceptance to keep running.
