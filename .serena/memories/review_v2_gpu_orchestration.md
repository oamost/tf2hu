# Review v2 GPU orchestration (2026-11-30)
- Chain: run/gpu_chain.sh -> run/after_chain.sh -> run/finish_all.sh (-> run/bulk_regen.sh); each waits for the previous
  log line ("chain finished", "after_chain finished"); markers in state/gpu_chain/ and state/bulk_regen/. Never edit a
  running bash script; Python modules may change between steps (each step is a new process).
- RVC pitch: pyin reads gravelly originals an octave high; use run/pitch_plan.py (RMVPE, RVC's own extractor).
- Clips the bulk regeneration redoes are skipped by rvc_batch/voice_isolator via state/gpu_chain/skip_ids.txt|skip_rel.txt
  (only for default roots); preview_master --src final falls back to converted/ for clips without isolator output.
- Bulk regeneration = apply_review.sh with APPLY_BULK_FILE (ids, action drama3), so all fix machinery (3 candidates,
  candidates step, dashboard A/B/C) is reused.
