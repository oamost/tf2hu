#!/bin/bash
# Keeps run/to_rvc.sh alive: restarts it when it dies (every step is resumable via state/to_rvc/*.done), one instance only.
#   setsid nohup bash run/to_rvc_supervisor.sh > /tmp/to_rvc.log 2>&1 &
cd "$(dirname "$0")/.." || exit 1
MK="${TF2HU_DATA:-/data/project/tf2hu}/state/to_rvc"; mkdir -p "$MK"
exec 9>"$MK/supervisor.lock"
flock -n 9 || { echo "supervisor already running"; exit 0; }
n=0
while [ ! -e "$MK/FINISHED" ] && [ "$n" -lt 8 ]; do
  n=$((n + 1)); echo "[$(date -Is)] supervisor: start $n/8"
  bash run/to_rvc.sh
  echo "[$(date -Is)] supervisor: to_rvc.sh exited rc=$?"
  [ -e "$MK/FINISHED" ] || sleep 120
done
echo "[$(date -Is)] supervisor: end (FINISHED=$([ -e "$MK/FINISHED" ] && echo yes || echo no))"
