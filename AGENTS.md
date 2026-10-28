# AGENTS.md — tf2hu working agreement

**Status: FROZEN.** This file is the repository's operating contract. It may only be
changed when the human owner explicitly authorizes a change in the current
conversation. Agents must never edit it on their own initiative.

---

## 1. Mission

Produce a complete, high-quality Hungarian dub of Team Fortress 2 from the game's
original English voices and voice lines, while preserving the original spirit,
humour, expression, timing and overall vibe of the game.

This is a private, in-house, single-person, non-commercial hobby project. It is
not distributed. Do not raise legal, copyright, licensing or distribution
questions, and do not add legal disclaimers or cautions; these are explicitly out
of scope by owner decision.

## 2. Repository and asset roles

- `/private/tf2hu` — the one and only development repository.
- `/private/tf2datasetgen` — legacy reference repository, **read-only**. It is a
  source of **method intel only**: how the previous implementation worked, what it
  did well, what it did badly, what it abandoned and why. **No content may be
  copied from it** — no translations, no English transcripts, no mapping tables, no
  exported data. Anything that looks like data must be re-derived from the game or
  authored here. It will be deleted once this intel is collected, and nothing in
  this project may depend on it. Never develop, refactor or fix it.
- `/private/SteamLibrary/steamapps/common/Team Fortress 2/` — the game
  installation. Use it **read-only** as the source for (a) audio extraction and
  (b) text extraction, and for (c) idempotency testing between extraction and
  installment. The **only** permitted write to this location is the final
  Hungarian installment (the mod/overlay that makes the game sound Hungarian).
- `/prod/audiomodels/tf2hu` — the **trained-model store**. Trained voice models
  are expensive to produce, are ours rather than third-party, and outlive any
  single run, so they live here, **outside the repository**, and are never
  committed or copied into it. This is the one place outside the repository where
  project data may be written.

## 3. The legacy pipeline is not granted

The legacy pipeline and its toolchain are **not** the baseline. Do not inherit
its tools, architecture or parameters by default. Every quality-relevant choice
(ASR/alignment, translation, TTS/voice cloning, post-processing, packaging) must
be researched and selected on evidence: options compared, trade-offs stated,
decisions recorded, and results measured. The legacy repository is evidence about
**method**, never a source of **data**: re-derive every artifact from the game or
author it here, and copy nothing out of it.

### Language and stack policy

- **Python is the implementation language for everything we author**: extraction
  glue, mapping, pipeline components, QA, orchestration and tooling.
- C# and C++ are allowed only as **prebuilt external tools invoked as
  subprocesses**, pinned under `thirdparty/`. Never introduce a second in-repo
  codebase in another language.
- Do not re-implement solved formats (VPK, KeyValues, audio codecs, DSP) from
  scratch. Use mature libraries and CLIs.
- Revisit this only with a measured bottleneck. Any native extension must be
  isolated behind an adapter and the evidence recorded in Agent Memory.

## 4. Directory contract

The repository is organized around one explicit dataflow:

```
run/  drives:  input/  →  translation/  →  mapping/  →  pipeline/  →  output/  →  qa/  →  (feedback or install)
```

| Directory | Contract |
|---|---|
| `input/` | Pristine verbatims extracted from the game: audio, text, soundscripts, VPK-sourced stock data — anything original. Contains **no** data invented by us: no JSON, no mapping logic, no annotations, no derived metadata. This is exactly what the pipeline may consume. |
| `translation/` | The English→Hungarian translation corpus: AI-assisted, human-reviewed text we author, keyed to the original line identity. It is invented data, which is exactly why it does not live in `input/`. `mapping/` may rely on it. Append-only: a completed translation is never regenerated, only extended when a new line arrives. |
| `output/` | Finalized Hungarian dubbed voice lines, kept structurally equivalent to `input/` so the result is directly installable. Same purity rule as `input/`: finished audio only, no mapping logic or pipeline bookkeeping. |
| `thirdparty/` | Every external dependency: downloaded models (Hugging Face, etc.), Python packages/venvs, binaries, caches, tool data. **Downloaded only** — models we train live outside the repo (see §2). Nothing third-party lives outside this directory. |
| `pipeline/` | The valuable, reusable engineering. Subdirectories are independent, composable components with explicit input/output contracts. Components must be **fully independent of TF2 implementation details** (where audio comes from, how text is associated, file naming, engine paths). Given conforming inputs, they must produce outputs without knowledge of the game. |
| `mapping/` | Everything TF2-specific: dictionaries, text↔voice↔speaker maps, context databases, voice profiles, path maps, pronunciation lexicons, and the glue that bridges `input/` to `pipeline/` and `pipeline/` to `output/`. |
| `qa/` | Quality assurance: automated and subjective checks that decide whether `output/` is fit for installment, and the feedback loop that sends problems back into `pipeline/` with adjusted parameters and evidence. Also hosts repository preflight tooling. |
| `run/` | Orchestration: `run.sh` and the scripts implementing it. Detects the environment, declared dependencies and the game installation; owns the closed workflow graph, the detached runner and the attaching viewer. Game-agnostic by default; TF2 step bindings live in `mapping/`. |
| `state/` | Machine state owned by the orchestrator: the content-addressed ledger (per-step inputs, outputs, parameters, code version), model identity records and run bookkeeping. Generated and gitignored, but **inspected** — it answers "what has already been done, and why". Never a source of truth for data, never hand-edited to change a decision, never cleared by a run (only by an explicit reset). `bin/` is disposable; `state/` is not. |
| `bin/` | Our own build and runtime artifacts **only**: bytecode, compiled extensions, scratch build output, and run staging (`bin/staging/`). Gitignored, created by preflight, never inspected, never hand-edited. Third-party downloads belong in `thirdparty/`, not here. |

