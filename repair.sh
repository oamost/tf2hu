#!/bin/bash
# Repair round R1 (NO autostart: runs only after an explicit start, given by the agent on the owner's order).
#   ./repair.sh start [--stop-qwen] [--after-v3]   start or continue; --after-v3 queues it behind the v3 pipeline loop
#   ./repair.sh pause                               stop at once (GPU jobs included); the batch continues on the next start
#   ./repair.sh resume                              same as start
#   ./repair.sh status                              running? armed? stage, batches ready, halt reason
#   ./repair.sh plan                                how many batches/takes the authored files give (no side effects)
#   ./repair.sh rollback [--ids ID ...]             restore the old dashboard entries / rejects / verdicts (finals are never touched)
# log /tmp/repair_autopilot.log, state $STATE/repair/r1/autopilot.json, data root $DATA/v3r1
cd "$(dirname "$0")" || exit 1
case "${1:-status}" in
  start|resume|pause|status|plan|rollback) exec /data/project/tf2hu/thirdparty/venv/bin/python -m run.repair_main "$@" ;;
  *) echo "usage: ./repair.sh start [--stop-qwen] [--after-v3] | pause | resume | status | plan | rollback [--ids ID ...]"; exit 2 ;;
esac
