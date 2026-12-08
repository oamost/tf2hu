#!/bin/bash
# Pipeline v3 (NO autostart: it runs only after an explicit start, given by the agent on the owner's order).
#   ./v3.sh start [--stop-qwen]   start or continue (refuses while another program holds the GPU)
#   ./v3.sh pause                 stop at once (GPU jobs included); the current batch continues on the next start
#   ./v3.sh resume                same as start
#   ./v3.sh status                running? armed? stage, batches ready, halt reason
# log /tmp/v3_autopilot.log, state state/v3/autopilot.json
cd "$(dirname "$0")" || exit 1
case "${1:-status}" in
  start|resume|pause|status|variants) exec /data/project/tf2hu/thirdparty/venv/bin/python -m run.v3_main "$@" ;;
  *) echo "usage: ./v3.sh start [--stop-qwen] | pause | resume | status"; exit 2 ;;
esac