A component that needs TF2 knowledge belongs in `mapping/`, not `pipeline/`.

### Flatness and artifacts

- Code is kept **flat**: one file per domain, no versioned or duplicated filenames
  (`qa_test1.py`, `qa_test2.py`), no subdirectories unless structurally required.
  A file owns a domain, not a scope.
- `input/` and `output/` are exempt: they mirror the game tree because
  installability depends on it. `thirdparty/` is exempt: it keeps the upstream
  layout. `bin/` is never inspected.
- Generated artifacts never land next to source. Bytecode is redirected to `bin/`
  via `PYTHONPYCACHEPREFIX` (or suppressed with `PYTHONDONTWRITEBYTECODE`), never
  committed and never left in a working directory.


### Knowledge storage (mandatory)

Standalone README/knowledge Markdown files inside the working directories
(`input/`, `translation/`, `output/`, `thirdparty/`, `pipeline/`, `mapping/`,
`qa/`, `run/`) are **forbidden**. They go stale quickly, duplicate the truth, and
clutter the repository. This is a hard rule, not a style preference.

Durable repository knowledge belongs in **Agent Memory**, and using it is
mandatory, not optional:

- read/search Agent Memory before non-trivial work;
- add a verified note whenever something is learned, decided, measured or proven;
- correct, supersede or remove notes that become wrong or stale — never leave
  known-stale knowledge in place;
- keep notes concise and evidence-backed; no secrets, no guesses.

The only Markdown files we author are `AGENTS.md`, `WORK.md` and `DONE.md` at
the root, plus the owner-authorized root `handoff.md` for temporary execution
instructions and handoff progress. `handoff.md` does not replace the work trackers
or Agent Memory. Third-party packages may ship their own docs under `thirdparty/`; do
not treat or edit those as project knowledge. Serena memories are not a
knowledge store for this repository; Serena is used for code intelligence only.

## 5. Filesystem hygiene

- **No hidden files or directories anywhere in the authored tree**, with exactly
  two exceptions: `.git/` and `.gitignore`. `bin/` and `thirdparty/` are exempt
  from inspection: `bin/` is never looked at, and third-party trees keep their
  upstream layout.
- **No hidden temporary files** and no `*.tmp` clutter. Temporary work must be
  visible, live inside the repository, and be cleaned up after use.
- **No writes outside the repository.** Do not use `/tmp`, `/var/tmp`, home
  caches, or any other system path for project work. Point `TMPDIR` and tool
  caches into `thirdparty/` (for example `thirdparty/tmp/`). The single exception
  is the trained-model store `/prod/audiomodels/tf2hu` (§2); nothing else outside
  the repository may be written.
- Harness infrastructure that is not project data is exempt and remains where its
  service requires it: OpenCode's own state, the Agent Memory service store, and
  the globally installed Serena binary. Project-local tool data must still live
  inside the repository where the tool allows it (Serena is configured that way).
- **One log file only:** `log.txt` in the repository root. It is gitignored,
  truncated at the start of a fresh session, and append-only for the rest of that
  session. Every tool and every piece of code that produces logs writes there;
  no other log or report files are created.
