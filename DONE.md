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
| T2.3 | Extract stock text (captions, soundscript text, localization) into `input/` | Text is the translation ground truth and must stay verbatim | `PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=. thirdparty/venv/bin/python mapping/extract_text.py --verify` exits 0: `verified: 46/46 byte-identical   problems: 0`. Independent comparison of `mapping/manifest_text.tsv` with `mapping.extract_text.collect()` matches all 46 source/path/size/CRC32 tuples: 42 VPK files and four loose English/Hungarian localization and caption files. |
| T2.2 | Extract stock audio into `input/` preserving original paths and names | Pristine, layout-faithful source material | `mapping/extract_audio.py` → `entries: 12728 / wrote: 12728 / verified: 12728/12728 byte-identical   missing: 0   mismatched: 0`; a second run reported `wrote: 0   kept (already correct): 12728` in 0.8 s, so correct files are never rewritten; `input/` is 504 MB on disk and the audio stays out of git (`.gitignore` covers `*.mp3`/`*.wav`). |
| T2.4 | Extract stock context metadata (speaker/class/event associations as the game defines them) into `input/` | Preserve game-native context without inventing mapping | `input/scripts/` holds the 21 `talker/*.txt` response-rule files and the 21 `game_sounds*` soundscript files, byte-identical to the archive (`mapping/manifest_text.tsv`, 42 vpk rows, all verified). These are the associations as the game defines them rather than a derived table, because `input/` admits no invented data: `mapping/context.py` reads the same files to resolve a line's situation, and `mapping/text_sources.py` reads the same soundscripts to resolve MvM text by event identity, so the shipped rules are demonstrably sufficient. |
| T2.5 | Build a hash/count manifest of the extraction in `mapping/` | Base for completeness and round-trip proofs | `mapping/manifest_audio.tsv`: 12,728 rows plus header, columns `path<TAB>bytes<TAB>crc32`, sorted by path, no timestamps, committed — it is what a re-extraction is diffed against. |
| T2.6 | Verify extraction completeness against the VPK inventory (counts, hashes, no truncation) | A dub is only as complete as its extraction | `thirdparty/venv/bin/python mapping/extract_audio.py --verify` → `verified: 12728/12728 byte-identical   missing: 0   mismatched: 0`. Shown to be a real check rather than a tautology: one byte of `input/sound/vo/heavy_yes01.mp3` was overwritten, the same command then reported `crc 7a45aaa8, expected a2864978` and exited 1, and restoring the file returned it to 12728/12728. |

## Tier 3 — Research and selection

| # | What | Why | Proof |
|---|---|---|---|

**Verified prerequisite checkpoint, 2026-10-25 (not completion of T3.8/T3.9):**
the selected `drama-3-backbone-8bit-F32-routers-BF16-embed-head-experts-Q4_K_S.gguf`
at revision `17a5b40c5dc2c2be986f5371a7e650108b828e29` completed downloading.
An independent `hashlib.file_digest` check reproduced 25,634,020,064 bytes and
SHA-256 `ea8b2e595026e6ec8570606d8633415ed3b016659f8415ba24de315e8ce60aeb`.
Runtime feasibility and Hungarian listening results remain outstanding.
`python -m mapping.spike_samples` (project venv, bytecode suppressed) produces
82 reference candidates over all 20 voice owners; two consecutive emissions were
byte-identical. Commit `7228da1` includes the gurgling-selection regression and
refreshed references. These are preparation, not completed blind-listening stimuli.

## Tier 4 — Pipeline components (game-agnostic)

| # | What | Why | Proof |
|---|---|---|---|
| T4.15 | Implement the game-agnostic synthesis request builder: `(text, tags, style prefix, language hint, reference set, output path) -> request`, deterministic and offline-testable, with chunking and reference count as inputs rather than constants, plus the Drama 3 binding that names the engine's own fields | T6.2 cannot start from nothing, and the part of it that does not depend on the feasibility spike has to be built and proven before the spike returns numbers, so that a measurement changes parameters and never the contract | `pipeline/synthesis_request.py` and `pipeline/drama3_binding.py`; `qa/test_synthesis_request.py` (33 tests) and `qa/test_drama3_binding.py` (30 tests) green, full suite **Ran 178 tests, OK**. Every option name the binding emits is checked against the engine's own `model_specs/fish_drama3.json` (`set(request_options(...)) - spec_names == set()`, same for session options), so an engine rename fails a test instead of silently dropping an option. `test_every_corpus_line_builds_without_a_problem` builds all **12,006** frozen lines and requires `problems() == []` for each. The builder's prompt is pinned to the accent layer by `qa.test_accent_directions.ComposeTests.test_the_request_builder_reproduces_this_composition_exactly`, which compares `Request.prompt` with `accent_directions.compose()` over the whole corpus (and with `compose_baseline()` on the two imitation exceptions), so the accent A/B cannot measure a different string than production speaks. Chunking is off by default (`chunk_chars=0`, one request per line, engine's documented long-form path); the opt-in splitter is deterministic, breaks at sentence boundaries, never cuts a scoped tag, and repeats style, tags and language hint on every part, which `to_sequence` numbers as `.partN.wav` |

