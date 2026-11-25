# Task iv2-speaker-sim: speaker-similarity scorer with automatic calibration (README IV.3)

Notes file: agent/notes/iv2-speaker-sim.md (max 40 lines, not committed). Repo /project/tf2hu. Commit, do NOT push. Respect the GPU rule of iv1 (small model: <1 GB VRAM, CPU fallback is fine; real run only if < 8000 MiB used).
New env (do not touch `thirdparty/venv` or `rvc_env`): `thirdparty/gate_env` (python 3.12 via uv like `run/rvc_env.py`; pin versions in `requirements-gate.txt`; torch cu126 or cu128 wheel;
`speechbrain`, `soundfile`, `numpy`, `scipy`). Declare the model in `run/bootstrap.py` DECLARED_ARTIFACTS (name, size, sha256, url) if it is a downloadable file; otherwise document the HF revision.
Research decision (see agent/notes): model = SpeechBrain ECAPA-TDNN `speechbrain/spkrec-ecapa-voxceleb` (Apache-2.0, 16 kHz mono, 192-d). NEVER use a fixed absolute cosine threshold: calibrate (below).

## Goal: `pipeline/speaker_sim.py` (+ CLI `python -m pipeline.speaker_sim calibrate|score ...`, run with `thirdparty/gate_env/bin/python`)
1. `embed(wav_paths) -> array`: resample to 16 kHz mono, skip clips < 1.0 s, batch, L2-normalised embeddings, cache to `paths.STATE/sim_cache/<sha256>.npy` (key = file sha256).
2. `calibrate`: references = ORIGINAL English clips `paths.INPUT/<path>` of every speaker with a RVC model (17 speakers, category speech, >= 1.0 s). Build positive pairs
   (same speaker, different lines) and negative pairs (different speakers) with a fixed seed, sample up to 20000 each; cosine scores; per-speaker cohort stats
   (mean/std of the other 16 speakers' scores against that speaker's reference centroid = top-k mean of its clips, k=20 by length) for z-norm; the EER threshold on the
   z-normalised scores. Write `paths.STATE/rvc_gate/calibration.json` (eer, threshold_z, per-speaker cohort mean/std, counts, model id, date). Print EER and the same-/different-speaker means.
3. `score --speaker S --dir DIR [--out TSV]`: for every wav under DIR (converted clips): cosine to the speaker's reference centroid, z-normalised with the cohort stats,
   verdict `ok` if z >= threshold_z else `low`; TSV columns `path cos z verdict`. Clips < 1.0 s get verdict `short` (not failed).
4. Cross-language caveat in the docstring: absolute cosines shift between English originals and Hungarian clips, hence z-norm + domain-gap check: report the mean z of the
   10 pilot TTS clips (`state/pilot/lines.tsv`, wavs in `tts/heavy`) as a sanity value in the calibration output when they exist.

## Tests (tests/test_speaker_sim.py, no torch, project venv): pair construction determinism, centroid top-k, z-norm, EER threshold on synthetic score distributions,
verdict logic, cache key. Inject the embedder as a function.

## Acceptance (agent/reports/iv2-speaker-sim.md <= 25 lines)
1. venv `pytest -q tests` rc 0. 2. gate_env created, `thirdparty/gate_env/bin/python -c "import speechbrain"` rc 0.
3. If GPU/CPU time allows (CPU is fine, ~15 min): `thirdparty/gate_env/bin/python -m pipeline.speaker_sim calibrate` rc 0 with EER printed.
