# Report iv3-rvc-gate: RVC quality gate + parameter sweep (IV.3)

New: `pipeline/rvc_gate.py`, `pipeline/rvc_sweep.py`, `tests/test_rvc_gate.py` (31 tests, injected fakes only).
Run both with `thirdparty/rvc_env/bin/python` (Whisper, librosa); ECAPA runs as a gate_env subprocess (CPU, nice 10).
- Gate table `state/rvc_prosody/<spk>.tsv`: spec columns + `reasons`; `<spk>.bad.txt`; Whisper hyps cached by file sha256
  (`<spk>.asr.tsv`). `sim_verdict` low only below the speaker's own 5th percentile of same-speaker z; <1 s = short.
  Speaker gate (`speaker_gate=ok|FAIL`, `--strict` -> rc 1): mean z of converted speech clips > threshold_z and >= raw TTS mean z - 0.5.
  Nonspeech rvc_only: sim_z + dur_ratio only. f0 = librosa pyin on the CPU (log-f0 Pearson, voiced-in-both frames).
- Sweep: 40 clips (lowest sha256(id), 2..8 s, ASR-clean from `state/tts_verify`), 8 grid points via `rvc_batch.run` into
  `paths.TMP/rvc_sweep/<spk>` (own sidecar state), pitch estimate applied to all points, winner -> `state/rvc_params/<spk>.json`
  (old kept as `.json.prev`, checked with `rvc_batch.load_params`), table -> `state/rvc_sweep/<spk>.tsv`.
- Deviation: the 5th percentile is NOT in `calibration.json` (state file and speaker_sim.py are off limits): `rvc_gate.reference_percentile`
  computes it from the cached reference embeddings (the 20 centroid clips left out). heavy: p5=1.402, mean z 3.25, threshold_z 0.466 (p5 > threshold_z).

## Acceptance
1. `venv python -m pytest -q tests` rc **0**, `221 passed in 24.20s`.
2. `-m pipeline.rvc_gate --speaker heavy --help` rc **0**; `-m pipeline.rvc_sweep --help` rc **0**; `rvc_env python -m py_compile` of both rc 0.
3. **GPU busy, real run not done**: nvidia-smi 17114 MiB (> 8000 limit; both CLIs refuse with rc 3 and that message).
   CPU only: `gate_env python -m pipeline.rvc_gate --speaker heavy --ref-percentile-worker /tmp/p5_heavy.json` rc 0 (cache hits, 1 s);
   `-m pipeline.rvc_gate --speaker heavy --dry-run` rc 0: `converted=0 unconverted=1171 missing_sources=240`.
Open: the real `sim_subprocess`/`whisper`/`pyin` paths ran only as far as above; first real run on the 10 pilot clips after TTS.
