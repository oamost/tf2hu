# v1-voice-isolator report (README V.1)
Files: pipeline/voice_isolator.py, tests/test_voice_isolator.py, run/isolator_env.py, requirements-isolator.txt (bootstrap.py untouched: weights were already declared).
Env: `python -m run.isolator_env` -> thirdparty/isolator_env (py3.12, torch 2.9.1+cu128, inworld-voice-isolation 1.0.0), rc 0; `--verify` rc 0.
Weights: local denoiser.safetensors passed as model path (no download); size+SHA-256 checked against run/bootstrap.py before loading.
1. `/data/project/tf2hu/thirdparty/venv/bin/python -m pytest -q tests` -> `190 passed in 28.46s`, rc 0 (10 new tests, incl. CPU smoke test).
2. `nice -n 10 isolator_env/bin/python -m pipeline.voice_isolator --speaker heavy --src-root /data/project/tf2hu/tts --dst-root /data/project/tf2hu/tts/_isolated_test --state-root /tmp/iso_state --limit 3 --device cpu --threads 4`
   rc 0, `speaker=heavy total=1139 done=3 skipped=0 failed=0 s_per_clip=14.30` (CPU, 4 threads; 8.7-23.7 s per clip of ~1-4 s speech incl. warm-up).
   Output 48000 Hz, 1 ch, PCM_16. Stats TSV (header path src_rms_db dst_rms_db src_peak dst_peak removed_rms_db seconds), e.g.
   `compmode/cm_heavy_gamewon_02.wav -19.07 -19.08 0.92736 0.91256 -51.88 10.53`; removed energy is -52..-77 dB (clean TTS: almost nothing removed).
   `_isolated_test` and /tmp/iso_state deleted afterwards.
NOT done: peak VRAM / cuda speed not measured (GPU busy with TTS, owner constraint). The cuda path prints `peak_vram_mb` via torch.cuda.max_memory_allocated;
re-run step 2 without `--device cpu` once the GPU is free. `--chunk-seconds/--overlap-seconds` (default 8/2) lower the VRAM if needed.
Notes: `_*` and `.*` path parts are skipped (`_takes/` stale TTS takes). Resume = dst non-empty and mtime >= src. Failed clips are logged, counted, rc 1 at the end.
Added CLI flags beyond spec: --state-root (default paths.STATE), --threads (default 4), --chunk-seconds, --overlap-seconds.
Run the CLI with `python -m` from the repo root (no `-I`).
