# Task iv1-rvc-batch: batch RVC conversion per speaker (README IV.1/IV.2)

Notes file: agent/notes/iv1-rvc-batch.md (max 40 lines, not committed). Repo /project/tf2hu. Commit, do NOT push. NO GPU runs while another job holds the card
(check `nvidia-smi --query-gpu=memory.used --format=csv,noheader`: run real conversions only if < 8000 MiB; otherwise tests with fakes only).
Python: project venv `/data/project/tf2hu/thirdparty/venv/bin/python` for logic/tests; RVC itself runs under `/data/project/tf2hu/thirdparty/rvc_env/bin/python`.
Read first: `pipeline/rvc_convert.py` (params dataclass, `build_rvc_command`, metrics), `pipeline/rvc_seed.py`, `thirdparty/rvc/infer/cli.py` (it accepts a DIRECTORY as --input and loads the model once per call).
Models: `paths.RVC_MODELS/<speaker>/{model.pth,index.faiss}` (17 speakers). Defaults (RVC official): f0 rmvpe, index_rate 0.75, protect 0.33, filter_radius 3, rms_mix_rate 0.25, resample_sr 0, pitch 0.

## Goal: `pipeline/rvc_batch.py`, CLI `python -m pipeline.rvc_batch --speaker S [--limit N] [--params JSON_FILE] [--out-root DIR] [--dry-run]`
1. Inputs per speaker from `paths.STATE/lines.tsv`: (a) rows category=speech rule=tts: source = the TTS wav `paths.TTS/<speaker>/<rel>.wav` (use `run.tts_batch.output_path`);
   (b) rows category=nonspeech rule=rvc_only: source = the ORIGINAL clip `paths.INPUT/<path>` (a laugh/grunt of the same character; owner decision: convert it too).
   Rows rule=copy are not touched here. Skip rows whose source is missing (count them in the report).
2. Output: `paths.CONVERTED/<speaker>/<rel>.wav`, 48 kHz mono s16 (resample if the model output differs), atomic write, resumable (skip when output exists and a sidecar
   `state/rvc_batch/<speaker>.tsv` row has the same source sha256 + params hash). Params file per speaker optional: `state/rvc_params/<speaker>.json`
   (keys of the params dataclass + `pitch`); default = the official defaults above. Params hash goes into the sidecar.
3. Efficiency: ONE model load per speaker per run: stage the sources as symlinks in a temp dir under `paths.TMP` and call the RVC CLI once with `--input <dir>`
   (or import its functions in-process if cleaner); results mapped back by file name. Chunk into runs of <= 200 clips so a crash loses little.
4. Determinism: seed from `rvc_seed.derive_line_seed(line_id, 0)` per run chunk is not possible per clip with one call; document what is deterministic (same chunks -> same output)
   and keep chunk composition stable (sorted by id).
5. Report per run: clips converted/skipped/missing, wall time, peak VRAM (nvidia-smi sample), `state/rvc_batch/<speaker>.tsv` columns:
   `id source_path source_sha256 out_path params_hash seconds`.
6. `--dry-run` lists counts only, no GPU.

## Tests (tests/test_rvc_batch.py, no GPU): input selection (tts vs rvc_only vs copy rows), output path mapping, resume by sha256+params hash, chunking order,
params file merge with defaults, missing-source handling. Inject the converter as a function.

## Acceptance (agent/reports/iv1-rvc-batch.md <= 25 lines: exact commands, rc, tails)
1. venv `pytest -q tests` rc 0. 2. `-m pipeline.rvc_batch --speaker heavy --dry-run` rc 0.
3. If the GPU is free (< 8000 MiB used): `-m pipeline.rvc_batch --speaker heavy --limit 10` under the project venv (it must start rvc_env python itself) rc 0, 10 wavs, second run converts 0.
   Otherwise write "GPU busy, real run not done".
