# HANDOFF (2026-11-27 ~16:45 CET) - for the next agent (DeepSeek); read AGENTS.md, README.md, agent/STATE.md first

## Situation in one paragraph
Hungarian TF2 dub. TTS (Drama 3 + F5 fallback), all repair rounds, and **RVC conversion for all 17 speakers are finished** (`state/to_rvc/FINISHED`, no failed steps).
The owner is now reviewing the clips speaker by speaker in the dashboard (`./review.sh`, http://127.0.0.1:8765, currently RUNNING) and sends a report per wave
("megvan", "átnéztem a sárgákat"). **Only heavy (non-MvM) is fully reviewed and finalized (763 clips locked)**; the other 16 speakers and heavy's MvM clips are unreviewed.
Nothing runs on the GPU now (420 MiB used), no automations exist, `git status` is clean except `agent/notes/` (not committed on purpose).
Do NOT start mastering / encoding / install without the owner's explicit approval (rule from the owner; install also needs it).

## What you do when the owner reports a review wave for speaker X  (the loop that worked for heavy)
1. Read the DB (never write verdicts yourself): `sqlite3 /data/project/tf2hu/state/review/review.db`
   - tables: `verdicts` (accept|reject|open + comment/tags/updated_at), `verdict_log` (every autosave), `fixes` (last fix per clip), `fix_log` (all fixes = round boundaries),
     `finals` (locked clips + SHA-256 of delivered files). Dashboard ids: `HEAVY-0001`; rows without an id are `NS-<sha1(path)[:10]>` (`run/tts_batch.py: row_key`).
2. **Finalize the accepted ones**: `python -m run.apply_review finalize --speaker X` then `finals-check --speaker X` (must say 0 changed). Only YOU (the LLM) finalize, after the owner's report;
   the owner cannot (UI locks them, the API answers 409). `UNFINALIZE_IDS=a,b python -m run.apply_review unfinalize --speaker X` only on his explicit request.
3. For the remaining rejects read the comments and act (`python -m run.apply_review plan --speaker X --round N` shows the classes). The classifier (`classify()` in `run/apply_review.py`):
   "maradjon az (eredeti) angol" -> keep_original (rule=copy, finalized immediately by `finalize` too); "drama 3" -> Drama 3 only; "f5" -> F5 fallback; tag/érzelem/kiabál -> varied tags;
   other "újra kell generálni" -> fresh Drama 3 seeds. **Comments that change the text** ("legyen X az átirat", "magyar legyen", "variáld") are NOT automatic: write
   `state/review/fix_work/X.r<N>.text_overrides.tsv` (columns `id	hungarian	variants	note`, variants = tts_text candidates separated by `||`, note = shown in the dashboard) and, if F5 candidates
   should be added to a Drama 3 clip, `X.r<N>.also_f5.txt` (ids). `retext` patches `translation/X.tsv` and `state/lines.tsv` from it (commit the translation change).
4. Run `bash run/apply_review.sh X N` (N = review round, 1 for the first wave of a speaker, then 2, 3 ...; each round has its own attempts/seeds: Drama 3 attempts 61+3(N-1).., F5 seeds 41+4(N-1)..).
   It does plan, retext, keep, F5 candidates (alt_tts_env), Drama 3 candidates (21 GB VRAM, alone on the GPU), Whisper selection + install, RVC re-conversion of only the replaced clips, record into `fixes`.
   Use `setsid nohup ... > /tmp/apply_review_X_rN.log 2>&1 &`; it is resumable (done markers in `fix_work`). The clips become yellow (re-listen) and the owner re-judges; repeat from step 1.
5. Report to the owner in Hungarian: counts, which clips the Whisper gate still flags (its verdict is unreliable on short shouted words; the ear decides), anything unusual.

## Dashboard semantics (do not break)
Statuses: grey open, orange note-only, red rejected, yellow fixed/re-listen (`fixes.applied_at` > his last decision), blue accepted (not yet final), green + lock final (row in `finals`).
Listening counter (🎧 N×) = review rounds with a decision; a round ends when a fix is applied (`fix_log`). A yellow clip opens with an EMPTY comment box (old comment lives in the history table of the clip sheet).
HU/EN badge = language of the delivered audio. No keyboard shortcuts (owner request). Autosave on every change, no submit button. Source: `review.html` (single file) + `dashboard/` (ASP.NET Core MVC, .NET 10, SQLite).
`./review.sh [start|stop|restart|status|build]`; after C# changes run `./review.sh restart`. Isolated UI/API tests: copy the pattern with a temp `TF2HU_DATA` (symlinks to the real data, own `state/review`) on another port + Playwright (`thirdparty/pw_env`, `PLAYWRIGHT_BROWSERS_PATH=thirdparty/pw_browsers`); never test against the owner's real DB.

## Remaining pipeline after the review (all need the owner's go-ahead)
1. Voice isolator: only if it measurably improves the RVC output (measure ~40 clips before/after; the dashboard has an "Isolator-ozott" player).
2. Mastering (`./rebuild.sh --only master`, speed-up <= +20 %), then `master_gate`; 3. Encoding (`--only package`, `pack/`); 4. final QA by the owner on the `pack` variant; 5. install (`run.install_dub`, needs approval).
Open issues: ENGIN-0483 has no TTS clip (F5-fillable); clips whose length is outside +-15 % after mastering; the `different_words` class (2033 clips); HEAVY-0243/0244 ("Balra!") are 1.25 s vs 0.69 s original (mastering cannot shrink it fully).
Rows with rule=copy because of the owner's "keep English" (107 for heavy) are listed in `mapping/keep_original.tsv` (also read by `mapping/lines.py`); the TTS/RVC/master steps skip them, `encode_final` copies the original byte for byte.

## Gotchas that cost time (read before running commands)
- `pkill -f` / `pgrep -f` patterns that appear in YOUR OWN command line kill your shell (exit 143). Use the `[x]` bracket form in a separate call, or kill by PID. In zsh `kill $VAR` with several PIDs does not word-split: list the PIDs explicitly.
- Never edit a running bash script (bash reads it incrementally); stop it, edit, restart. `kill -9` the supervisor AND the chain AND the child python or the chain restarts the child.
- One GPU, ~23.5 GB usable: Drama 3 needs ~21 GB alone; RVC sweep peaks ~13 GB (two lanes OOM'd); never run two GPU pipeline steps together. F5 (1.4 GB, CPU-bound) can run beside an RVC job.
- The owner's rejection beats the Whisper gate: never let `tts_verify` swap a rejected take back (apply_review installs the chosen candidate itself and archives the old take in `tts/<speaker>/.../_takes/review/`).
- F5 returns SILENCE for a one-word line (< 1 s) when a target duration is forced; `apply_review` already passes no duration for those. Check RMS of any new F5 take.
- The "thin voice" metric (share of energy below 300 Hz) only gives a direction (thin takes ~0.02, accepted median 0.09); selection credits it up to 0.20 and distrusts > 0.69.
- `rvc_batch` is hash-bound: replaced TTS clips are reconverted by `rvc_batch --speaker X --lines <table with only those rows>`; never rerun the full batch with different params over finalized clips.
- Tests must be hermetic (never read the real `state/`). `python -m pytest -q tests` -> 312 pass. Python is always `/data/project/tf2hu/thirdparty/venv/bin/python` (rvc_env for Whisper/librosa, alt_tts_env for F5).
- Commit small, push finished work (`git push` works); code/comments/commits English, README + talking to the owner Hungarian. Keep `agent/STATE.md` <= 80 lines.
- Subagent policy: announce every spawn in one Hungarian line and label it `[model][effort][type][name]`; the local Qwen is OFF (GPU belongs to the pipeline).

## Verification commands
`python -m run.apply_review finals-check --speaker X` | `python -m run.to_rvc_status` | `python -m run.tts_status` | `python -m pytest -q tests` | `./review.sh status` | `git status --short`
