#!/bin/bash
# Waits for run/after_chain.sh (GPU chain + pre-scan), then the bulk regeneration (run/bulk_regen.sh: line-review
# changes + F5 replacement + pre-scan hits, 3 candidates each through the pipeline, new pack, install, measurements).
# Log: /tmp/finish_all.log
set -u
cd /project/tf2hu
until grep -q "after_chain finished" /tmp/after_chain.log 2>/dev/null; do
  grep -q "failed: stop" /tmp/after_chain.log 2>/dev/null && { echo "after_chain failed: stop"; exit 1; }
  sleep 120
done
echo "[$(date '+%F %T')] START bulk_regen"
bash run/bulk_regen.sh >> /tmp/bulk_regen.log 2>&1 && echo "[$(date '+%F %T')] ALL DONE" || echo "[$(date '+%F %T')] bulk_regen FAILED (see /tmp/bulk_regen.log)"
