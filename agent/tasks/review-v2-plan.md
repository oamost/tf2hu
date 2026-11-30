# review-v2 plan (owner requests 2026-11-30 02:00-02:30), checklist

Owner decisions (question tool, 02:2x): reset with backup; review per speaker only when its audio is final;
auto-pass only for clips played to the end; machine keep-English = separate collapsed quick list; the HU audio is the
post-isolator take with the preview-pack mastering, levels 1:1 with the newest preview pack.

| # | Request | Plan | Needs | Status |
|---|---|---|---|---|
| 1 | Reset all review state, no history shown | backup `state/backup_review_reset_20261130_0226/review.db`, 5 tables emptied | - | DONE |
| 2 | Simple, human-QA dashboard, little scrolling | spec `review-v2-dashboard.md` (compact rows, one focused item, details collapsed) | me | DONE (review.html v2) |
| 3 | Feedback only on faulty clips; no feedback = passed | pass = HU played to the end AND no flag (owner choice) | dashboard | DONE |
| 4 | Space plays EN then HU for the focused item | Space = EN then HU; arrows = prev/next (owner asked; overrides the old no-shortcut rule) | dashboard | DONE |
| 5 | Only EN + final HU per item (no Drama3/RVC stages) | HU = pack file of the newest preview build (isolator -> preview_master); EN = original levelled to the same target | pipeline + dashboard | DONE (variants en/hu) |
| 6 | Levels 1:1 with the newest preview pack | the dashboard plays the pack files themselves; EN reference levelled by the same chain (no tempo/EQ) | pipeline | DONE (run/review_en, run/review_ready) |
| 7 | Voice isolator on every RVC clip | `pipeline.voice_isolator` converted -> final/; CPU measured 27.5 s/clip (~90 h for 12k): GPU only | GPU | gpu queue |
| 8 | Expandable details per item | collapsed panel: engine, ASR transcripts, WER, lexicon words, pitch, fix history | dashboard | DONE |
| 9 | Per speaker: total EN time, HU time, listened time | header: sum EN dur, sum HU dur, sum of played seconds (new listen log) | dashboard | DONE |
| 10 | English-only lines not shown | rule=copy rows hidden; machine suggestions (621, note "machine suggestion" in mapping/keep_original.tsv) in a collapsed quick list with "Legyen magyar" | dashboard + apply_review | DONE |
| 11 | Separate "érzelemszegény" (flat emotion) flag, fixable on transcript level | flag -> apply_review action drama3_tags (tag variants in tts_text: [excited][shouting]...) | dashboard + apply_review | DONE |
| 12 | Duplicated sentence (2x) | flag reason "duplázott"; machine pre-scan: ASR word timestamps + speech rate on the final clip | GPU (ASR) | gpu-next 2 |
| 13 | Drama 3 spoke English from Hungarian text | text is NOT English (27 suspicious rows are legit words): acoustic -> Whisper language-ID p(en) on the final clip; flag reason "angolul/angolos" | GPU (ASR) | gpu-next 2 |
| 14 | Abolish the F5 fallback; fix D3 errors with alternative words | apply_review: remove the f5 step, classify f5 -> drama3 + lexicon/alt wording; 637 current F5 takes -> D3 regenerate; F5 clips hidden until replaced | GPU (D3) | f5 step removed DONE; 637 takes -> D3 on GPU |
| 15 | Global pronunciation lexicon (férgek, francba, őrtorony, final -c) | `word-lexicon-01.md` (lexicon + respell/replace), A/B on GPU, owner approves; dashboard "⚠ szó" badge goes into v2 | GPU A/B | lexicon DONE, A/B on GPU |
| 16 | Truncated word endings (harminc -> harmin/harmink) visible on the dashboard | word_flags (both ASRs) -> "⚠ szó" badge with what the ASR heard | GPU refresh | DONE (word_flags, 545 clips) |
| 17 | Thin / too high voices | RVC pitch fix (13/17 at the +4 clamp; heavy +10 st) | GPU | gpu-next 1 |
| 18 | Slightly louder | preview v6 (-9 LUFS): built, median -9.7 LUFS, check 0 problems | CPU | built, install when the game is closed |
| 19 | Re-review old-accepted + never-reviewed clips in v2 | all clips start unheard after the reset; speaker unlocked when ready (#20) | - | by design |
| 20 | Per-speaker readiness | `state/review/ready.json`: isolator done, pitch OK, no F5 take left, lexicon applied; the dashboard shows "kész / készül" | pipeline | DONE (run/review_en, run/review_ready) |

Also reflects: no retry cap for Drama 3 (owner, 11-30); finalizing still only by the LLM after the owner's report.
Order once the GPU is free: 17 pitch (pilot) -> 15 lexicon A/B -> 14 F5->D3 + alt words -> 7 isolator -> 12/13/16 ASR pre-scan
-> 6 render (preview_master on final/) -> 20 ready -> owner reviews speaker by speaker.

Owner 2026-11-30 (latest): EVERY step is done by the LLM, including the decisions (pitch direction from measurement,
lexicon A/B winners, wording changes); the owner only reviews at the very end (and the iterative LLM fix rounds after it).
Pronunciation dictionary: `python -m run.d3_lexicon` -> state/review/d3_pronunciation.tsv (8024 words, P(right), basis).
