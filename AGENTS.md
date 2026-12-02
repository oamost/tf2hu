# tf2hu agent notes

Hungarian dub of Team Fortress 2 (Drama 3 TTS + F5 fallback + per-speaker RVC). Read `README.md` (state, task table, data layout, commands)
and then `agent/STATE.md` (running jobs, next steps) at the start of every session. "Continue the work" means: resume from `agent/STATE.md`,
do not restart finished tasks.

## Layout (the repository root holds entry points only)
- Root: `README.md`, `AGENTS.md`, `rebuild.sh` (rebuild from scratch), `review.sh` + `review.html` (review dashboard), `gpu.sh` (GPU queue control). **No `.py` and no `.txt` files in the root.**
- `common/paths.py` (every path; `from common import paths`), `mapping/` (extraction, per-line table), `pipeline/` (synthesis, RVC, mastering, encoding),
  `run/` (runners, repair scripts, monitors), `dashboard/` (ASP.NET Core MVC + SQLite backend), `requirements/*.txt` (pinned env lists),
  `tests/` (pytest), `translation/` (the Hungarian corpus), `docs/` (REBUILD, ENVIRONMENT, DECISIONS, DONE), `agent/` (STATE, specs, reports; `agent/notes/` is not committed).
- Nothing generated or downloaded goes into the repo: all data lives under `paths.DATA` (`/data/project/tf2hu`, override `TF2HU_DATA`), the .NET build under `$TF2HU_DATA/dotnet-artifacts`.

## Running things
- Python: always `/data/project/tf2hu/thirdparty/venv/bin/python` (`python3` has no numpy/pytest). Run tools as `-m` modules from the repo root.
  Whisper/RVC use `thirdparty/rvc_env/bin/python`, F5 `alt_tts_env`, similarity `gate_env`, isolator `isolator_env` (separate torch versions: never mix).
- Tests: `/data/project/tf2hu/thirdparty/venv/bin/python -m pytest -q tests` (446 pass). Tests must be hermetic: never read the real `state/` (a test that did broke once the sweep wrote `state/rvc_params/heavy.json`).
- `pgrep`/`pkill -f` patterns match your own shell command line too: use the `[p]attern` form in a separate call, or kill by PID. Never put `pkill -f` and the script path in one command.

