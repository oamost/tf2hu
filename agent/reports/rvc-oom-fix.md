# rvc-oom-fix

**Root cause.** The RVC CLI runs with its per-input-shape CUDA Graph cache ON. `infer/cli.py:create_config` imports
`configs/config.py:134`, which calls `configure_cuda_graph()` and (with no explicit env value) probes and exports
`RVC_CUDA_GRAPH=1` — unlike `webui.py:17-18`, which forces `0` (eager default). Every `run_cuda_graph` call
(`infer/hubert.py:93,104,117,127`, `infer/rmvpe.py:556,572`, `infer/vc/pipeline.py:222,235`) then captures a graph keyed by the
input signature (`tools/cuda_graph.py:158-185`), so each new clip length adds a graph whose static tensors and private pool stay
alive: 8 entries, ~19 GiB of private pools, OOM at 21 GiB. Log: administrator 2 clips -> peak 5299 MiB, same speaker 30 clips in
one chunk -> 24043 MiB, `chunk=1/1 failed` (log 26738-26739). Not fragmentation: `PYTORCH_CUDA_ALLOC_CONF=expandable_segments:True`
is already exported (run/gpu_queue.sh:31).

**Change.** `pipeline/rvc_convert.py:90-99`: `build_rvc_env` forces `RVC_CUDA_GRAPH=0`, so the RVC child process (both
`convert_batch` and `rvc_batch.rvc_cli_converter`) runs eager, keeps no graph pools and hits the existing `empty_cache()` paths.
`run/v3_steps.py:171` comment corrected; new `tests/test_rvc_convert.py` (4 tests) pins the contract. `-m pytest -q tests`: 654 passed.

**NOT verified (no GPU allowed):** post-change peak VRAM of a 96-clip `--jobs` call, the wall-clock cost of eager, and
byte-identical audio vs a graph run. CPU check only: `RVC_CUDA_GRAPH=0` short-circuits `configure_cuda_graph` -> no probe, no GPU memory.