## Tier 5 — TF2 mapping bridge

| # | What | Why | Proof |
|---|---|---|---|
| T5.1 | Voice↔speaker↔class database with confidence levels | Every line must be dubbed in the right voice | `PYTHONPATH=. thirdparty/venv/bin/python mapping/build_lines.py` → `rows: 12728`, `unknown speaker: 0`; `mapping/roster.py:classify()` attributes all 12,728 installed files from path and file name alone, so attribution is deterministic and needs no confidence score: scout 1768, heavy 1500, soldier 1452, sniper 1313, demoman 1064, engineer 961, spy 946, merasmus 860, administrator 803, medic 716, pauling 343, pyro 322, wheatley 231, blutarch 132, redmond 111, bombinomicon 62, sfx 44, hhh 43, mann_brothers 28, monoculus 20, bot_worker 9 (sum = 12,728). Two earlier classification rules left 2,200 unknowns; both were fixed and re-measured, not assumed. |
| T5.2 | Text↔voice association (captions, soundscripts, wiki cross-check) | Translation must attach to the correct audio | `mapping/text_sources.py` resolves 12,250/12,728 (96.2%) by exact file identity through three tiers — path-keyed community transcripts, the game's own `scripts/game_sounds_vo_phonemes.txt` PLAINTEXT blocks, and soundscript event identity for MvM robot variants (`mapping/text_sources.py:_base_event`, exact event-name collapse only; a stem test that stripped trailing digits produced 4,034 false matches and was discarded). The 478 unresolved lines are not guessed: 296 are recorded as `asr` and tracked in `WORK.md` T5.11. `thirdparty/venv/bin/python qa/verify_packages.py` → every packaged id resolves to a file that exists in `tf2_sound_vo_english_dir.vpk`. |
| T5.3 | Context/response metadata (when and why a line plays) | Delivery and humour depend on situational context | `mapping/build_lines.py` → `situation evidence: 11847/11889 (99.6%) described`, by evidence tier: lexicon 7753, taunt 1705, family 1655, owner 734, fallback 46. Situations come from the file's own response concept, its soundscript category, taunt family and phase, the cart/contract/spell/cosmetic families and, strongest of all, the transcript's own performance annotation. Nothing is guessed from audio; the residual 46 raw tokens are tracked in `WORK.md` T5.12. |
| T5.8 | Complete speaker roster over every voice owner, with disambiguated ownership and counts: the nine classes plus the Administrator, Miss Pauling, Merasmus, Redmond and Blutarch Mann, the Bombinomicon, the Wheatley sapper, the MONOCULUS eyeball, the HHH knight, tiny bots, and the Halloween event families | Full speaker coverage is an owner requirement; no voice may be skipped, and a leftover bucket would guarantee one | `mapping/roster.py` covers exactly the owners measured in the corpus, and `mapping/build_lines.py` reports `unknown speaker: 0` across all 12,728 installed lines; `mapping/make_packages.py` wrote 19 packages covering all 11,893 translatable lines, with the 44 wordless SFX files tracked as `sfx` rather than dropped. Directory scans that produced 2,200 `unknown` rows were caused by unprefixed directories (`toughbreak/`, root `*_quest_complete_*`); fixed by class-longest-first and owner-prefix rules and re-measured to zero. |
| T5.10 | Establish how Pyro is dubbed, since the corpus contains hundreds of non-word mumble lines rather than translatable text | Pyro cannot be translated as words; the decision changes both the translation schema and the performance direction | `mapping/build_lines.py` → pyro 322 lines: 252 `translate`, 65 `carry`, 5 `asr`. The mumbles and screams are carried unchanged (zero-word boundary), while the taunt lines that really contain words are translated; `mapping/roster.py:PROFILES["pyro"].non_verbal` marks the speaker and `mapping/make_packages.py` renders the note "Most of this character's audio cannot be translated" into the package. |
| T5.12 | Resolve the last 46 lines whose situation is still a raw concept token rather than an evidenced description | A line translated without its situation loses the joke; the residual must reach zero before it is called done | Start: `situation evidence: 11847/11889 (99.6%) described`, fallback 46. The 46 were identified against the shipped data by a separate agent, which wrote `bin/staging/residual_situations.tsv` (46 rows, 46 resolved, 0 unresolved) from `scripts/game_sounds_vo*.txt`, `scripts/game_sounds_taunt_workshop.txt` and `scripts/talker/*.txt`. Verified independently by the orchestrator: the tsv's id set equals the fallback id set exactly (46/46, no extras, no gaps), and two claimed evidence paths were re-read from the VPK — `scripts/game_sounds_vo.txt` contains `"Engineer.AutoDestroyedSentry01"` with `channel CHAN_VOICE volume 0.820`, and `scripts/talker/engineer.txt` contains `Rule MvMSniperCalloutEngineer { criteria ConceptMvMSniperCallout 50PercentChance IsMvMDefender IsEngineer`, exactly as the row claims. Rather than 46 path overrides the finding was folded into general rules — `_rps` (18 RPS states), `_class_callout`, `_tableflip`, `_guzzle`, `_dosido`, plus 5 lexicon entries — so the fix generalises. End state: `situation evidence: 11981/11981 (100.0%) described`, `remaining fallback rows: 0`. |
| T5.13 | Decide and record how the 22 lines that are not English in the original are dubbed: Heavy's 21 Russian word-bearing lines (`Да.`, `Хорошо!`, `Go, go, давай!`, `Да, this will work!`) and Merasmus's one Japanese joke (`...and こんにちは! Yes, Merasmus is learning Japanese`) | Translating them into Hungarian deletes the characterisation the original is making, while leaving them untranslated conflicts with "translate every line"; either way the package needs an explicit rule, because the shipped English column currently shows Cyrillic and would be translated as if it were English | Owner decision: keep the foreign word, transliterate to Latin. Implemented in `mapping/text_sources.py` (`_CYRILLIC`, `_kana`, `_latinize`, `TextRecord.foreign`) so no non-Latin script reaches the voice model, and `mapping/build_lines.py` prefixes every such row with "the original says part of this in Russian; keep that word in Russian, written in Latin letters, and the rest Hungarian". Proof: `text_sources.load()` reports 22 foreign rows and zero rows still containing Cyrillic or kana; the corpus now reads `Da.`, `Khorosho!`, `Net!`, `Go, go, davay!`, `Da, this will work!`, `...and konnichiwa!`; `bin/staging/packages/heavy/lines.md` carries the instruction on 21 rows and `merasmus/lines.md` on 1; `qa/verify_packages.py` → `packages: 19 lines: 11981 ids: 11981 / PASS`. |

