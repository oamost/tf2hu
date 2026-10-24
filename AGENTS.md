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
- `/private/tf2datasetgen` — legacy reference repository. It is **read-only for
  this project**. Mine it for reusable data and information only (mappings,
  transcripts, translations, notes, coverage data). Never develop, refactor or
  fix it.
- `/private/SteamLibrary/steamapps/common/Team Fortress 2/` — the game
  installation. Use it **read-only** as the source for (a) audio extraction and
  (b) text extraction, and for (c) idempotency testing between extraction and
  installment. The **only** permitted write to this location is the final
  Hungarian installment (the mod/overlay that makes the game sound Hungarian).

## 3. The legacy pipeline is not granted

The legacy pipeline and its toolchain are **not** the baseline. Do not inherit
its tools, architecture or parameters by default. Every quality-relevant choice
(ASR/alignment, translation, TTS/voice cloning, post-processing, packaging) must
be researched and selected on evidence: options compared, trade-offs stated,
decisions recorded, and results measured. Reuse legacy *data* freely; re-derive
the *method* deliberately.

## 4. Directory contract

The repository is organized around one explicit dataflow:

```
input/  →  mapping/  →  pipeline/  →  output/  →  qa/  →  (feedback or install)
```

| Directory | Contract |
|---|---|
| `input/` | Pristine verbatims extracted from the game: audio, text, soundscripts, VPK-sourced stock data — anything original. Contains **no** data invented by us: no JSON, no mapping logic, no annotations, no derived metadata. This is exactly what the pipeline may consume. |
| `output/` | Finalized Hungarian dubbed voice lines, kept structurally equivalent to `input/` so the result is directly installable. Same purity rule as `input/`: finished audio only, no mapping logic or pipeline bookkeeping. |
| `thirdparty/` | Every external dependency: downloaded models (Hugging Face, etc.), Python packages/venvs, binaries, caches, tool data. Nothing third-party lives outside this directory. |
| `pipeline/` | The valuable, reusable engineering. Subdirectories are independent, composable components with explicit input/output contracts. Components must be **fully independent of TF2 implementation details** (where audio comes from, how text is associated, file naming, engine paths). Given conforming inputs, they must produce outputs without knowledge of the game. |
| `mapping/` | Everything TF2-specific: dictionaries, text↔voice↔speaker maps, context databases, voice profiles, path maps, pronunciation lexicons, and the glue that bridges `input/` to `pipeline/` and `pipeline/` to `output/`. |
| `qa/` | Quality assurance: automated and subjective checks that decide whether `output/` is fit for installment, and the feedback loop that sends problems back into `pipeline/` with adjusted parameters and evidence. Also hosts repository preflight tooling. |

A component that needs TF2 knowledge belongs in `mapping/`, not `pipeline/`.

### Knowledge storage (mandatory)

Standalone README/knowledge Markdown files inside the working directories
(`input/`, `output/`, `thirdparty/`, `pipeline/`, `mapping/`, `qa/`) are
**forbidden**. They go stale quickly, duplicate the truth, and clutter the
repository. This is a hard rule, not a style preference.

Durable repository knowledge belongs in **Agent Memory**, and using it is
mandatory, not optional:

- read/search Agent Memory before non-trivial work;
- add a verified note whenever something is learned, decided, measured or proven;
- correct, supersede or remove notes that become wrong or stale — never leave
  known-stale knowledge in place;
- keep notes concise and evidence-backed; no secrets, no guesses.

The only Markdown files we author are `AGENTS.md`, `WORK.md` and `DONE.md` at
the root. Third-party packages may ship their own docs under `thirdparty/`; do
not treat or edit those as project knowledge. Serena memories are not a
knowledge store for this repository; Serena is used for code intelligence only.

## 5. Filesystem hygiene

- **No hidden files or directories anywhere in the repository**, with exactly two
  exceptions: `.git/` and `.gitignore`.
- **No hidden temporary files** and no `*.tmp` clutter. Temporary work must be
  visible, live inside the repository, and be cleaned up after use.
- **No writes outside the repository.** Do not use `/tmp`, `/var/tmp`, home
  caches, or any other system path for project work. Point `TMPDIR` and tool
  caches into `thirdparty/` (for example `thirdparty/tmp/`).
- Harness infrastructure that is not project data is exempt and remains where its
  service requires it: OpenCode's own state, the Agent Memory service store, and
  the globally installed Serena binary. Project-local tool data must still live
  inside the repository where the tool allows it (Serena is configured that way).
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
  tiered matrices with the columns **What | Why | Proof**. By default every Proof
  cell is empty.
- New work is added to `WORK.md` only when it derives from the mission, the
  directory contract, or explicit human direction. Do not invent scope.
- When an item is completed **and proven**, move that row unchanged to the
  structurally equivalent tier in `DONE.md` and fill its Proof cell.
- `DONE.md` contains proven work only. Never delete history, never rewrite a
  proven row's What/Why to fit a later story.
- The human owner decides priorities and what is worked on next.

## 8. Mandatory preflight (every new session, agent or subagent)

Repository initialization is **not complete**, and no task may start, until
preflight passes. Every new session must, before doing anything else:

1. **Run** `python3 qa/preflight.py` and confirm every check is `PASS`.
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
- Commit coherent milestones only. Never force-push. Do not push unless the owner
  asks.
