# HANDOFF (2026-11-30 ~06:40 CET) - read AGENTS.md, README.md, agent/STATE.md first

## Situation
Review v2. The owner reset the review (backup `state/backup_review_reset_20261130_0226/review.db`) and will only come back
at the very end to review speaker by speaker on the dashboard (`./review.sh`, http://127.0.0.1:8765). EVERY step until then
is ours (LLM), including decisions. The GPU is ours (owner, 2026-11-30). No Qwen and no DeepSeek in the master session
(owner); do the work yourself.

## What runs (chained, resumable, do NOT edit running bash scripts)
1. `run/gpu_chain.sh` (/tmp/gpu_chain.log, markers `state/gpu_chain/*.done`): RVC re-conversion of every speaker with the
   RMVPE pitch (`run/pitch_plan.py`, new values in `state/rvc_params/*.json`, `.prev` kept) -> voice isolator -> preview
   mastering from final/ (`src_v8`, per clip original LUFS + 3 dB) -> pack v8 + install -> measurements + readiness.
   `state/gpu_chain/skip_ids.txt|skip_rel.txt` = 3995 clips the bulk regeneration redoes (rvc_batch / voice_isolator skip them).
2. `run/after_chain.sh` (/tmp/after_chain.log): `run/asr_prescan.py` (duplicated sentence, English speech, both ASRs on the
   final audio) -> word_flags -> review_ready.
3. `run/finish_all.sh` (/tmp/finish_all.log) -> `run/bulk_regen.sh` (/tmp/bulk_regen.log, markers `state/bulk_regen/`):
   ids = line-review changes (`state/review/emotion/changed_ids.txt`, 3633) + F5 takes (619) + pre-scan hits, per speaker
   `APPLY_BULK_FILE=... bash run/apply_review.sh <sp> 1` (3 Drama 3 candidates, select, rvc, `candidates` = all 3 through
   RVC -> isolator -> mastering, record) -> pack v9 + install -> measurements.
When "ALL DONE" appears in /tmp/finish_all.log: check `python -m run.review_ready` (all speakers "kész"?), then tell the owner.

## Done today (details in agent/STATE.md, agent/tasks/review-v2-plan.md)
Dashboard = v1 layout + v2 behaviour (auto-play EN -> HU / A-B-C on select, Space = next, fault chips from the v1 top faults,
played-to-end = passed, loudness meter vs the original, thinness, word flags, readiness). F5 abolished; fix rounds make 3
candidates that all go through the pipeline, the owner picks; second failure -> `reword` gate (LLM writes 3 rewordings);
"érzelemszegény" -> LLM tag variants with inline tags. Line review applied to translation/ (tags from the measured delivery
of the originals, inline tags, D3-safe wording from `state/review/d3_pronunciation.tsv`, 8024 words with P(right)).

## Owner rules to keep
Finalize a speaker only when the owner says "<speaker> kész". Tests hermetic. Small commits, push. STATE.md <= 80 lines.