| # | What | Why | Proof |
|---|---|---|---|
| T5.11 | Transcribe the 296 installed lines that no source resolves (engineer 28, heavy 27, scout 40, demoman 39, soldier 31, pyro 37, administrator 27, spy 25, medic 18, sniper 12, bot_worker 9, merasmus 2, pauling 1) with one ASR pass, then classify each as translate or carry | An untranscribed line cannot be translated and cannot honestly be carried: silence in the transcript is not evidence of silence in the audio | Final full-inventory census: 12,728 identities = 12,006 translate + 722 carry, zero check/asr. Commit `4390d67` adds 21 Administrator wording associations with archived caption/media URLs, target/reference hashes and lag-aligned waveform evidence; independently reproduced and separately reviewed, without claiming byte identity or renames. Commit `6f39104` records the owner's final 27 listening decisions (19 carry, 8 exact transcripts); independent comparison proved exactly those 27 records changed and all previous 70 owner reviews remained unchanged. ASR candidates alone were never approval. `mapping.build_lines.build()` and `mapping.text_sources.load()` reproduce the census; `python -m unittest discover -s qa -p 'test_*.py'` passes 72 tests. |

**Earlier T5.11 progress checkpoint, 2026-10-25 (before final closure):**
commit `3f49e26` resolves exactly 15 installed paths through archived public
captions, with per-row source/media URLs in `mapping/public_transcripts.tsv`.
Independent before/after comparison found only those 15 transcript records
changed; the resulting verdict census is 11,977 translate / 34 check / 14 asr /
703 carry. Public captions are not owner-listening approvals. The 48 residual
clips remained unresolved at that checkpoint; neither Whisper agreement nor
approximate filename similarity cleared them. Independent `small.en` calibration matched five spoken
owner transcripts but hallucinated text on both owner-confirmed wordless clips.

## Tier 6 — Dubbing production

