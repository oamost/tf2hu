#!/bin/bash
# Pipeline v3 (NO autostart: it runs only after an explicit start, given by the agent on the owner's order).
#   ./v3.sh start [--stop-qwen]   start or continue (refuses while another program holds the GPU)
#   ./v3.sh pause                 stop at once (GPU jobs included); the current batch continues on the next start
#   ./v3.sh resume                same as start
#   ./v3.sh status                running? armed? stage, batches ready, halt reason
#   ./v3.sh variants              the lines with swap variants -> state/v3/swapped_lines.tsv
#   ./v3.sh fixplan show|add-fixes   the frozen plan / prepend state/v3/fixes.json
#   ./v3.sh derive                phase 3 (owner's order): derived MvM clips from the accepted takes
# log /tmp/v3_autopilot.log, state state/v3/autopilot.json
cd "$(dirname "$0")" || exit 1
case "${1:-status}" in
  start|resume|pause|status|variants|derive) exec /data/project/tf2hu/thirdparty/venv/bin/python -m run.v3_main "$@" ;;
  fixplan)
    sub="${2:-show}"
    case "$sub" in
      freeze|show|add-fixes) exec /data/project/tf2hu/thirdparty/venv/bin/python -m run.v3_main fixplan --fixplan "$sub" ;;
      *) echo "usage: ./v3.sh fixplan freeze|show|add-fixes"; exit 2 ;;
    esac ;;
  *) echo "usage: ./v3.sh start [--stop-qwen] | pause | resume | status | variants | fixplan show|add-fixes | derive"; exit 2 ;;
esac