## The GPU (one 24 GB card, ~23.5 GB usable, shared)
- One GPU pipeline step at a time. The local Qwen server holds the GPU when it runs (~24 GB): Drama 3 / Whisper / RVC jobs start only after the owner stops it (`./gpu.sh status` shows the queue; never share the GPU without the owner's approval).
- Measured VRAM: Drama 3 ~21 GB (alone), Whisper 5.6 GB at batch 8 (3 shards), F5 1.4 GB (8 processes), RVC training 10-11 GB, RVC conversion up to ~11 GB,
  **RVC sweep up to ~13 GB** (Whisper + RVC call). **Two RVC lanes hit CUDA OOM** (2026-11-27): keep `RVC_LANES=1`; measure before ever raising it.
- Background jobs run `nice -n 15`; the desktop must stay responsive (F5 <= 8 processes, Whisper 3 shards).

## Current pipeline state and the RVC chain
- Repairs (5 Drama 3 retake rounds, F5 passes) are finished. The RVC conversion runs as a failsafe chain: `run/to_rvc_supervisor.sh` -> `run/to_rvc.sh`
  (step markers in `state/to_rvc/*.done|*.failed`, `SUMMARY.txt`, `FINISHED`; log `/tmp/to_rvc.log`). Live view: `watch -n 10 .../python -m run.to_rvc_status`.
  Restart (resumable, single instance): `(setsid nohup bash run/to_rvc_supervisor.sh >> /tmp/to_rvc.log 2>&1 &)`. Edit a running script only after stopping it (bash reads scripts incrementally).
- Owner decisions: the RVC quality gate is OFF (`RVC_GATE=1` re-enables); the sweep stays (max quality, nothing is dropped); **do not start mastering, encoding or install
  without the owner's approval**; the final QA is done by the owner on the dashboard at the very end.
- A sweep must never write parameters from failed grid points (guard in `rvc_sweep`); a speaker without a valid sweep falls back to the default parameters.
- Rows of `state/lines.tsv` without an id (584 nonspeech `rvc_only` rows) get `NS-<sha1(path)[:10]>` via `run/tts_batch.py: row_key` - use it everywhere ids are needed.

## The review-v2 GPU queue (2026-12-01)
Everything left before the owner's review runs as ONE resumable job: `run/gpu_queue.sh` (steps + markers in `state/gpu_queue/`, log `/tmp/gpu_queue.log`;
bulk round 1 -> human/robot RVC training -> pitch_tune -> waits for `FULL_REVIEW_DONE` -> round 2 -> +2 variants -> main reconvert + isolator ->
round-30 candidates -> mastering to `out/preview/src_v11` (NO game pack, owner) -> measurements -> verify). Control ONLY via `./gpu.sh status|pause|resume`
(pause kills the queue's process group, repairs set-aside takes and checks training checkpoints). Clip lists are frozen once written. A watchdog automation
polls `/api/pipeline` every 30 min and wakes the LLM on failed / stalled / dead. The dashboard plays `src_current` WAVs (fallback: the old pack).

## Review dashboard
`./review.sh` toggles the server (`start|stop|restart|status|build`), `http://127.0.0.1:8765/`. Backend: ASP.NET Core MVC (`dashboard/`, .NET 10) + SQLite
(`state/review/review.db`), front end `review.html` (single file, no keyboard shortcuts by owner request, text via `textContent`). Rejected clips export to
`state/review/rejected.tsv` + `rejected_<speaker>.txt` (feed for `--only-ids`). To test the UI in a real browser: `thirdparty/pw_env` (Playwright, `PLAYWRIGHT_BROWSERS_PATH=thirdparty/pw_browsers`).

## Applying the owner's review
`bash run/apply_review.sh <speaker>` (needs the GPU: pause the RVC chain first) classifies the rejected clips by their comments (`run/apply_review.py`:
keep_original / f5 / drama3 / drama3_tags), builds candidates, picks the best by Whisper + low-band share, installs it, re-converts only those clips with `rvc_batch --lines`
and records the fixes in the `fixes` table of `state/review/review.db` (the dashboard shows them yellow = re-listen). Rules: accepted clips are never touched; the owner's
rejection beats the Whisper gate (never let `tts_verify` swap a rejected take back); **finalizing is done only by the LLM** after the owner closes a review wave and hands over the report:
`python -m run.apply_review finalize --speaker X` (accepted + applied keep_original -> `finals` table with SHA-256 of the delivered files; the dashboard locks them, the API answers 409; `finals-check` detects drift; `unfinalize` only on the owner's explicit request); `keep_original` = `rule=copy` via `mapping/keep_original.tsv` (also applied by `mapping/lines.py`).

Review v2 rules (owner, 2026-11-30): F5 is abolished; every fix round makes 3 Drama 3 candidates with 3 seeds; a clip rejected
AGAIN after a fix stops `apply_review.sh` at the `reword` step (exit 3, list in `fix_work/<sp>.r<N>.reword_needed.tsv`): the LLM writes
3 word-level rewrites per clip (same meaning, fits the original length, avoids the risky words of `mapping/tts_lexicon.tsv`) into
`fix_work/<sp>.r<N>.text_overrides.tsv` (id, hungarian, variants `a||b||c`, note) and reruns; each candidate uses one rewrite.
The same gate asks for 3 LLM tag variants for every "érzelemszegény" clip (same words; tags at the start AND inside the line where
the emotion changes - inline tags are supported everywhere: Drama 3, tts_lexicon, tts_verify, run.emotion_tags).

## Conventions
- Code, comments, commit messages in English; README and talking to the user in Hungarian. Small commits, push finished work (see the global rules).
- Keep `agent/STATE.md` (<= 80 lines) current after every step; mark README rows `kész` only after re-running the acceptance command yourself.
- Home Assistant, GitHub, Serena, Context7: use the MCP/tools described in the global rules; durable findings go to ONE concise Serena memory.