| # | What | Why | Proof |
|---|---|---|---|
| T6.11 | Iterate every translation in all eighteen corpora against both QA feedback documents — `qa/translation_review.tsv` (wording, register, meaning, humour, syllable budget; 9,529 ok / 2,477 flag: 282 blocker, 840 major, 1,355 minor) and `qa/translation_drama3_review.tsv` (Drama 3 tag utilization; 11,789 ok / 217 flagged: 66 blocker, 117 major, 34 minor) — speaker by speaker, one speaker per iteration, applying every verdict and suggestion those documents raise for that speaker (blockers first, then majors, then minors), while respecting the original per-line time limit and syllable budget from `bin/staging/packages/<speaker>/lines.md`, keeping every tag inside the documented `pipeline/drama3_tags.py` vocabulary, and keeping the Hungarian natural when spoken by Drama 3. Each iteration is proven by `qa/verify_translation.py <speaker>` (0 errors: header, id order, paths, tags, brackets, ellipsis, balanced scoped tags) plus a syllable-warning count that does not grow, and the corpus is frozen only when every speaker has been iterated and both documents are exhausted | Two independent verdict sets only become a better corpus when they are applied deliberately and re-verified line by line, never merged blindly; the frozen corpus is the input every later synthesis and QA step depends on | All 18 corpora iterated, one commit per speaker: medic `6ab80d7`, sniper `072171d`, scout `68f7a6a`, demoman `4323523`, heavy `a74347d`, administrator `38fd90d`, merasmus `e9194af`, engineer `9a57981`, pauling `d35f8bb`, soldier `ef88366`, spy `81ae4da`, wheatley `7291f81`, pyro `2c8397c`, bombinomicon `2ef7235`, redmond `ef53d3e`, blutarch `35d9835`, bot_worker `1032554`, mann_brothers `30f28bf`. Frozen corpus identity: `sha256sum translation/*.tsv \| sort -k2 \| sha256sum` = `e9fd63f6343ea335448facb95aa99d20310c825bb4cc102e90ee139438a1d125`. Freeze check `PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=. python3 qa/verify_translation.py` reports **18 corpora, 12,006 rows, 0 errors, 14 syllable warnings**. Warnings did not grow, proven against the pre-iteration tree (`git archive b3e8e06 translation`, the parent of the first iteration, verified with the same `verify_corpus` + `budget_table`): errors **56 → 0** and warnings **856 → 14**, with no speaker's count higher than its baseline (sniper 432→0, scout 177→0, engineer 101→0, merasmus 68→0, heavy 36→10, demoman 26→0, medic 9→3, blutarch 3→0, bot_worker 2→0, pauling 1→1, redmond 1→0, others 0→0). The 14 remaining are all measured, named classes: 9 Heavy pain screams (`Aaaaaaagh!` `Raaaaaaaaagh!` `Yaaaaaaaaaaaagh!`), `HEAVY-1275`/`MEDIC-0605` `Három` in a one-syllable slot where Hungarian has no monosyllable for *three*, `MEDIC-0146`/`0438` `Csapaaaat`, and `PAULI-0197`. Coverage: the two documents flag **2,610 distinct rows** (2,477 text + 217 tag, 84 flagged by both); **2,593** of them were edited, and **2,611** rows were edited in total, the 18 beyond the verdicts being consistency and grammar repairs found while editing (e.g. `redmond` `0047`/`0053` `fizetem magukat` → `fizetek maguknak`, the same dative defect verdict `0052` names). **17 flagged rows were deliberately not edited**, each with a reason: the 2 countdown lines above, and 15 "trim to the syllable budget" verdicts (`ENGIN-0527` 1.20x, `ENGIN-0569` 1.11x, and 13 Pauling roll-calls) where the text is already the minimum for the joke and the excess is a measurement artifact — 11 of the 15 sit exactly at budget once *Pauling* is counted as spoken (`Pó-ling`, 2 syllables), because `syllables()` counts the `au` as two vowels. Every tag is documented, proven by 0 errors against the closed `DOCUMENTED` set: the 56 bare `[panicked]` rows are now `[panicked, speaking fast]`, the only documented comma token. Per-speaker `[T6.11] [PASS]` lines are in `log.txt`; the two remaining measurement defects (`syllables()` counting vowels inside scoped tags, and counting `au` as two syllables in foreign names) are recorded as separate work, not silently absorbed. |
| T6.12 | Review every line of all eighteen corpora for translation quality — meaning, register, character voice, humour, syllable budget against the `sec` slot, invalid tags, spoken stage directions, loanword inversion and stock-line variety — and record the verdicts as `qa/translation_review.tsv` beside the Drama 3 tag review | A translation that reads plausibly can still invert a joke, break the address register or overrun its slot, and only a line-by-line verdict makes that work visible and applicable | `qa/translation_review.tsv` (12,006 data rows, SHA-256 `63fdc87e8e7914792cf717fb8bb25dcedc80d5d22691751b9154c3760c358ff9`), authored by `[reviewing][opencode/deepseek-v4.1-flash-free#high]` across three dispatches and verified by the orchestrator independently of its author. Append-only proven against checkpoint `44c6c73`: `git diff --numstat 44c6c73 -- qa/translation_review.tsv` reports 5,313 additions and exactly 2 deletions, the deletions being the two owner-requested `Prego.` corrections (`SPY-0296`, `SPY-0698` to `flag`/`major`, `Tessék, parancsoljon.`); no earlier verdict was rewritten, reordered or dropped. Coverage and structure: 12,006 unique `(speaker, id)` rows, every row of all 18 `translation/*.tsv` covered with zero missing, duplicate or extra ids; ids sorted within each speaker; eight columns; every `corpus_sha256` matches the corpus it names; `ok` iff `severity=none`; every non-ok row carries both an issue and a suggestion. Verdicts: ok 9,529, flag 2,477 (blocker 282, major 840, minor 1,355). Review only: no `translation/` file was edited; applying the verdicts is T6.11. |
| T6.13 | Implement the researched accent layer as a QA-side artifact only: a per-speaker accent decision table carrying the style prefix, the confidence and the reason; a composer that emits the exact Drama 3 synthesis string (`[accent] [tags] <hungarian> [language: hu]`); an audit that proves the table is complete, legal and absent from the corpus; and a paired A/B experiment manifest — without integrating any of it into the production translations | The cast is a set of national types, so a Hungarian dub must decide where that colour goes; putting it in the orthography would corrupt the only reviewable artifact and could shift the syllable budgets, and RVC v2 replaces timbre while preserving source phonemes and prosody, so an accent cannot be added after conversion — the direction channel is the only correct place, but an accent prefix is legal by construction and unmeasured, so it ships as a measured QA layer rather than as an assumption | `qa/accent_directions.py` (table, composer, audit, manifest) and `qa/test_accent_directions.py` (34 tests); the QA suite `thirdparty/venv/bin/python -m unittest qa.test_accent_directions qa.test_verify_translation qa.test_timing_budget qa.test_verify_packages qa.test_ingest_translation qa.test_context qa.test_carry_audio qa.test_train_manifest qa.test_text_sources` reports **Ran 114 tests, OK**. `python3 qa/accent_directions.py` reports `speakers: 18 decided, 4 accented (demoman, heavy, medic, spy), 14 register-only` and `audit: PASS (0 problems)`. Taxonomy: medic German, heavy Russian, spy French at confidence `high`; demoman Scottish at `provisional`, switchable by flipping one entry to `REGIONAL`; sniper (Australian), engineer (Texan), scout (Boston), soldier, administrator (RP) and wheatley (British) are `REGIONAL` with no prefix because an accent would make a native a foreigner instead of a regional speaker — their colour is Hungarian register, which the frozen corpus carries; pyro, merasmus, bombinomicon, blutarch, redmond, mann_brothers, pauling and bot_worker get none; `hhh` and `monoculus` are absent because every line they own is wordless and carried. Composition order is fixed: `compose("heavy", "Tűz van!", "[angry]")` → `[Hungarian with a subtle Russian accent] [angry] Tűz van! [language: hu]` — prefix first because a style prefix scopes the whole line, hint last because that is the documented form. Two per-line exceptions are encoded, found by scanning every delivery field of all 18 packages for a voice change: `SPY-0180` and `SPY-0448` are the Spy imitating the Scout over an earpiece, so they drop the prefix rather than borrow the Scout's (which is none), while `singsong` and `singing` taunts are deliberately not exceptions because those are still the character's own voice. Read-only proven, not asserted: composing all 12,006 corpus lines leaves the frozen digest `e9fd63f6343ea335448facb95aa99d20310c825bb4cc102e90ee139438a1d125` unchanged (the test compares digests before and after), and `corpus_leaks()` finds no prefix, no accent wording and no `[language: hu]` anywhere in `translation/`; `qa/verify_translation.py` and `pipeline/drama3_tags.py` are untouched, so the closed `DOCUMENTED` vocabulary still rejects anything undocumented. `--manifest` emits 40 paired trials, 10 per accented speaker, 5 tagged and 5 untagged and spread across the syllable budget, the arms differing only by the prefix, deterministically (no clock, no randomness). The honesty constraint is recorded in the module itself: the report's examples are emotion and pacing directions and the word "accent" appears nowhere in its evaluation, so a prefix is legal by construction but unmeasured, and judgement must be blind and by ear **after** RVC conversion; strength is the single tunable (`STRENGTH = "subtle"`) that the experiment settles. |
| T6.10 | Review every line of all eighteen corpora for Drama 3 tag utilization and record it as `qa/translation_drama3_review.tsv` beside `qa/translation_review.tsv`: whether a documented tag is missing, wrongly present, the wrong direction, malformed, or a bad combination, judged against the line's English delivery, situation and the Drama 3 vocabulary and rules | Drama 3 performance is carried by its tags; an untagged laugh or a stray `[angry]` on a joke is a defect no text-only review can see, and the tag vocabulary is too easy to get subtly wrong | `qa/translation_drama3_review.tsv` (12,006 data rows, SHA-256 `d8c011007e9e95117025deb67b1ffaab15f8678ed3b9aba93b99052ae71e04f2`), authored by `[reviewing][opencode/deepseek-v4.1-flash-free#high]` and verified by the orchestrator independently of its author. Structure: header exact; 12,006 unique `(speaker, id)` rows in the required speaker order, covering every row of all 18 `translation/*.tsv` with zero missing, duplicate or extra ids; `path`, `current_tags` and `corpus_sha256` match the corpora byte-for-byte; `ok` iff `severity=none` on every row; every non-ok row carries a suggestion and an issue. Vocabulary: every `suggested_tags` value is a documented token from `pipeline/drama3_tags.py` (`VOCABULARY` + `EVENTS`), and the only undocumented tag anywhere in the corpus is `[panicked]` on 56 rows, each classified `invalid` with `[panicked, speaking fast]` (36), `-` (18) or `[excited]` (2). Verdicts: ok 11,789, missing 141, invalid 56, malformed 10, wrong 6, extra 4; severity none 11,789, minor 34, major 117, blocker 66. Judgement spot-checked against `bin/staging/packages/<speaker>/lines.md` (HEAVY-0095 `panicked` fire line, SNIPE-0389 evil laugh, SPY-0709 inline laugh, SCOUT-0450 pain grunt, SPY-0296 `Prego.` left untagged) and reproduced. Review only: the verdicts are not applied to `translation/`; that is T6.11. |
| T6.8 | Apply the carry-over rule: a line with zero words is copied from the game into `output/` unchanged and counted as the Hungarian rendition, never synthesized; any line containing even one word is translated | Synthesizing a scream or a laugh destroys it, while carrying a line that contains a word would ship undetected English | `mapping/carry_audio.py` (commit `3333f6e`) selects only canonical `carry` verdicts, checks input size/CRC against the extraction manifest, and emits original bytes through staging and atomic replacement. Independent verifier `ses_e90b21592ffeJDS8vU8h1v4FyV` approved the code and reproduced six focused tests, first emit `664 copied`, second emit `0 copied / 664 kept`, and independent input/output byte equality for all 664 clips, including 46 Scout carries and both newly owner-confirmed wordless clips. No unselected outputs changed. Fresh orchestrator `PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=. thirdparty/venv/bin/python -m mapping.carry_audio --verify` exits 0: `carry_clips=664 copied=0 kept=664 verify_only=True`. Word-bearing and unresolved lines are excluded; their translation/synthesis remains separate outstanding work. |

