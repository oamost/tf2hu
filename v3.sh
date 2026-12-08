#!/bin/bash
# Pipeline v3 autopilot: ./v3.sh start|status|pause|resume   (log /tmp/v3_autopilot.log, state state/v3/autopilot.json)
cd "$(dirname "$0")" || exit 1
case "${1:-status}" in
  start|status|pause|resume|variants) exec /data/project/tf2hu/thirdparty/venv/bin/python -m run.v3_main "$1" ;;
  *) echo "usage: ./v3.sh start|status|pause|resume"; exit 2 ;;
esac
