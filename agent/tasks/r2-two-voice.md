# Task r2-two-voice: segment-wise render of two-voice Mann Brothers rows in a repair round

Goal: in a repair round (run/repair_steps.py, root $DATA/v3r2), a mann_brothers row whose take texts carry
`<redmond>`/`<blutarch>` must be rendered like `run/v3_two_voice_fix.py` does for v3 (one Drama 3 request
per segment with that voice's reference, then RVC with that voice's model redmond/blutarch, isolator,
concat per take, then the normal master/measure/ready). The current single mann_brothers RVC model makes
both voices sound like blutarch (owner: "csak blutarch hallatszik").

Files: new `run/repair_two_voice.py`, hook in `run/repair_steps.py` (`make_steps`), new `tests/test_repair_two_voice.py`.
Do NOT edit run/v3_two_voice_fix.py; reuse its helpers (`segments`, `build_subs`, `concat_wavs`) and
`pipeline.two_voice.select`, `run.v3_tsks` pieces as needed.

Contract (steps are (Batch, Path) functions; state files in the batch workdir `wd`, resumable via markers):
- `is_two_voice(ctx, batch) -> bool`: any text_<LABEL> of the batch rows contains `<redmond>` or `<blutarch>`.
- Text fix before segmenting: `compose` puts `[tags] <marker> sentence`; move the tags after the marker
  everywhere: `re.sub(r'((?:\[[^\]]*\]\s*)+)<(redmond|blutarch)>', r'<\2> \1', text)`.
- `tts`: labels = repair_plan.LABELS (A-V) that have a non-empty `text_<label>` in ctx.rows; build_subs for
  each label with the fixed text; keys `f"{sub['id']}~{label}"`; Request with that voice's Reference
  (tts_two_voice.select(ctx.table, ctx.english, paths.INPUT, reference_decision) -> voices); seed
  seed_for(key, 0); synthesize via ctx.tts_mod.synthesize in chunks of 48 with staging_dir ctx.root/staging/batch.id;
  write tts.json + texts.json (sub keys and also parent take keys `f"{id}~{label}"` -> fixed full text).
- `gate`: call v3_steps._gate(ctx, wd); fold each parent take `id~label` from its sub keys
  (`id-label-s<n>~label`): verdict ok only if all subs ok (else bad/missing), hyp joined, wer max,
  duration sum; write folded parent entries into gate.json and keep sub entries in seg_gate.json
  (rvc/iso read seg_gate.json). Apply repair_dupcheck.repeated to parent takes like repair_steps.step_gate
  (verdict `dup`).
- `rvc`: for every voice present in usable subs (verdict ok/bad), write the same `--jobs` json shape as
  v3_steps.step_rvc (one job per label: name=label, lines=<lines_<label>_<voice>.tsv with columns
  id,speaker,path,tts_text populated from the subs>, tts_root=ctx.root/raw/<label>,
  out_root=ctx.root/converted/<label>) and run `ctx.py["rvc"] -m pipeline.rvc_batch --speaker <voice>
  --jobs ...` (fall back per-label like v3_steps.step_rvc on failure).
- `iso`: per label and voice run `ctx.py["iso"] -m pipeline.voice_isolator --speaker <voice>
  --src-root converted/<label> --dst-root final/<label> --state-root state/<label>` (same args as
  v3_two_voice_fix); after isolating, concat the usable segments of every parent take in order with
  `concat_wavs` into `final/<label>/mann_brothers/<relative_clip(parent path)>.wav`.
- master/measure/ready stay the existing repair steps (parent gate keys + final file path must fit
  v3_steps.step_master / step_measure).
- Hook: in repair_steps.make_steps, the tts/gate/rvc/iso entries inspect the batch and dispatch to
  repair_two_voice when is_two_voice, else the normal step.

Acceptance: `nice -n 19 /data/project/tf2hu/thirdparty/venv/bin/python -m pytest -q tests/test_repair_two_voice.py tests/test_v3_two_voice_fix.py tests/test_repair_main.py` passes (no GPU: fake ctx/run_cmd/tts_mod),
and `git commit` only the 3 files (never push). Follow rule 5c (serena first). Notes: agent/notes/r2-two-voice.md.
