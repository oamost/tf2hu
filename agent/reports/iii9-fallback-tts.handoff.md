# HANDOFF iii9-fallback-tts (2026-11-26 ~15:5x)

## Done (uncommitted, in the working tree)
- `requirements-alt-tts.txt` (523 pins, uv compile: f5-tts==1.1.22, torch/torchaudio 2.9.1+cu128).
- `run/alt_tts_env.py`: uv venv + `uv pip sync` (positional requirements file, NOT `-r`) + probe verify
  (torch 2.9.1+cu128, f5-tts 1.1.22, vocos 0.1.0, CUDA, 3090 Ti) + bootstrap artifact hash check.
  RUN: `venv/bin/python -m run.alt_tts_env` -> rc 0, probe printed:
  `python=3.12.16 torch=2.9.1+cu128 torchaudio=2.9.1+cu128 f5-tts=1.1.22 vocos=0.1.0 numpy=2.5.5 soundfile=0.14.0 device=NVIDIA GeForce RTX 3090 Ti`.
  Env at `/data/project/tf2hu/thirdparty/alt_tts_env`.
- `run/bootstrap.py`: 6 new DeclaredArtifact entries (`f5_tts_hungarian_checkpoint|vocab|config`,
  `f5_vocos_config`, `f5_vocos_weights`, `alt_tts_venv_python`), all weights already downloaded+hash-verified:
  f5-tts-hungarian/model_last_final.safetensors 671699880 e0faed30..., vocab.txt 228 6d234b4a..., config.json 1374 13cb7afb...,
  vocos-mel-24khz/config.yaml 461 da903392..., pytorch_model.bin 54365991 97ec976a... (all under thirdparty/).
- `pipeline/fallback_tts.py`: clean_text, model_text (lowercase: HU vocab has no capitals, unknown chars map to index 0),
  natural_seconds/plan_fix_duration (fix_duration is TOTAL incl. reference: ref_frames + clamped target, 0.8x-1.25x natural),
  F5Engine (lazy load, vocoder_local_path, preprocess_ref_audio_text for the exact trimmed ref length, fixed seed, 48 kHz mono s16),
  module-level synthesize(), CLI `--engine f5 --text --out --reference-from SPEAKER --target-seconds --seed`.
- `run/fallback_run.py`: failing set (newest verdict bad, lines.tsv speech/tts, wav exists), gap_compact exclusion
  (state/gap_compact/<speaker>.tsv col id, printed), deterministic reference (ok, 5-12 s, lowest sha256(id); else closest to 8 s),
  placement: K=next_attempt(table) at placement, archive `_takes/<stem>.attempt<A>.wav` where A = the clip's own newest attempt
  (= K-1 when verified in the last pass; needed so keep_best_take finds it), refuse+skip on archive collision, lineage json,
  sidecar state/fallback_run/<speaker>.tsv (resume), --limit/--all/--dry-run/--emit-ids, progress every 50, summary+peak VRAM.
- `tests/test_fallback_tts.py` written. `tests/test_fallback_run.py` NOT written yet.

## Remaining
1. Write `tests/test_fallback_run.py`: failing-set/newest-verdict, gap exclusion, reference determinism (+8 s fallback),
   K/archive naming + collision skip, sidecar resume, swap-back via `run.tts_verify.run(transcribe=fake)`.
2. `venv/bin/python -m pytest -q tests` (expect 190+new, rc 0).
3. Acceptance 2: `alt_tts_env/bin/python -m pipeline.fallback_tts --engine f5 --text "Szép volt, bajtársak!" --reference-from heavy --out /tmp/x.wav`.
4. Smoke: only after `state/gap_compact/heavy.tsv` exists or 20 min passed:
   `alt_tts_env/bin/python -m run.fallback_run --speaker heavy --limit 20 --emit-ids /tmp/ids.txt` then
   `thirdparty/rvc_env/bin/python -m run.tts_verify --speaker heavy --only-ids /tmp/ids.txt`. Report ok/bad, s/clip, peak VRAM.
   Do NOT start the full run. Do not run pipeline/gap_compact.py.
5. Commit own files only (no push), write agent/reports/iii9-fallback-tts.md (<=25 lines).

## Open risks
- F5TTS(vocoder_local_path=...) untested against the real model; preprocess_ref_audio_text cache makes the ref length exact.
- heavy table: 749 bad, attempts max 1 -> K=2, most clips A=0 -> archives `.attempt0.wav` (no collisions expected).