| # | What | Why | Proof |
|---|---|---|---|
| T6.7 | Emit one translation package per voice owner: a pasted prompt plus an uploadable Markdown file carrying the character brief, Hungarian register, shared glossary, Drama 3 tag vocabulary, and one row per line with `sec`, `syll`, `english`, `delivery`, `situation`; every Hungarian line is authored with its performance tags from the start | The owner translates in web ChatGPT to save tokens, so the package must be self-sufficient, single-file per speaker, and must never need a post-hoc tagging pass | After T5.11 reached zero flags, `mapping.make_packages.main()` emitted only the nine newly cleared speakers, with a write guard proving exactly 27 writes to their prompt/data/index files; previously handed-over packages were untouched. `qa.verify_packages.main()` checked the active 18-owner package view against fresh `mapping.build_lines.build()` rows and the installed VPK: 12,006 unique IDs, exact ID order and per-speaker path multisets, PASS. New packages: Administrator 802, Demoman 950, Engineer 886, Medic 654, Merasmus 852, Pauling 343, Pyro 252, Soldier 1,384, Spy 899 (7,022 lines). All 20 voice owners are accounted for: the other two, HHH and MONOCULUS, are entirely wordless by owner decision and need no translation. This proves package integrity, not finished Hungarian translation or synthesis. |

