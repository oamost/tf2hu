# Task iv3-rvc-gate: automatic quality gate + parameter sweep for the converted clips (README IV.3)

Needs iv1 (rvc_batch) and iv2 (speaker_sim) finished. Notes: agent/notes/iv3-rvc-gate.md. Commit, do NOT push. Same GPU rule: real runs only if < 8000 MiB is used.
Read: `pipeline/rvc_convert.py` (`preservation_metrics`), `run/tts_verify.py` (`evaluate`, `normalise`, Whisper transcriber), `pipeline/rvc_batch.py`, `pipeline/speaker_sim.py`.

## Goal 1: `pipeline/rvc_gate.py`, CLI `python -m pipeline.rvc_gate --speaker S [--src-root paths.TTS] [--conv-root paths.CONVERTED]`
For every converted speech clip (rows speech/tts) compute and write `paths.STATE/rvc_prosody/<speaker>.tsv`:
`id path sim_z sim_verdict wer wer_metric wer_verdict f0_corr dur_ratio rms_corr verdict`
- sim: `speaker_sim` score (gate_env python; call it as a subprocess and read its TSV), wer: Whisper large-v3 hu transcript of the CONVERTED clip vs the Hungarian text with the
  length-aware limits of `run/tts_verify.py` (`limit_for`), f0_corr: Pearson correlation of f0 contours of source TTS wav vs converted wav (rmvpe from `thirdparty/rvc/infer/rmvpe.py`
  or `librosa.pyin`; voiced frames only; flag `f0_corr` < 0.8), dur_ratio = converted/source duration (must be within 0.97..1.03), rms_corr = existing envelope correlation.
- IMPORTANT (finding of iv2, see agent/reports/iv2-speaker-sim.md): the ECAPA EER between the 17 characters is 22.9 %, so a per-clip similarity pass/fail is noisy. Per clip, `sim_verdict` is `low` ONLY if
  z < the 5th percentile of the speaker's own real same-speaker z scores (computed in calibration/score; add that percentile to `calibration.json` if it is not there); otherwise `ok`.
  The speaker-level gate is the MEAN z of all the speaker's converted clips: it must not be lower than the mean z of the same speaker's raw TTS clips minus 0.5 and must be above `threshold_z`;
  print it as `speaker_gate=ok|FAIL` (a FAIL means: retrain/re-sweep that speaker, not retake clips).
- overall clip `verdict` = `ok` only if sim not `low` (or short), wer ok, dur_ratio ok, f0_corr >= 0.8; else `bad` with the failing reasons in a `reasons` column.
- nonspeech rvc_only clips: only sim_z and dur_ratio are scored (no text).
- Summary printed: counts, mean z, worst 10; list of `bad` ids to `paths.STATE/rvc_prosody/<speaker>.bad.txt`.

## Goal 2: `pipeline/rvc_sweep.py`, CLI `python -m pipeline.rvc_sweep --speaker S [--clips 40]`
Choose per-speaker RVC params automatically on the TTS clips: pick N=40 speech clips (deterministic: lowest sha256(id), 2..8 s, ASR-clean), convert them with each grid point
(index_rate {0.5, 0.75} x protect {0.2, 0.33} x rms_mix_rate {0.25, 0.75} = 8 points, f0 rmvpe, filter_radius 3) via `rvc_batch` into a temp root under `paths.TMP`,
score each point with the gate metrics, rank by (all-ok share, mean sim_z - 2*mean WER). Write the winner to `state/rvc_params/<speaker>.json` and the full table to
`state/rvc_sweep/<speaker>.tsv`. Also estimate `pitch` (semitones, integer, clamp -4..4) from the median f0 ratio (target original clips vs TTS clips) and include it in the grid winner file.

## Tests (tests/test_rvc_gate.py, no GPU): verdict combination, thresholds, dur_ratio, ranking logic, params-file writing, pitch estimate from f0 arrays. Inject scorers/converters.

## Acceptance (agent/reports/iv3-rvc-gate.md <= 25 lines)
1. venv `pytest -q tests` rc 0. 2. `-m pipeline.rvc_gate --speaker heavy --help` and `-m pipeline.rvc_sweep --help` rc 0.
3. Real runs only on a free GPU on the 10 pilot clips (heavy): otherwise "GPU busy, real run not done".
