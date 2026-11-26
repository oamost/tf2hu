#!/bin/bash
# Continue the Drama 3 retake rounds after a pause (owner pauses: 2026-11-26 ~11:40 in round 3, ~17:30 in round 4).
# 1. restore the clips whose retake was cut off, 2. verify the clips already retaken in the paused round but not yet verified
# (lists in state/pause/round<N>_done_<speaker>.txt), 3. continue fix_loop at round N WITHOUT retaking those again.
# Owner decision 2026-11-26 (final): all 5 rounds are run (ROUNDS=5): the paused round 4 is finished, then round 5 runs normally;
# fix_loop then does its final pass (pron_check + one F5 pass).  ROUNDS=4 would stop after round 4.
# Needs the GPU (Whisper, then Drama 3 ~21 GB).  Background priority so the desktop stays responsive.
cd "$(dirname "$0")/.." || exit 1
PY=/data/project/tf2hu/thirdparty/venv/bin/python
RVC_PY=/data/project/tf2hu/thirdparty/rvc_env/bin/python
STATE=/data/project/tf2hu/state
R="${ROUND_START:-4}"
echo "[$(date -Is)] resume_repairs: restore"
$PY -m run.restore_missing --all
echo "[$(date -Is)] resume_repairs: verify the round-$R retakes made before the pause"
for f in "$STATE"/pause/round${R}_done_*.txt; do
  [ -s "$f" ] || continue
  s=$(basename "$f" .txt); s=${s#round${R}_done_}
  nice -n 15 $RVC_PY -m run.tts_verify --speaker "$s" --max-attempts 99 --batch-size 8 --only-ids "$f" 2>&1 | grep -E '^speaker=|swapped'
done
echo "[$(date -Is)] resume_repairs: Drama 3 retake rounds $R..${ROUNDS:-5}"
RESUME_DONE_ROUND="$R" SKIP_PRON=1 SKIP_F5=1 ROUND_START="$R" ROUNDS="${ROUNDS:-5}" nice -n 15 bash run/fix_loop.sh
echo "[$(date -Is)] resume_repairs: done"