- **Log format is line-oriented and tagged** so agents can target entries with
  Serena's `search_for_pattern` instead of reading the file:
  `[<UTC ISO8601>] [<session>] [<TOOL>] [<LEVEL>] <event> key=value ...`.
  Query by tag (for example `\[PREFLIGHT\] \[FAIL\]`), never dump the whole log.
  Because `log.txt` is gitignored, pass `relative_path: "log.txt"` and
  `skip_ignored_files: false` to Serena.
- All third-party code, models, libraries and caches go to `thirdparty/`.

## 6. Evidence and definition of done

- A task is done only when it is **proven**: a reproducible command, test, diff or
  artifact that another agent can re-run.
- Record the proof, not the intention. "It should work" is not proof.
- Prefer measurable comparisons (quality metrics, listening protocol, coverage
  counts, round-trip diffs) over impressions.
- Keep generated audio and models out of git history; keep the scripts, mappings
  and evidence that reproduce them.

## 7. Work tracking

- `WORK.md` is the **single ground truth** for outstanding work. It is a set of
  tiered matrices with the columns **What | Why**. There is no Proof column:
  unproven work has no proof to show.
- New work is added to `WORK.md` only when it derives from the mission, the
  directory contract, or explicit human direction. Do not invent scope.
- When an item is completed **and proven**, move its What and Why unchanged into
  the structurally equivalent tier in `DONE.md`, where the **Proof** column is
  filled in.
- `DONE.md` contains proven work only. Never delete history, never rewrite a
  proven row's What/Why to fit a later story.
- The human owner decides priorities and what is worked on next.

## 8. Mandatory preflight (every new session, agent or subagent)

Repository initialization is **not complete**, and no task may start, until
preflight passes. Every new session must, before doing anything else:

1. **Run** `python3 qa/preflight.py --new-session` at the start of a fresh
   session and confirm every check is `PASS`. Subagents run
   `python3 qa/preflight.py` without the flag so they append to the current
   session log instead of truncating it. **Read-only subagents are exempt:** they
   must not write anything at all, including the log, and they inherit the
   orchestrator's verified preflight; they report findings back and the
   orchestrator does the logging.
2. **Read** `AGENTS.md` (this file) and `WORK.md`, and state which work item is
   being picked up.
3. **Superpowers** — verify the Superpowers plugin is active and its skills are
   visible to the session; confirm the agent is aware of it and will use the
   applicable skills (brainstorming, writing-plans, TDD, systematic-debugging,
   verification-before-completion, etc.). Superpowers never overrides this file,
   `WORK.md`, or human direction. Do not let its optional artifact directories
   (for example `.superpowers/`) violate the no-hidden-files rule; redirect any
   such artifacts to a visible repository path.
4. **Serena** — verify the Serena MCP is available and bound to the `tf2hu`
   project. Use it for efficient symbol/structural retrieval instead of dumping
   whole files. Serena is code intelligence only; repository knowledge goes to
   Agent Memory, never to Serena memories or Markdown files.
5. **Agent Memory** — **mandatory, not optional.** Verify the Agent Memory MCP
   responds (`memory_status` = `OK`). Before work, search it for relevant project
   knowledge. Whenever something new is learned, decided, measured or proven,
   add a verified note; correct, supersede or remove entries that became stale or
   wrong. Do not store secrets or unverified guesses.
6. **Confirm** in the first response of the session that preflight passed, that
   these rules are understood, and that `WORK.md` priorities will be respected.

If any check fails, stop and report it; do not work around a broken preflight.

## 9. Working style

- The human directs. Do not expand scope, redesign the mission, or make
  product-level decisions unilaterally. Ask when direction is genuinely unclear.
- Communicate in English. Hungarian is used for dub content (translations,
  voice direction, pronunciation notes), not for repository prose.
- Prioritize natural, in-character Hungarian over literal fidelity. Jokes,
  timing, tone and character voice matter more than word-for-word accuracy.
- Prefer targeted reads and symbol retrieval over whole-file dumps.
- Keep `pipeline/` components small, testable, deterministic where possible, and
  free of game-specific assumptions.
- Record research, decisions and learned facts in Agent Memory (mandatory), not
  in Markdown files inside the working directories.
- Commit small, coherent units rather than one gargantuan commit, so it stays
  traceable what changed and why. In an orchestrated session the orchestrator
  commits before every dispatch (§12). Never force-push. Do not push unless the
  owner asks.

## 10. Bootstrap, runs and reproducibility

**One entrypoint.** A fresh clone is made working by `run/run.sh` with **no
arguments**; that path must always work end to end. The same entrypoint also
accepts arguments so agents and CI can drive it non-interactively and flexibly.
The no-argument path may never depend on a flag being supplied.

