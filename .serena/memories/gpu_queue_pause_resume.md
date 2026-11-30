tf2hu review-v2 GPU queue (2026-12-01)
- One resumable job: run/gpu_queue.sh; control only via ./gpu.sh status|pause|resume (run/gpu_queue.py). Never start bulk_regen*.sh / after_bulk*.sh / extra_variants.sh again (superseded).
- Pause = PAUSED flag + SIGTERM/SIGKILL of the queue's process group + kill our leftover GPU pids + run.restore_missing --all + test-load newest RVC checkpoints. Tested live in the Drama 3 phase (4 s, GPU free).
- Gotchas: rvc_all.sh without RESUME=1 passes --fresh/--force -> a resumed training fails ("refusing --fresh") or retrains; queue uses RESUME=1. Clip-id lists must be frozen (bulk_regen.sh recomputed them from changed_ids.txt on every start). A killed tts_batch retake leaves clips WITHOUT a final file until restore_missing runs.
- No game packs any more (owner): dashboard "hu" plays out/preview/src_current WAVs; the queue masters to src_v11.
- Watchdog: automation polls /api/pipeline (queue.health) every 30 min and wakes the LLM on failed/stalled/dead.
