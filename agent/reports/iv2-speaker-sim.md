# Report iv2-speaker-sim (finished by the parent after the free model hit its limit)
Code: `pipeline/speaker_sim.py` (calibrate/score, ECAPA-TDNN `speechbrain/spkrec-ecapa-voxceleb` rev 0f99f2d, 16 kHz, 192-d), `requirements-gate.txt`,
env `thirdparty/gate_env` (speechbrain 1.1.2, torch 2.9.1+cu128), model declared in `run/bootstrap.py` (`speaker_sim_ecapa`, sha256 pinned). Tests `tests/test_speaker_sim.py`.
Verified by the parent: `python -m pytest -q tests` rc 0 (123 passed); `python -m run.bootstrap --check` rc 0 (ok true, no mismatch);
`state/rvc_gate/calibration.json` exists: EER 0.2286, threshold_z 0.4659, 17 per-speaker cohorts + centroids.
Pilot sanity (5 raw Heavy TTS clips, before RVC): mean cos 0.472, mean z 2.66 (well above the threshold).
FINDING: an EER of 22.9 % between the 17 characters on short expressive game clips is poor (VoxCeleb-grade EER is ~1 %); a hard per-clip pass/fail on similarity would
be noisy. Use similarity as a per-speaker AVERAGE gate (mean z of a speaker's converted clips vs. the threshold and vs. the same speaker's raw TTS clips) and flag only strongly
low single clips (for example z below the 5th percentile of the real same-speaker scores), not every clip under the EER point. Decision for iv3.
Not done / open: nothing from the spec; no separate CLI smoke on converted clips (none exist yet).
