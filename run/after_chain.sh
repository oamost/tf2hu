#!/bin/bash
# Waits for run/gpu_chain.sh to finish, then the GPU pre-scan (duplicated / English) and the dashboard refresh.
# The bulk regeneration (run/bulk_regen.sh) starts after the line review is applied (LLM step).  Log: /tmp/after_chain.log
set -u
DATA=/data/project/tf2hu; T=$DATA/thirdparty; cd /project/tf2hu
until grep -q "chain finished" /tmp/gpu_chain.log 2>/dev/null; do
  [ -n "$(ls $DATA/state/gpu_chain/*.failed 2>/dev/null)" ] && { echo "gpu_chain failed: stop"; exit 1; }
  sleep 60
done
echo "[$(date '+%F %T')] START asr_prescan"
nice -n 15 $T/rvc_env/bin/python -m run.asr_prescan || exit 1
$T/venv/bin/python -m run.word_flags && $T/venv/bin/python -m run.review_ready
echo "[$(date '+%F %T')] after_chain finished"