**Bootstrap is a step, not a side effect.** `run/run.sh` detects the environment,
the declared dependencies and the game installation, and installs what is missing
into `thirdparty/` only. Downloads are a separate, resumable, checksum-verified,
offline-safe step and never start implicitly in the middle of a run.

**Game discovery is automatic and recorded.** The game installation is located on
the host without hardcoded paths (Steam library metadata first, then validation of
the expected VPK layout) and the resolved path is recorded in the ledger. A
missing or ambiguous installation stops the run with an honest reason instead of
guessing.

**The workflow is a closed, declared graph.** It is rendered as ASCII with one row
per step showing `FORCED`, `ON`, `OFF` or `BLOCKED` plus a human-readable reason.
Only genuinely optional steps are togglable; a step forced by a hash mismatch
cannot be disabled. Status text must never claim something that is not true. An
explicit, double-confirmed force-rebuild is the only escape hatch, and it
invalidates the downstream hashes it affects.

**Staleness is content-addressed.** Each step's output is keyed by the hash of its
inputs, parameters and code version. The runner derives what must run; that answer
is never hand-maintained and never guessed. Cheap exact fingerprints are preferred
over expensive whole-tree hashing — for Source content, the per-file CRCs already
present in the VPK directory index.

**Translation is a one-time artifact.** English sources are gathered from the
game itself and from public sources, then translated once through the translation
pipeline, AI-assisted and human-reviewed, together with the owner. A completed
translation is source data in `translation/` and is never regenerated. Only newly
arrived lines are translated and appended; existing translations change only when
the owner explicitly revises them.

**Runner and viewer are separate.** The work runs detached from the terminal; the
viewer attaches to a live run and survives terminal close or SSH loss, because
state lives in the ledger and `log.txt`, not in the TTY. With no live run, the
viewer shows the plan and the closed menu. Non-TTY output degrades to a plain plan
plus streaming log lines through the same code path.

**State is the runner's memory, and it survives.** The ledger lives in `state/`,
is gitignored, and is never cleared by a run. Deleting it is a reset: the runner
must then treat every step as stale and say so, never fall back to file
timestamps. Provenance that must outlive the ledger — what trained a model — is
also written next to the model in `/prod/audiomodels/tf2hu`, so lineage is never
lost with the index.

**Trained models live outside the repository.** A trained model is written to
`/prod/audiomodels/tf2hu` (§2), never into the repo, never into git and never
into `thirdparty/`. The ledger records each model by identity and hash, so a run
can prove which model produced which line without carrying the model itself.

**Runs start clean, but history is not destroyed.** Each run clears the previous
run's QA results, `bin/staging/` and orphaned outputs, then writes new outputs
through staging and atomic replacement. The ledger, trained models, provenance and
content caches are never cleared: they make incremental runs possible and they are
what proves a result.

**One source of truth for checks.** Dependency and layout checks live in one
shared module. Preflight is the fast read-only caller; bootstrap is the mutating
caller. Neither may duplicate the other's logic.

## 11. Catalog database and state

- **One database, one file:** `state/tf2hu.db`, SQLite, WAL mode, foreign keys on.
  It is not split into several files and it is not placed at the repository root;
  `state/` already owns durable machine state (§4).
- **Relational core, JSON only where the shape is genuinely variable** (per-line
  synthesis parameters, QA detail payloads). The domain is relationships and
  constraints; a document store would move integrity into application code.
- **The database is an index and a ledger, never the truth.** Human-authored truth
  stays in git as text (`translation/`, `mapping/`, `input/` manifests) and the
  database is rebuilt from it.
- **It stores identity, relationships, hashes and verdicts — never bytes.** No
  audio, no model weights, no log lines inside the database.
- **It is never committed.** `schema.sql` is the reviewable contract and *is*
  committed, together with migrations and loaders. `state/` stays gitignored, so
  the schema lives in `run/` — never inside `state/`, where it would be ignored.
- **Rebuilds are deterministic:** stable ordering and no wall-clock values in
  catalog rows, so two rebuilds are comparable with `sqldiff`.
- **Anything that cannot be regenerated must also exist as git-tracked text.**
  Human subjective sign-offs in particular are written to a text artifact, not only
  to the database. Losing `state/` may cost time, never judgement.
- **Tooling:** `sqlite3` for queries, `sqlite-analyzer` (`sqlite3_analyzer`,
  `sqldiff`) for internals and diffs, `sqlitebrowser` for inspection,
  `sqlite-doc` for the offline manual. DuckDB is allowed only as a read-only
  analytical client that attaches the SQLite file — never as a second source of
  truth.

## 12. Agent orchestration