**T6.8 carry-proof supplement, 2026-10-25:** after the owner-confirmed
HHH/MONOCULUS decisions and exact public nonverbal annotations, the canonical
selection is 703 clips. Fresh `python -m mapping.carry_audio` emitted the two
newly selected clips (`2 copied / 701 kept`); a second run reported
`0 copied / 703 kept`, and `python -m mapping.carry_audio --verify` passed.
Independent comparison checked original/output bytes, manifest sizes and CRC32
for all 703, and verified that unselected pre-existing outputs were unchanged.
The earlier 664-clip proof above is retained as historical evidence.

**Final T6.8 carry checkpoint, 2026-10-25:** the last 19 owner-confirmed
wordless clips brought the selection to 722. A fresh emission reported
`19 copied / 703 kept`, the second `0 copied / 722 kept`, and `--verify` passed
all 722. Independent original/output byte equality, manifest size/CRC32 checks,
and preservation of unselected pre-existing outputs also passed. There are no
unresolved clips being carried by default.

**Verified T6.1 import subtotal, 2026-10-25 (full task remains open):** nine
authoritative TSV corpora contain 4,984 rows: Scout 1,722, Sniper 1,279,
Heavy 1,411, Wheatley 231, Blutarch 132, Redmond 111, Bombinomicon 62,
Mann Brothers 28, and Bot Worker 8. Heavy was imported in `df16a48`, Mann Brothers
in `ba90402`, and Bot Worker in `084ee09`; Bot Worker's fresh import and repeated
import independently reproduced its TSV bytes. Owner-directed commit `7cd1af3`
removed the nine raw TXT archives while leaving every TSV byte unchanged;
future imports retain TSV only. Import integrity is not a subjective quality
sign-off. Fresh QA discovery passes 70 tests; repository preflight passes 32 checks.

