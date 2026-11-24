# Task v1-voice-isolator: voice isolator adapter (README V.1)

Notes file: agent/notes/v1-voice-isolator.md (max 40 lines, not committed). Repo /project/tf2hu, python venv `/data/project/tf2hu/thirdparty/venv/bin/python`.
Commit, do NOT push. Use context7/serena/searxng MCPs. Code/comments/commits in English. Everything downloaded goes under /data/project/tf2hu/thirdparty (never the repo).

## Facts
- Model: `inworld/voice-isolator` (Apache-2.0), weights already at `thirdparty/voice-isolator/denoiser.safetensors` (declared in `run/bootstrap.py`).
- Code is the pip package `inworld-voice-isolation` (GitHub inworld-ai/voice-isolator, README: `from inworld import voice_isolation;
  VoiceIsolator("inworld/voice-isolator"); isolate(wav, sr)`; offline model, 8 s chunks with 2 s overlap; 48 kHz mono float).
  Read the package README/AGENTS.md first. It normally downloads weights from the hub: make it use the local file (find how: model path arg or HF cache layout
  populated by copying/symlinking; do NOT re-download the 256 MB if avoidable, but verify SHA-256 against bootstrap).
- Install into a NEW venv `thirdparty/isolator_env` (python 3.12 via `uv venv`, see `run/rvc_env.py` for how the RVC env was created, uv cache under thirdparty/uv-cache).
  Do not touch `thirdparty/venv` or `thirdparty/rvc_env`. GPU is an RTX 3090-class card (sm_86, CUDA driver 13); pick a torch wheel that works (cu126/cu128 is fine);
  GPU may be shared (other jobs use up to ~19 GB): the isolator must fit in < 4 GB VRAM (chunk size flag) and support `--device cpu`.

## Goal
`pipeline/voice_isolator.py`: `isolate_file(src, dst, *, device="cuda")` plus CLI `python -m pipeline.voice_isolator --speaker S [--src-root paths.CONVERTED]
[--dst-root paths.FINAL] [--limit N] [--device cuda|cpu]` that processes `<src-root>/<speaker>/**/*.wav` to `<dst-root>/<speaker>/<same relative path>`, 48 kHz mono
(float32 or s16: keep s16 PCM output), resumable (skip existing dst newer than src), atomic writes, one JSON/TSV line per clip in
`paths.STATE/isolator/<speaker>.tsv` (`path src_rms_db dst_rms_db src_peak dst_peak removed_rms_db seconds`). The CLI must run under the isolator_env python
(`python -m` from repo root; add `sys.path` of the repo root via `-m`). Also `run/isolator_env.py`-style setup script (idempotent, pinned versions in
`requirements-isolator.txt`) so the env can be rebuilt.
No loudness changes, no trimming (mastering is a later task).

## Tests (tests/test_voice_isolator.py, runnable with the project venv, no torch needed): resume logic, path mapping, stats row format, atomic write,
with an injectable `process(wav, sr)` function. Plus one real smoke test marked `@pytest.mark.skipif` when the env is missing.

## Acceptance (agent/reports/v1-voice-isolator.md <= 25 lines: exact commands, rc, tails)
1. project-venv `pytest -q tests` rc 0.
2. `thirdparty/isolator_env/bin/python -m pipeline.voice_isolator --speaker heavy --src-root /data/project/tf2hu/tts --dst-root /data/project/tf2hu/tts/_isolated_test --limit 3`
   rc 0 on the 3 wavs in `/data/project/tf2hu/tts/heavy/` (prototype pilot clips); print peak VRAM (use torch.cuda.max_memory_allocated) and seconds per clip.
   Do not leave `_isolated_test` behind after reporting.
