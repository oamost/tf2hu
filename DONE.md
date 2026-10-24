# DONE.md — proven work

`DONE.md` contains work that is finished **and proven**. Its tier structure is
identical to `WORK.md`; rows are moved here unchanged, with the Proof cell filled.

Rules:

- A row only appears here with reproducible evidence.
- Never delete history. Never rewrite a proven row's What/Why.
- Unproven or in-progress work stays in `WORK.md`.

---

## Tier 0 — Foundation and tooling

| # | What | Why | Proof |
|---|---|---|---|
| T0.1 | Create the repository skeleton and the six-directory contract (`input`, `output`, `thirdparty`, `pipeline`, `mapping`, `qa`) | Establish the dataflow and purity boundaries before any code exists | `qa/preflight.py` → PASS "directory contract": input, output, thirdparty, pipeline, mapping, qa (directories are recreated by preflight on a fresh checkout); extended to eight directories by T0.14 |
| T0.2 | Write and freeze `AGENTS.md` with the owner's derived rules (mission, asset roles, legacy non-authority, directory contract, hygiene, evidence, preflight, working style) | One immutable operating contract for all current and future agents | `AGENTS.md` header "Status: FROZEN"; loaded via `instructions` in `opencode.jsonc`; preflight PASS "AGENTS.md loaded by OpenCode" |
| T0.3 | Create `WORK.md` and a structurally equivalent `DONE.md` with tiered What/Why/Proof matrices, empty proofs by default | Single ground truth for outstanding and proven work | Preflight PASS "WORK.md / DONE.md tier symmetry" (9 tiers) and "tracker matrix columns" |
| T0.4 | Initialize Git on branch `main` | Versioned project history from day one | `git rev-parse --show-toplevel` → `/private/tf2hu`; preflight PASS "git repository": branch main |
| T0.5 | Configure project-local OpenCode: load `AGENTS.md`, enable the Superpowers plugin, keep config visible (`opencode.jsonc`, no `.opencode/`) | Agents must inherit the contract and Superpowers methodology automatically | Preflight PASS "superpowers plugin declared", "superpowers package installed", "AGENTS.md loaded by OpenCode"; after the session moved to `/private/tf2hu`, the Superpowers skill set (using-superpowers, brainstorming, writing-plans, TDD, systematic-debugging, verification-before-completion, ...) became visible to the session |
| T0.6 | Initialize Serena inside `thirdparty/serena_home` for project `tf2hu` with no hidden `.serena/` in the repo | Efficient symbol retrieval, project memories and LSP confined to the repo | `SERENA_HOME=thirdparty/serena_home serena project create /private/tf2hu --name tf2hu --ls python` → `thirdparty/serena_home/projects/tf2hu/project.yml`; preflight PASS "serena project bound to tf2hu", "no serena dotdir in repo", "serena memory subsystem"; live MCP `list_memories` returned the 5 `repo/*` memories after the session moved to the repo |
| T0.7 | Enable Agent Memory for the repository and register its project identity | Durable cross-session knowledge scoped to this repo | Project id `proj_afaeba397f0b409521c4feac`; preflight PASS "agent memory reachable" + "agent memory project registration"; live MCP `memory_status` → OK, `memory_search` returned the stored verified notes |
| T0.8 | Implement `qa/preflight.py` covering layout, hidden-file hygiene, knowledge-file hygiene, tracker symmetry, OpenCode/Superpowers, Serena, Agent Memory, game source, git and disk | Makes "repo init done" and every future session start verifiable, not assumed | `python3 qa/preflight.py` → `preflight: PASS (28 passed, 0 failed, 0 warnings)`, exit 0; all output goes to the single session log `log.txt` (checked again in T0.13) |
| T0.9 | Seed durable repository knowledge into Agent Memory | Future agents start informed instead of re-deriving the contract | Agent Memory notes (mission/roles, directory contract, knowledge policy, tooling, legacy inventory, initialization proof); `memory_search` returns them |
| T0.10 | Commit the initial scaffold as a coherent milestone | Clean starting point with reproducible content | `git log --oneline` → `33fd1be Initial repository scaffold, contracts, and preflight tooling` |
| T0.11 | Remove knowledge READMEs from all working directories and make Agent Memory the mandatory knowledge store | Knowledge Markdown goes stale quickly and clutters; one canonical, searchable store is more reliable | Deleted `input/`, `output/`, `thirdparty/`, `pipeline/`, `mapping/`, `qa/` README.md; `AGENTS.md` §4 "Knowledge storage (mandatory)" and §8 item 5; preflight PASS "no knowledge Markdown in working dirs"; 3 verified notes added to Agent Memory; 5 obsolete Serena memories deleted; `find . -name '*.md'` shows only `AGENTS.md`, `WORK.md`, `DONE.md` |
| T0.12 | Adopt a Python-first implementation policy: Python for everything we author, C#/C++ only as prebuilt external CLIs pinned under `thirdparty/` | One implementation language keeps the toolchain reviewable; the GPU/model ecosystem is Python; no second in-repo codebase | `AGENTS.md` §3 "Language and stack policy"; Agent Memory note on the Python-first decision |
| T0.13 | Enforce a single session-scoped `log.txt` with a tagged, line-oriented format | One durable record per session; agents target entries by tag instead of dumping whole files | `AGENTS.md` §5 "One log file only" + log-format rule; preflight PASS "single log file"; `.gitignore` ignores `/log.txt`; `qa/preflight_report.txt` removed; `qa/preflight.py` writes and truncates `log.txt` (`--new-session`) |
| T0.14 | Extend the directory contract with `run/` (orchestration) and `bin/` (artifacts), add the flatness rule and the §10 bootstrap/run/reproducibility rules | A fresh clone must become working through one no-argument entrypoint; workings stay flat and visible; generated artifacts never pollute source | `AGENTS.md` §4 rows `run/` and `bin/`, §4.1 "Flatness and artifacts", §10; `qa/preflight.py` → `preflight: PASS (28 passed, 0 failed, 0 warnings)` with the new "build artifacts confined to bin/" check and `bin/`+`thirdparty/` exemption in "no hidden files/dirs"; `run/` and `bin/` created by preflight; `.gitignore` ignores `/bin/` |
| T0.19 | Add `translation/` to the directory contract as the English→Hungarian corpus | Translations are invented data and must not pollute pristine `input/`; `mapping/` can rely on them later | `AGENTS.md` §4 dataflow line and `translation/` table row, §4 knowledge-storage list, §10 "Translation is a one-time artifact"; `qa/preflight.py` requires `translation/` and scans it for knowledge Markdown; `preflight: PASS (29 passed, 0 failed, 0 warnings)` |
| T0.20 | Drop the Proof column from `WORK.md`; `DONE.md` keeps it | Unproven work has no proof to show; 54 permanently empty cells were noise | `AGENTS.md` §7 rewritten; `WORK.md` 9 tier matrices now `What \| Why` with zero empty proof cells; `qa/preflight.py` checks "tracker matrix columns" and "DONE.md keeps the Proof column"; `preflight: PASS (29 passed, 0 failed, 0 warnings)` |
| T0.21 | Move trained models out of the repository to `/prod/audiomodels/tf2hu` and declare `bin/staging/` as the run staging area | Models are expensive, ours rather than third-party, and outlive any run; keeping them out of git and out of `thirdparty/` keeps the repo clean and the roles honest | `AGENTS.md` §2 asset role, §4 `thirdparty/` ("downloaded only") and `bin/` (staging), §5 single write exception, §10 "Trained models live outside the repository"; `qa/preflight.py` "trained model store" check (verifies, never creates); `preflight: PASS (30 passed, 0 failed, 0 warnings)` |
| T0.22 | Add a root `state/` directory for the orchestrator's content-addressed ledger, distinct from disposable `bin/` | The runner needs durable memory that stays readable when debugging; `bin/` is contractually never inspected and `run/` would bury it | `AGENTS.md` §4 `state/` row and §10 "State is the runner's memory, and it survives"; `.gitignore` `/state/`; `qa/preflight.py` requires `state/` and checks "state/ is gitignored"; `preflight: PASS (31 passed, 0 failed, 0 warnings)` |
| T0.23 | Adopt a single SQLite catalog/state database at `state/tf2hu.db` as index and ledger, with `schema.sql` committed and the database itself never committed | The project needs one trustworthy answer to "what belongs where" and "what is already done"; a binary database in git would be unmergeable and dirty on every run | `AGENTS.md` §11 "Catalog database and state"; `.gitignore` `/state/`; preflight PASS "state/ is gitignored"; tooling verified on this host: `sqlite` 3.54.0 (core), `sqlite-analyzer` and `sqlite-doc` (core), `sqlitebrowser` 3.13.1 (extra), `duckdb` 1.5.6 (extra) |
| T0.25 | Freeze the agent-orchestration contract: orchestrator/subagent model allowlists, 3 slots, shared-tree reviewed-diff workflow, verification by someone other than the author, quota stop rule, Qwen authorisation switch | Delegated work must be reviewable, isolated and honest; the owner must see what is dispatched without expanding anything | `AGENTS.md` §12; model IDs verified against the live catalog (`opencode/deepseek-v4.1-flash-free` variants low/high/max — no medium; `openai/gpt-6.1-sol#high`; `openai/gpt-6-sol#medium`; `openai/gpt-6-luna#medium`; `ollama/qwen3.8:27b-64k`) |
| T0.26 | Configure the GitHub remote and push `main` | The handcrafted translation corpus will be the most expensive irreplaceable asset; a single disk is not a backup | `git remote -v` → `origin https://github.com/oamost/tf2hu.git` (fetch/push); `git push -u origin main` → `[new branch] main -> main`, `branch 'main' set up to track 'origin/main'`, exit 0 |
| T0.27 | Restrict the legacy repository to method intel only: no copying of translations, transcripts, mapping tables or exported data | It will be deleted; anything copied creates a dependency on a source that will not exist, and its content is unverified | `AGENTS.md` §2 legacy asset role and §3 closing sentence inverted; `WORK.md` Tier 1 rewritten to intel-only rows; read-only subagents exempted from preflight so they can investigate without writing; §10's English-source sentence corrected on 2026-10-24 to drop the legacy repository and to say AI-assisted, human-reviewed |