**Demoman T6.1 import supplement, 2026-10-25:** `translation/demoman.tsv`
adds 950 verified rows, bringing the verified subtotal to ten corpora / 5,934
rows. The returned file contained the earlier 953-ID package; reconstructing
that index from the pre-review records at `4390d67` and joining by exact game
path excluded only owner-confirmed wordless old IDs 0886, 0924, and 0925.
All 950 Hungarian texts were preserved, including the valid last three returned
translations; 65 retained IDs were rebound and 15 unlisted
`[whispering, mocking]` tags were split into `[whispering] [mocking]`.
Independent fresh/repeated isolated ingestion reproduced TSV SHA-256
`8d7e83009ff82fd5638fbabd39491fba4ed8bfe7b8a7aac8f09a47235f2226fd`.
The returned source was unchanged, prior corpora were unchanged, and no TXT
archive was created. The 26 correctly aligned syllable-budget warnings remain
for timing/listening QA; this is not a subjective sign-off or full T6.1 completion.

**Administrator T6.1 import supplement, 2026-10-25:**
`translation/administrator.tsv` adds all 802 frozen package IDs with exact game
paths, bringing the verified subtotal to eleven corpora / 6,736 rows. All returned
Hungarian text was preserved. The only tag repair was `ADMIN-0419`:
`[mocking, laughs]` became `[mocking] [laughs]`. Independent fresh and repeated
isolated imports reproduced TSV SHA-256
`8b2ac5a5ef1c14a2f79658f5c8945522ff2251c624493e8afb487e361cfb4015`.
There were zero syllable-budget warnings; the returned source and all ten prior
corpora were unchanged, and no TXT archive was created. This is import-integrity
proof, not a listening sign-off or full T6.1 completion.

**Engineer T6.1 import supplement, 2026-10-25:** `translation/engineer.tsv`
adds all 886 frozen package IDs and exact game paths, bringing the verified
subtotal to twelve corpora / 7,622 rows. All returned Hungarian text and tags
were preserved without repairs. Independent fresh and repeated isolated imports
reproduced TSV SHA-256
`8585a53eba815b5040149e986c6f637bc8fe2bd496736dffdf5605776aa44ce5`.
All eleven prior corpora and the returned source were unchanged; no TXT archive
was created. The 101 syllable-budget warnings are recorded for timing/listening
QA, not silently treated as a quality sign-off. Fresh QA passed 72 tests and
preflight passed 32 checks; full T6.1 remains open.

**Medic T6.1 import supplement, 2026-10-25:** `translation/medic.tsv` adds
all 654 frozen package IDs and exact game paths, bringing the verified subtotal
to thirteen corpora / 8,276 rows. All returned Hungarian text and tags were
preserved without repairs or ID rebinding, including the valid
`[panicked, speaking fast]` tag. Independent fresh and repeated isolated imports
reproduced TSV SHA-256
`8bab42f1a149d34339341bf194d9924777cdb8a720d8f9666a755917e8825912`.
The returned source and all twelve prior corpora were unchanged; no TXT archive
was created. Nine syllable-budget warnings remain for timing/listening QA.
Fresh QA passed 72 tests and preflight passed 32 checks; this is import integrity,
not a listening sign-off or full T6.1 completion.

**Merasmus T6.1 import supplement, 2026-10-25:** `translation/merasmus.tsv`
adds all 852 frozen package IDs and paths, bringing the verified subtotal to
fourteen corpora / 9,128 rows. A corrupted return joined IDs 0068/0069; the owner
approved 0068 as `Lekésted a Gargoyle-t!` and lossless recovery of 0069 as
`Túl lassú, halandó! A Gargoyle elment!`, both with empty tags. The other 850
text/tag pairs are unchanged. Independent fresh/repeated isolated imports
reproduced TSV SHA-256
`555f415411eb3288d43b3e3b71a24be6f37ddeb897c0366fcacbda1b99cd20f4`.
ID 0779 preserves Japanese `konnichiwa` in Latin script. The returned source and
all thirteen prior corpora were unchanged; no TXT archive was created. The 68
syllable-budget warnings remain for timing/listening QA. Fresh QA passed 72 tests
and preflight passed 32 checks; full T6.1 remains open.

