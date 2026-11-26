#!/bin/bash
# Continue the Drama 3 retake rounds after a pause (the chain was stopped in round 3 by the owner, 2026-11-26 ~11:40).
# 1. restore the clips whose retake was cut off, 2. verify the clips that were already retaken in round 3 but not yet verified
# (lists in state/pause/round3_done_<speaker>.txt), 3. continue fix_loop at round 3 WITHOUT retaking those again.
# Needs the GPU (Whisper, then Drama 3 ~21 GB).  Background priority so the desktop stays responsive.
cd "$(dirname "$0")/.." || exit 1
PY=/data/project/tf2hu/thirdparty/venv/bin/python
RVC_PY=/data/project/tf2hu/thirdparty/rvc_env/bin/python
STATE=/data/project/tf2hu/state
echo "[$(date -Is)] resume_repairs: restore"
$PY -m run.restore_missing --all
echo "[$(date -Is)] resume_repairs: verify the round-3 retakes made before the pause"
for f in "$STATE"/pause/round3_done_*.txt; do
  s=$(basename "$f" .txt); s=${s#round3_done_}
  [ -s "$f" ] && nice -n 15 $RVC_PY -m run.tts_verify --speaker "$s" --max-attempts 99 --batch-size 8 --only-ids "$f" 2>&1 | grep -E '^speaker=|swapped'
done
echo "[$(date -Is)] resume_repairs: Drama 3 retake rounds ${ROUND_START:-3}..${ROUNDS:-5}"
RESUME_DONE_ROUND="${ROUND_START:-3}" SKIP_PRON=1 SKIP_F5=1 ROUND_START="${ROUND_START:-3}" ROUNDS="${ROUNDS:-5}" nice -n 15 bash run/fix_loop.sh
echo "[$(date -Is)] resume_repairs: done"
