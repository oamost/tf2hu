# v3 code review (read-only) — 2026-12-08, Qwen

Scope: run/v3_{plan,chain,tts,steps,gate,rank,autopilot,actions,main}.py + dashboard shape.
`pytest -q tests/test_v3_*.py`: 47 passed. No findings: v3_plan.py, v3_chain.py, v3_gate.py, v3_rank.py
(subprocess CLIs of v3_steps verified against rvc_batch / voice_isolator / preview_master / v3_gate argparse:
all flags exist; take-id `<line>~<label>` and raw/converted/final/mastered roots are consistent;
rvc sidecar is content-bound incl. out_path, so labels A-H cannot skip each other's clips).

## MAJOR

1. **run/v3_main.py:96-101 `run_pilot` ignores the `run_all` result.** A pilot stopped by the PAUSE flag,
   the 40 GiB disk guard, or permanently failed batches still yields metrics from the completed batches only;
   `pilot_ok` can pass on that partial set and the autopilot proceeds to the destructive `reset` + full run.
   Trigger: pause during pilot, resume; or disk < 40 GiB mid-pilot; or 1 pilot batch quarantined.
   Fix: `res = v3_chain.run_all(...)` then `if res["stopped"] or res["failed"]: raise RuntimeError(str(res))`
   (Autopilot counts the error and halts with ALERT).

2. **run/v3_main.py:171-175 `start` has no singleton guard.** A second `./v3.sh start` runs a second loop:
   two processes synthesize into the same batch dirs and do read-modify-write merges of candidates.json
   (step_ready), so one process's entries are lost while `ready.done` prevents any re-merge.
   Fix: take an flock/pidfile on `state/v3/autopilot.lock` (or pgrep `run.v3_main run`) before Popen.

3. **run/v3_main.py:162-170 `resume` after a halt is a silent no-op.** On halt the loop exits (return 1);
   resume only clears `halted`/`errors`/ALERT, nothing restarts the loop, so the pipeline stays dead until
   someone notices and runs `start` again — contradicting the code's own comment ("a halted autopilot
   continues"). Fix: in the resume branch, after clearing the state, respawn the detached `run` (same Popen
   as `start`) when no loop is alive.

4. **run/v3_autopilot.py:101-108 `_run` ignores `summary["failed"]`.** Quarantined batches do not halt and
   write no ALERT; the machine goes verify -> done while rows of failed batches never reach candidates.json
   and silently vanish from the dashboard. Fix: `if summary.get("failed"): return self._halt("run: %d batches failed" % len(summary["failed"]))`
   (or at least write `state/v3/ALERT` before advancing).

5. **run/v3_steps.py:109-116 `_labels` + dashboard/Services/CatalogService.cs:~95-104: unsolved lines
   vanish.** A line whose takes are all `silent`/`missing` (or whose text is empty, so no take is ever
   planned) gets no mastered file; CatalogService drops every row with no existing take file, so it never
   appears although its candidates.json entry says `unsolved: true`. The plan requires such lines to reach
   the dashboard marked unsolved. Fix: in CatalogService, emit the clip when a candidates entry with
   `unsolved == true` exists even if no take file exists (v3 side has nothing playable to master).

## MINOR

6. **run/v3_tts.py:70-80 `run_chunk([])` recurses forever.** `run_sequence([])` raises "requests must not be
   empty"; `len(chunk) == 1` is false for 0, so it splits [] into []/[] until RecursionError. Trigger: a batch
   whose rows all have empty text (no plan built). Fix: `if not chunk: return` at the top of `run_chunk`.

7. **run/v3_main.py:99 + 37-56 `take_s` is wrong after a pilot restart.** `t0` resets on every `run_pilot`
   call but `pilot_metrics` counts all takes from the existing gate.json files, so a resumed pilot reports an
   unrealistically low seconds-per-take and the timing gate passes. Fix: persist the pilot start time in
   `state["pilot_elapsed"]` (or use per-take `wall_ms` from tts.json).

8. **run/v3_actions.py:44-50 moves `review/review.db` (plan says COPY); preflight/reset miss plan items.**
   The dashboard runs without review.db for the whole v3 run (backup exists in `state/v3/backup`); the plan's
   "git tag before reset" and "restore_missing dry-run clean" preflight checks are not implemented
   (run/v3_main.py:108-117). Fix: copy instead of move (or document), add the two checks.

9. **run/v3_steps.py:149-156 `step_master` cannot see per-clip mastering errors.** preview_master writes
   `error: ...` into `<label>_table.tsv` and still returns 0, so step_measure happily writes entries whose
   `wav` path does not exist and the dashboard hides those takes silently. Fix: after the run, fail (or flag)
   when the table has `error:` rows for this batch's takes.

10. **run/v3_autopilot.py:77-83 `_stop_qwen` can stall forever without ALERT.** If VRAM stays > 2 GiB because
    a non-Qwen process holds the GPU, it calls `llm-control stop` every 30 s and returns "waiting" indefinitely.
    Fix: count consecutive stop attempts, halt with ALERT after N (e.g. 10).

11. **run/v3_tts.py:21-36 `plan_takes` passes `table=()`.** Two-voice rows (`<redmond>`/`<blutarch>` markers)
    would lose their slot references (`two_voice.select` gets an empty table). Verified latent: 0 marked rows
    in the real state/lines.tsv. Fix: pass the two-voice table, or assert no markers in merge_texts.