**Pauling T6.1 import supplement, 2026-10-25:** `translation/pauling.tsv`
adds all 343 frozen package IDs and exact game paths, bringing the verified
subtotal to fifteen corpora / 9,471 rows. All returned Hungarian text and tags
were preserved without repairs. Independent fresh and repeated isolated imports
reproduced TSV SHA-256
`58aa30dd633d87d950b73f55ec0999699d0f3ac6ed712c153a4ddc59c9028631`.
The returned source and all fourteen prior corpora were unchanged; no TXT archive
was created. The one syllable-budget warning, `PAULI-0197`, remains for later QA.
Fresh QA passed 72 tests and preflight passed 32 checks; this is import integrity,
not a listening sign-off or full T6.1 completion.

**Pyro T6.1 import supplement, 2026-10-25:** `translation/pyro.tsv` adds
all 252 canonical package IDs and exact game paths, bringing the verified subtotal
to sixteen corpora / 9,723 rows. All returned Hungarian text and tags are unchanged,
with no repairs or syllable-budget warnings. A separate GPT verifier reproduced
fresh and repeated isolated ingestion, exact frozen/current path coverage, and
TSV SHA-256 `9c9a7b5c2320267a0cb0289c98bd998e61b3c918e96e03a13229a8a774f9ff9b`.
The orchestrator separately checked all 252 raw text/tag pairs, paths and prior
corpus preservation. All fifteen prior corpora remain unchanged; no TXT archive
was created. Independent QA passed 72 tests and preflight passed 32 checks;
this is import integrity, not an audio/listening sign-off or full T6.1 completion.

**Soldier T6.1 import supplement, 2026-10-25:** `translation/soldier.tsv`
adds all 1,384 canonical package IDs and exact game paths, bringing the verified
subtotal to seventeen corpora / 11,107 rows. All returned Hungarian text and tags
are unchanged, with no repairs or syllable-budget warnings. A separate GPT verifier
reproduced complete frozen/current path coverage and isolated fresh/repeat imports
with TSV SHA-256 `fa114b0dfc7ceba1978966c986b581a136d0bff1ea6578f2fc1b60ea492c3c66`.
The orchestrator separately checked all 1,384 raw text/tag pairs, paths and prior
corpus preservation. All sixteen prior corpora remain unchanged; no TXT archive
was created. Independent QA passed 72 tests and preflight passed 32 checks;
this is import integrity, not an audio/listening sign-off or full T6.1 completion.

**Spy T6.1 import supplement, 2026-10-25:** `translation/spy.tsv` adds all 899
canonical package IDs and exact game paths, bringing the corpus to eighteen
corpora / 12,006 rows, which is every translatable line in the catalogue. The
returned block (`bin/staging/packages/spy/spy_translated.md`, 33,054 B, SHA-256
`aa95d8bdbd4ff8367d82824e252c03775762cc8091f48856ed444ff71b9911d5`) yields 899
unique rows with zero extra, missing or duplicate IDs, and the stored TSV
(61,282 B, SHA-256
`0ee473a53a90ae520883edb03bd6b9389976edcb24cca6a292e76b7949ac9b25`) reproduces
byte-identically under fresh and repeated isolated ingestion. All 899 raw
text/tag pairs survive unchanged, with zero tag-vocabulary, scoped-tag, bracket,
ellipsis, empty-text or syllable-budget problems. The frozen `ids.tsv` and a
fresh `make_packages.build_package("spy", build_lines.build())` agree on all 899
IDs, their order and their paths. All seventeen prior corpora were unchanged,
no TXT archive was created, and independent QA passed 72 tests. This is import
integrity, not a listening sign-off or full T6.1 completion.

## Tier 7 — Installment and round-trip

| # | What | Why | Proof |
|---|---|---|---|

## Tier 8 — QA and feedback loop

| # | What | Why | Proof |
|---|---|---|---|
| T8.6 | Verify translation-package integrity: one unique id per line, `lines.md` ids identical and in the same order as `ids.tsv`, every id resolving to an installed voice file, and one package row per translatable line | A package that silently drops, duplicates or mis-orders an id produces a dub that looks complete and is not | `PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=. thirdparty/venv/bin/python qa/verify_packages.py` exits 0: 19 packages, 12,038 lines and unique IDs, `PASS`. Commit `b27e163` adds required-speaker completeness and per-speaker canonical path-multiset checks. Four synthetic corruptions falsely passed the old verifier and fail with the fix: missing speaker, carry-path replacement, wrong-speaker path, duplicate-path replacement. `thirdparty/venv/bin/python -m unittest discover -s qa -p 'test_*.py' -v` passes 25 tests; preflight passes 32 checks. Orchestrator independently reproduced RED/GREEN and production checks; read-only reviewer `ses_e90d38a1affeSxk8wxRpHYyDQf` approved. Integrity proof only: outstanding transcript reviews are not cleared. |