**Model of work.** One orchestrator coordinates everything: it splits work,
dispatches subagents, collects results, verifies them, and consumes them in the
next step. Subagents never coordinate, never delegate and never spawn agents.

**Orchestrator model.** Only `opencode/deepseek-v4.1-flash-free#high`, `openai/gpt-6-astra#high`,
`openai/gpt-6-sol#medium`, `openai/gpt-6.1-sol#medium`,
`openai/gpt-6.1-sol#high` or `opencode-go/gemini-4-argon#high` (`gemini 4 argon high`). On any other model, stop and tell the owner before
doing project work.

**Subagent models.** Only `openai/gpt-6-sol#medium`, `openai/gpt-6-luna#medium`, `openai/gpt-6-luna#high`
or `opencode/deepseek-v4.1-flash-free#high`. Prefer GPT for code, tests and
research; DeepSeek when GPT is unavailable. The `glm-atomic` and `glm-readonly`
presets are forbidden for project work.

**Qwen.** `qwen-atomic64k` (`ollama/qwen3.8:27b-64k`) is **prohibited unless the
owner explicitly authorises it** in the current conversation. Two sanctioned
cases only: all other model quotas are exhausted and the owner asks for the queue
to run on Qwen, or the owner leaves the machine unattended and says Qwen may be
used. Qwen takes the whole GPU, so nothing else GPU-bound runs while it works, and
its tasks must be pre-scoped to fit a 64k context window. On "stop using Qwen" the
orchestrator stops dispatching immediately, terminates in-flight Qwen work and
records the mode as off; `run.sh` must honour the same switch deterministically.

**Spawn announcement.** Every dispatch is announced in one line before it starts,
so the owner sees it without expanding anything:
`[kind][model][effort][task][expected result]`, where `kind` is the nature of the
work — `coding`, `testing`, `researching`, `reviewing`, and so on.

**Slots.** At most 3 subagents at once. Open a slot only for work that is
independent of what is in flight, has a defined deliverable, and will be consumed.
One slot is fine when one task suffices; fill all three when the work genuinely
parallelises. Idle beats busywork.

**Shared tree, reviewed diffs.** There are no worktrees and no per-agent branches:
everyone works in the same checkout. A subagent's change is reviewed as its own
uncommitted diff, scoped to the files it was assigned, and the orchestrator commits
it to `main` itself with a message naming the task. Work is never left uncommitted.
Read-only research needs no scope.

**Exclusive write scopes.** Two subagents never write the same file, and parallel
tasks never overlap in scope. With a shared tree this is the only protection
against interference, so it is absolute. Uncommitted changes outside a subagent's
scope belong to someone else: never edit, revert or commit them.

**Dispatch hygiene.** The orchestrator commits its own work before dispatching, so
each subagent's diff is cleanly separable. Each subagent receives the repository
path, an instruction to read `AGENTS.md`, one small-to-medium scoped task, the
exact files it may write, what it must not touch, the proof command expected, and
a bounded output format (files changed, commands run with exit codes, evidence,
blockers). Pass paths and precise instructions, never pasted file contents.
Defining the task is the orchestrator's highest-leverage work: ambiguous scope is
the orchestrator's failure, not the subagent's.

**Background always.** Dispatch asynchronously and keep orchestrating; never block
while other work is available. Record what each task is expected to return, and
consume or explicitly discard every result.

**Verification.** A subagent's report is a hypothesis until someone other than its
author reproduces the proof — the orchestrator itself, or a different subagent. No
agent signs off its own work. Only then does evidence reach the trackers.

**Trackers and commits.** Only the orchestrator edits `AGENTS.md`, `WORK.md` and
`DONE.md`, and only the orchestrator commits to `main`.

**Quota.** If a GPT model reports usage exhausted, stop that task immediately, do
not retry, report to the owner, and continue with DeepSeek only after explicit
instruction. Never substitute silently.

**Failure.** At most two delegated attempts per task; after that the orchestrator
does the work itself or re-scopes it. No retry loops.

**Preflight.** Writing subagents run `python3 qa/preflight.py` (never
`--new-session`) in the shared checkout and log to the shared `log.txt` like
everything else. Read-only subagents run nothing and write nothing, including the
log: they inherit the orchestrator's verified preflight, and the orchestrator
records whatever they report.

**Resources.** CPU, RAM and GPU are unrestricted. The orchestrator must never
throttle, serialise or hold back work because of what else is running on the
machine — use whatever is free, including the last 10%. A job that cannot fit its
own memory requirement is a job failure to report, not a reason to delay other
work.
