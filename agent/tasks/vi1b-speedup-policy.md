# Task vi1b-speedup-policy: change the mastering duration policy (owner decision 2026-11-26)

Notes file: agent/notes/vi1b-speedup-policy.md (max 40 lines, not committed). Repo /project/tf2hu, venv python `/data/project/tf2hu/thirdparty/venv/bin/python`.
Commit only your own files (pipeline/mastering.py, tests/test_mastering.py, the new pipeline/master_gate.py + tests/test_master_gate.py), do NOT push. CPU only, NO GPU. Other jobs use the GPU and ~8 CPU
processes: real runs at most 4 jobs under `nice -n 15`. Do not touch run/*.sh, run/tts_*.py, run/fallback_run.py, run/pron_check.py, pipeline/gap_compact.py or anything under /data/project/tf2hu/state
except new files under state/mastering and state/master_gate.

## Owner decision (replaces the old +-8 % / +-15 % fit/strong/retake policy of pipeline/mastering.py)
Measured: 52 % of the dubbed clips are LONGER than the original, 21 % much shorter. Policy now:
1. A clip LONGER than the original (core/target_core factor > 1.02) is SPED UP (pitch preserved, rubberband R3 `-3 -D` as now) to the original length, but by AT MOST x1.20
   (`MAX_SPEEDUP = 1.20`). Beyond the cap the clip is sped up by exactly 1.20 and stays longer than the original (a leftover overrun).
2. A clip that is SHORTER than the original, or within 2 % of it, is NOT time-stretched at all (a shorter clip simply ends earlier). No slowing down, ever.
3. Loudness (gain-only LUFS match, true-peak ceiling) and the head/tail silence anchoring stay exactly as they are.
4. Classes (column `stretch_class`): `fit` (within 2 %, no stretch), `shorter` (clip shorter, untouched), `speedup` (factor 1.02..1.20, now fits), `capped` (factor > 1.20: sped up by 1.20, still longer).
   Remove `classify_ratio`, FIT_*/STRONG_* and the `retake` class. Keep `tool` handling (atempo fallback flagged `+atempo`).
5. New table columns appended at the END of TABLE_HEADER: `speed` (factor applied, 1.000 if none) and `overrun_sec` (output length minus original length, 0 if not longer, 3 decimals).
   `needs_retake` becomes "1" only for `capped` clips with overrun_sec > 2.0 (information list `state/mastering/<speaker>.retake.txt` stays; rename nothing else). Old tables must stay readable (missing new columns = blank).
6. Update the module docstring, the tests (rewrite the class/threshold tests: factors 1.00/1.02/1.10/1.20/1.21/1.5, shorter clips untouched with the same samples, overrun_sec and speed values, resume, retake list)
   and keep every other test passing.

## New: pipeline/master_gate.py (Whisper check of the SPED-UP clips; torch only in the rvc_env python, same pattern as run/tts_verify.py `whisper_transcriber`)
`python -m pipeline.master_gate --speaker S [--only-sped]`: for every mastered clip with `speed` > 1.0 (table state/mastering/<speaker>.tsv), transcribe `paths.MASTERED/<speaker>/<rel>.wav` with
`run.tts_verify.whisper_transcriber` and score with `run.tts_verify.evaluate(ref_text, hyp)` where ref_text = the `ref_text` of the NEWEST row of `state/tts_verify/<speaker>.tsv` for that id (read-only!).
Verdict `revert` if the sped-up clip FAILS the gate while the source take passed (newest tts_verify verdict ok); else `keep`. Write `state/master_gate/<speaker>.tsv` (`id speed wer verdict`) and
`state/master_gate/<speaker>.revert.txt` (ids, one per line). A `--no-speedup-ids FILE` option for `pipeline.mastering` makes it master those ids with speed 1.0 (loudness only) so the reverted clips can be redone.
Never write to state/tts_verify. Inject the transcriber for tests (no torch in the project venv).

## Acceptance (agent/reports/vi1b-speedup-policy.md, <= 25 lines: exact commands, rc, tails)
1. `/data/project/tf2hu/thirdparty/venv/bin/python -m pytest -q tests` rc 0.
2. Real run on 30 clips: `nice -n 15 ... -m pipeline.mastering --speaker heavy --src-root /data/project/tf2hu/tts --limit 30 --jobs 4`, then show the class counts and the speed/overrun columns.
   (Mastered output goes to /data/project/tf2hu/mastered/heavy; fine, it is regenerable.)