## Tier 1 — Legacy method intel (`tf2datasetgen`)

| # | What | Why | Proof |
|---|---|---|---|
| T1.1 | Inventory the legacy repository for method intel only: layout, data formats (field names, never values), stage-by-stage pipeline, tool and model choices, coverage counts, strengths, weaknesses, abandoned approaches | Understand how the previous implementation worked before designing ours, without importing its content | Reproduced by two non-authors. `ses_e91888916ffetR2usQSV2gHont`: `run.py:74-106` (declared packages, `CLASS_PREFIXES`, `DIR_CLASS_MAP`, `CLASS_TTS_CONFIG`), `:390,440,520,579` (named functions), `:1475-1489` (eleven menu steps); `translate.py:16-21,114,228-342` (Ollama model, few-shot, profiles, grammar pass, fixes); `README.md:3,12,49-52` (F5-TTS chosen, XTTS v2 and Piper archived); `docs/COVERAGE_REPORT.md:13-49` (coverage figures). `ses_e9186e608ffecl8T3nGkNB4q64`: `du -sh` → 19M; `wc -c` → `tf2audio_mapping.json` 5,909,217 B, `run.py` 63,906 B; `dataset_v2/master_mapping.json` = dict, 9 class keys, 3,344 records, 0 empty `hu_transcript`, per-class 339/359/448/353/60/457/523/499/306; `tf2audio_mapping.json` = list of 11,633; `tf2audio_mappings/scout.json` 1,462 vs `dataset_v2/scout_mapping.json` 457; the two record shapes share only `class`. Logged as `[VERIFY] [PARTIAL]` in `log.txt`. |
| T1.2 | Distil the intel into a method assessment: what to adopt, what to avoid, what must be re-derived from the game, each tied to an observed weakness and an evidence path | Turn observation into a plan that builds on top of the old work rather than copying it | Agent Memory note "T1.2 legacy method assessment: what to adopt, avoid and re-derive". Every avoid-item carries a path: destructive mapping rebuild `run.py:528-533,552-572`; filename-only association `:741-765`; false packaging success `:1110-1140`; divergent translation entrypoints and dead context parameter `translate.py:18,282-306` vs `run.py:42,48,785-786`; two contradictory install targets `run.py:1218,1292` vs `install_hungarian_voices.py:23-24,95-106`; internally inconsistent coverage docs `docs/COVERAGE_REPORT.md:3,13-34,38-49`. |
| T1.3 | Capture the engine and operational constraints the legacy work discovered (override mechanics, path rules, format and loudness requirements) as Agent Memory notes | Preserve hard-won operational knowledge without copying files into the repo | Agent Memory note "T1.3 engine and operational constraints (verified against the installation)". Originally captured as legacy-reported with an explicit unverified flag, then corrected after the VPK spike: the "60 Pyro WAV" rule and the `mvm/` 191 figure were both refuted, and the format rule became per-file (MP3 stays MP3, the 60 WAV paths stay WAV) instead of per-speaker. |
| T1.4 | Cross-check the legacy coverage numbers against the current game build (VPK voice-line counts) before relying on them | Its picture of the corpus may be stale; numbers must be verified against the game we actually have | `PYTHONDONTWRITEBYTECODE=1 thirdparty/venv/bin/python qa/vpk_inventory.py --vpk "<game>/tf/tf2_sound_vo_english_dir.vpk" --json` (srctools 2.6.2, ~0.2 s), reproduced by the orchestrator after the spike author: 12,728 entries, all under `sound/vo/`, 12,668 `.mp3` + 60 `.wav`, zero non-audio; per-directory counts match the table below; CRC32 present for 12,728/12,728 and path+size+crc identical across two opens; two `--json` runs byte-identical (`cmp` exit 0). Refuted: "60 Pyro WAV" (the WAVs are 6 Scout head-turn sounds at root plus 54 taunt effects under `taunts/common/`; no path contains "pyro") and `mvm/` = 191 (true 4,041). |

## Tier 2 — Game extraction into `input/`

| # | What | Why | Proof |
|---|---|---|---|

## Tier 3 — Research and selection

| # | What | Why | Proof |
|---|---|---|---|

## Tier 4 — Pipeline components (game-agnostic)

| # | What | Why | Proof |
|---|---|---|---|

## Tier 5 — TF2 mapping bridge

| # | What | Why | Proof |
|---|---|---|---|

## Tier 6 — Dubbing production

| # | What | Why | Proof |
|---|---|---|---|

## Tier 7 — Installment and round-trip

| # | What | Why | Proof |
|---|---|---|---|

## Tier 8 — QA and feedback loop

| # | What | Why | Proof |
|---|---|---|---|
