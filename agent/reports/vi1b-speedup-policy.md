# Report vi1b-speedup-policy

Changed: `pipeline/mastering.py` (new duration policy: no slowing, long clips sped up to the
original length with `MAX_SPEEDUP = 1.20`; classes `fit` 0.98..1.02 / `shorter` < 0.98 /
`speedup` 1.02..1.20 / `capped` > 1.20 sped by exactly 1.20; `classify_ratio`, FIT_*/STRONG_*
and `retake` removed; table columns `speed`, `overrun_sec` appended; `needs_retake` = 1 only
for `capped` with overrun > 2 s; `--no-speedup-ids FILE` masters ids with speed 1.0, class
flagged `+plain`). New `pipeline/master_gate.py` (+ `tests/test_master_gate.py`): Whisper check
of the sped-up mastered clips against the newest `state/tts_verify` ref_text (read-only), verdict
`revert` when the sped clip fails and the source take passed, writes `state/master_gate/<speaker>.tsv`
+ `.revert.txt`; transcriber injectable. Tests rewritten in `tests/test_mastering.py`
(factors 1.00/1.02/1.10/1.20/1.21/1.5, shorter untouched, capped speed/overrun, retake list,
resume, old table readable, `--no-speedup-ids`).

1. `nice -n 15 /data/project/tf2hu/thirdparty/venv/bin/python -m pytest -q tests` -> rc 0
   `292 passed in 24.47s`
2. `nice -n 15 /data/project/tf2hu/thirdparty/venv/bin/python -m pipeline.mastering --speaker heavy --src-root /data/project/tf2hu/tts --limit 30 --jobs 4` -> rc 0 (4.5 s)
   `selected=30 pending=30 skipped=0 missing=32 plain=0` / `mastered=30 failed=0`
   classes: `shorter=12 speedup=9 capped=8 fit=1`, `needs_retake=0`, speed 1.000..1.200,
   e.g. `HEAVY-0015 capped 1.200 0.548`, `HEAVY-0024 capped 1.200 0.681`, fit/shorter/speedup
   rows all `0.000`; max overrun 0.711 s (nothing over 2 s in this 30).
3. `python -c "master_gate.select_rows(mastering.read_table(...))"` on the real table -> 17 sped
   rows selected (same with `--only-sped`); no torch import at module load (project venv).
Note: the old 6-row pilot `state/mastering/heavy.tsv` (old policy classes) was moved to
`/tmp/vi1b_backup/` before run 2 so the counts show new-policy rows only; it is regenerable.
Not committed: the report/notes; `run/fix_loop.sh`, `run/scan_f5.sh` and `run/tts_status.py` in the
working tree are somebody else's changes.
