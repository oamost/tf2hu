# HANDOFF (2026-12-02 ~15:30 CET) - read AGENTS.md, README.md, agent/STATE.md first

Work normally under the global harness rules (workers, skills, MCP); nothing in this repo overrides them.

## Context
The owner asked: what can be done without the GPU, is anything missing, how many Earth technologies did we use. Answer given
(Hungarian summary): the GPU queue is paused because the local Qwen llama-server holds 23.7 GB; docs are stale (README says
2026-11-27, 296 tests; now 388); untested modules: preview_master, gpu_queue, pitch_plan, pitch_tune; no backup of RVC models /
review.db; biggest unused lever = length-fitted translation (2807 clips > 1.2x the English length, 2116 pinned at the 1.35x tempo cap,
worst: mann_brothers, wheatley, pauling, scout) and the original's performance (prosody) is barely transferred; no learned
emotion/MOS meters; lip-sync of the in-game mouth movement vs the Hungarian audio was never checked (ask the owner).
The owner approved points 1-3 (CPU work); point 4 (stop Qwen so `./gpu.sh resume` can start the queue) only when the owner says so.

## Done this session (committed)
- `run/tf2_glossary.py` + `mapping/tf2_glossary_hu.tsv` (438 official terms from the game's tf_hungarian.txt, d3_safe flag) + tests.
- `run.emotion_tags prep` adds a `tempo` column (HU take / EN length) to the chunks; `tempo_text`, `load_tempo` + tests (388 tests green).
- `agent/tasks/emotion-tags-02.md`: spec for the full line review (tags + D3-safe wording + length-fit shortening).
- Downloaded (not yet declared in bootstrap): `thirdparty/audeering-emotion/` (wav2vec2 arousal/valence/dominance, rev 6eba34a, CC-BY-NC-SA).

## In flight when this handoff was written (background `general` subagents, results arrive as messages)
12 subagents, output `state/review/emotion/proposals/manual_full_<chunk>.tsv` (header-only file = no change). Chunks: administrator 01-04,
blutarch_01, bombinomicon_01, redmond_01, mann_brothers_01, pyro_01, demoman 01-04, wheatley_01, engineer 01-04, pauling 01-02, heavy_06,
merasmus_04, spy_01, scout 01-07, sniper_01. When reopened: check which files exist (`ls proposals/manual_full_*`), re-run
`python -m run.emotion_tags apply --dry-run` (no SKIP lines allowed), spot-check ~20 proposals per speaker yourself.

## Next steps (in order)
1. 3rd wave of the same review: sniper_02-05, soldier_01-06, spy_02-04 (batches of ~2 chunks per subagent, same prompt shape as wave 1).
2. Shortening-only pass for the already reviewed heavy_01-05, medic_01-03, merasmus_01-03: lines with a `tempo` value (heavy 301, medic 145,
   merasmus 132); build `short_*` chunk files from the chunks + rule 3 of the spec.
3. `apply` (not dry-run) -> `changed_ids.txt` grows -> `touch state/review/emotion/FULL_REVIEW_DONE` (the GPU queue's round2 waits for it);
   commit translation/ + state changes; `python -m run.tts_inputs` is run by apply.
4. CPU meters: `run/emotion_meter.py` in rvc_env (CPU): audeering arousal/dominance/valence for EN vs HU clip -> `state/review/emotion_meter.tsv`;
   compare as a DELTA (a Reddit thread warned that emotion rewards drift to "louder = better"); declare the model in `run/bootstrap.py`
   (3 files, sha256 of model.safetensors efa5ac1a13b2d2f42182738e44794b1eb4c0cdd221a8b4ae11304c3a5f5fae95); then use it to rank the 3 D3 candidates.
   Optional: MOS estimator; Rubber Band `--timemap` phrase-wise tempo prototype (needs word alignment, CPU).
5. Docs: README (state, 388 tests, status table), docs/DECISIONS.md (line 24 says the Qwen stays stopped; AGENTS.md line 21 too: reconcile with the owner),
   tests for preview_master / gpu_queue / pitch_plan / pitch_tune, backup copy of `rvc/models` + `state/review/review.db`.
6. Owner decision pending: stop the local Qwen (`llm-control stop`, lease holder only) so `./gpu.sh resume` can run; ask the owner when the CPU work is done.

## Notes
- Serena memory: none written yet this session; write ONE after step 3 (gotcha: chunks need the tempo column, glossary from tf_hungarian.txt).
- Reddit (anecdotal, 2026-12-02): r/LocalLLaMA dub-anything uses zero-shot cloning of the original actor's voice; r/speechtech: emotion-DPO drifts to "louder = better".
- Spot-check flags from finished subagents: BLUTA-0081 "harminc méterrel" became "néhány méterrel" (distance lost: maybe "fél száz méterrel"/keep and respell), BLUTA-0102 fixed a typo; subagents wrote their proposals with generator scripts (scratchpad), so review the wording of shortened lines (reason "shortened") before `apply`.
- engineer_01/02 done (dry-run 0 invalid). Spec fix: `panicked, speaking fast` is ONE tag (`[panicked, speaking fast]`), not two (corrected in emotion-tags-02.md; engineer used `scared` instead).
  Lexicon follow-up from the engineer review: no safe synonym for balra, jobbra, segíts, segítség, jippí-kajé, francba -> candidates for `mapping/tts_lexicon.tsv` respells (A/B on GPU).
- small-speakers done (bombinomicon 47, redmond 41, mann_brothers 14, pyro 3). Code gap: two-voice lines (mann_brothers MB-0003/0007/0017/0018/0021, tempo >= 1.5x) cannot be shortened because `emotion_tags.apply` writes `plain(new_hungarian)` into the translation row and drops the `<redmond>` markers: fix apply to keep markers (test first), then shorten.
  Names/terms with low P(right) (Blutarch 29 %, boszorkányóra 41 %, Mesterlövész 39 %, Csontvázkirály 10 %) need respells in `mapping/tts_lexicon.tsv`.
  Before `apply`: re-run the dry-run, merasmus_04 showed 8 SKIPs for the old `panicked` tag in the spec (the spec is fixed now).
- demoman_01/02 done (155 / 117 changed; reworded 77 / 62, far above the expected few: spot-check meaning and the Scottish voice). Unchecked replacement words (not in d3_pronunciation): italomat, egyszarvú, vacak, erőtlen, lefeküdtem, gyáva, nagydarab, lövész, gyújtogató. scout_04 had 22 invalid rows (old `panicked` tag): the dry-run must be clean before `apply`.
- scout_03/04/07, sniper_01 done. Quality flags: number jokes lost (SCOUT-0718/0719: "négyszázezer"/"kétszáz" dropped instead of respelling: consider restoring + lexicon respell); "Mesterlövész" -> "lövész" in Scout lines (official term replaced: check); scout_07 changed 108 of 111 lines (>> 1/3: spot-check tags).
  Remaining invalid rows (old `[panicked]` tag) were reported in scout_01 (10), scout_02 (2) and possibly demoman files: when all subagents are done run the dry-run, list every SKIP and fix (sed `[panicked]` -> `[panicked, speaking fast]` or `[scared]`).
- scout_01/02 done (118 / 105 changed; their dry-run clean now, the earlier `[panicked]` SKIPs there are fixed). Translation mismatch found: SCOUT-0445 HU "Szép lövés!" vs EN "they're shooting at him" (only the tag was fixed; fix the line in the translation round).
- demoman_03/04 + wheatley_01 done (203 / 111 / 108 changed). FLAG: that subagent could not read `mapping/tf2_glossary_hu.tsv`, so it chose its own class-name substitutes ("kövér" for Heavy, "puskás" for Sniper, "lángszórós" for Pyro) instead of the official Gépágyús / Mesterlövész / Piró (or safe nicknames): grep the demoman/wheatley proposals for these and review. scout_05 still had 14 `[panicked]` SKIPs at that time (its subagent is still running).
- scout_05/06 done (99 / 107 changed, dry-run clean for them; the `[panicked]` SKIPs in scout_05 are gone). They kept the number jokes SCOUT-1123/1124 ("négyszázezer", "kétszáz"); scout_03/04 dropped the equivalent ones (SCOUT-0718/0719): make the two chunks consistent (lexicon respell + restore). "balra/jobbra", "segíts/segítség" untouched everywhere: lexicon respell candidates.
- heavy_06 (35), merasmus_04 (81), spy_01 (77) done, dry-run clean for them. Review flags: spy class-name substitutes (Gépágyús -> "az óriás", Piró -> "Gyújtogató", Mesterlövész -> "Lövész": ambiguous, check Spy lines about team members); "kilenc ezer dolláros" is deliberately misspelled in the line text so the TTS splits it (should be a lexicon respell instead, keep the plain spelling in `hungarian`); "Adagolót ide!" unchanged (adagoló 24 %, no safe word).
- engineer_03/04 (146 / 12) + pauling_01/02 (101 / 48) done, dry-run clean. Pauling kept the glossary-unsafe class names (Gépágyús etc.) for consistency; fixed mistranslations PAULI-0113/0323/0332. Unscored new words: mamut, takarítok, piszkos, titoktartás, szobrot, kínáld. Risky left: "asszisztenskonferencián" (PAULI-0320), "köhögj" (PAULI-0219).
- Harness rule changed: max ONE running subagent per class (Claude = general/explore/reviewer/advisor) -> the next review waves must be ONE subagent with a bigger chunk batch at a time (or Qwen/DeepSeek workers in parallel, class-wise), not many `general` spawns.
- 2026-12-02 (after reopening): fixed in the proposals: Spy-callout lines ("A Gépágyús egy Kém!" etc.: 9 ids, class names restored), SCOUT-0718/0719 number jokes restored. `emotion_tags apply` now keeps `<speaker>` markers (clean_hungarian). Built `run/emotion_meter.py` (+ model pinned in bootstrap) and started the full CPU run (`/tmp/emotion_meter.log`, resumable, ~1.1 s/clip pair at nice 15, output `state/review/emotion_meter.tsv`). Running: soldier_01-03 (general), sniper_02-04 (impl-free), tests-cpu-01 (impl-local). The owner started the local Qwen, so GPU work stays LAST: tell the owner to stop it (`llm-control stop`) when the CPU work is done, then `./gpu.sh resume`.
- soldier_01-03 done (188/170/162); 6 Soldier Spy-callouts restored to official class names (SOLDI-0133/0138/0418/0423/0737/0742). Sniper_02-04 respawned (DeepSeek first attempt cancelled, no output). Running now: general soldier_04-06 + spy_02; remaining after that: sniper_05, spy_03-04, shortening round (heavy 01-05, medic 01-03, merasmus 01-03).
- sniper_02-05 done (72/39/51/45; the `HANDOFF` replies of the DeepSeek workers were context limits, the files are complete; dry-run 5039 invalid 0). Remaining: soldier_04-06 + spy_02 (general, running), spy_03-04, shortening round (heavy 01-05, medic 01-03, merasmus 01-03), apply, FULL_REVIEW_DONE. The cap is now machine-wide: one subagent per class across all sessions.
- soldier_04-06 (130/169/6) + spy_02 (126) done; dry-run 5455 invalid 0. Suspect EN/HU pairs left for the translation round: SOLDI-0873, SOLDI-0994, SOLDI-1349 ("Oh, man!" -> "Csak az enyém!"), SPY-0261. Remaining: spy_03-04, shortening round (heavy 01-05, medic 01-03, merasmus 01-03), spot-checks, apply, FULL_REVIEW_DONE.
- spy_03/04 done (118/59); ALL full-review chunks now have proposals. Length-fit pass spawned (`agent/tasks/emotion-tags-03-short.md`, chunks `short_heavy|medic|merasmus.tsv`, output `manual_short_<speaker>.tsv`, 301/145/132 rows). Next: spot-check ~20 shortened lines per speaker, `apply`, `touch FULL_REVIEW_DONE`, commit translation/. Pending re-listen after synthesis: "Ide a kezet!"/"Fel a kezet!" (spy_04), unmeasured replacement words.
- 2026-12-02 late: REVIEW PASS 2 APPLIED (`apply` rc=0, 4109 translation rows, commit 1a0be71; backup `state/backup_translation_20261202`, proposals archived `state/review/emotion/applied_20261202`). `FULL_REVIEW_DONE` touched. `changed_ids_full.txt` = union of this apply (4109) + the older changed ids (5497 total): the GPU queue's round2 reads it. Do NOT rerun `apply` (not idempotent: older proposals no longer match the shortened lines, dry-run shows 86 invalid). 446 tests green. Emotion meter run still going (`/tmp/emotion_meter.log`).
- REMAINING: (1) wait for the emotion meter, check `state/review/emotion_meter.tsv` verdict counts; (2) README/AGENTS test count 394 -> 446; (3) backup copy of rvc/models + review.db; (4) ASK THE OWNER to stop the local Qwen (`llm-control stop`), then `./gpu.sh resume`; (5) Serena memory (one); (6) push.
