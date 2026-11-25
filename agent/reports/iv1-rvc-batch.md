# Report iv1-rvc-batch: batch RVC conversion per speaker (IV.1/IV.2)

New: `pipeline/rvc_batch.py` (CLI `python -m pipeline.rvc_batch --speaker S [--limit N]
[--params JSON] [--out-root DIR] [--lines TSV] [--chunk-size 200] [--dry-run]`) and
`tests/test_rvc_batch.py` (19 tests, fakes only: no GPU, no RVC model).
Rows: speech/tts -> `tts/<speaker>/<rel>.wav`, nonspeech/rvc_only -> `input/<path>`,
copy rows untouched, missing sources counted. Output `converted/<speaker>/<rel>.wav`
= 48 kHz mono s16 (downmix + linear resample), atomic replace. One RVC CLI call per
chunk (<= 200 clips sorted by id, symlinks staged under `tmp/rvc_batch_staging/`), so
the model loads once per chunk. Resume: skip only when the output exists and the
sidecar `state/rvc_batch/<speaker>.tsv` row (`id source_path source_sha256 out_path
params_hash seconds`) matches the source sha256 and params hash. Params: official
defaults (rmvpe, 0.75, 0.33, rms 0.25, resample 0, pitch 0, base seed 0) merged with
`state/rvc_params/<speaker>.json`; filter_radius fixed at 3. Chunk seed =
`rvc_seed.derive_line_seed(<first id of chunk>, base seed)`: the same chunk
composition reproduces the same audio (documented in the module docstring).

## Acceptance

1. `cd /project/tf2hu && /data/project/tf2hu/thirdparty/venv/bin/python -m pytest -q tests`
   rc **0**; tail: `103 passed in 2.52s`
2. `/data/project/tf2hu/thirdparty/venv/bin/python -m pipeline.rvc_batch --speaker heavy --dry-run`
   rc **0**; `speaker=heavy rows=12728 selected=1171 pending=1171 skipped=0 missing=240
   chunks=6 params_hash=09e39720e8467cb8 dry_run=1`
3. **GPU busy, real run not done**: `nvidia-smi --query-gpu=memory.used,memory.total --format=csv,noheader` -> `17090 MiB, 24564 MiB` (running TTS), over the 8000 MiB limit.
