#!/bin/bash
# Pipeline v3 watchdog (run every 5 minutes by an opencode shell automation; no model involved).
# - not armed (owner paused, or all done, or a halt): does nothing
# - loop dead while armed: restarts it (./v3.sh start --stop-qwen); batches resume from their markers
# - loop alive but no file written under v3/ for STALL_MIN minutes: pauses and restarts it
# - more than 4 restarts in 3 hours: gives up (state/v3/WATCHDOG_STOP + ALERT) so a broken run is not restarted forever
# Log: state/v3/watchdog.log.  WATCHDOG_DRY=1 only prints what it would do.
# Paths/commands are overridable for tests (defaults are the real ones):
#   WATCHDOG_MK (state dir), WATCHDOG_V3 (file-activity dir), WATCHDOG_ROOT (cd target, holds ./v3.sh),
#   WATCHDOG_PGREP (loop detector command), WATCHDOG_SLEEP_SCALE (multiplies the pauses; 0 in tests).
MK=${WATCHDOG_MK:-/data/project/tf2hu/state/v3}
V3DIR=${WATCHDOG_V3:-/data/project/tf2hu/v3}
ROOT=${WATCHDOG_ROOT:-/project/tf2hu}
PGREP=${WATCHDOG_PGREP:-pgrep}
SLEEP_SCALE=${WATCHDOG_SLEEP_SCALE:-1}
LOG=$MK/watchdog.log
STALL_MIN=${STALL_MIN:-40}
cd "$ROOT" || exit 1
log() { echo "$(date '+%F %T') $*" >> "$LOG"; }
[ -f "$MK/ARMED" ] || exit 0
[ -f "$MK/WATCHDOG_STOP" ] && exit 0

restarts_ok() {
  touch "$MK/watchdog_restarts"
  local n; n=$(awk -v t=$(( $(date +%s) - 10800 )) '$1>t' "$MK/watchdog_restarts" | wc -l)
  [ "$n" -lt 4 ]
}

act() {   # act <reason> <pause first: 0|1>
  local reason="$1" pause="$2"
  if ! restarts_ok; then
    log "GIVING UP: more than 4 restarts in 3 h ($reason)"
    echo "watchdog gave up at $(date '+%F %T'): $reason" > "$MK/ALERT"
    touch "$MK/WATCHDOG_STOP"
    return
  fi
  if [ -n "$WATCHDOG_DRY" ]; then echo "DRY: would restart ($reason, pause=$pause)"; return; fi
  date +%s >> "$MK/watchdog_restarts"
  log "restart: $reason"
  [ "$pause" = 1 ] && { ./v3.sh pause >> "$LOG" 2>&1; sleep $((10 * SLEEP_SCALE)); }
  ./v3.sh start --stop-qwen >> "$LOG" 2>&1
  sleep $((20 * SLEEP_SCALE))
  $PGREP -f "python -m run.v3_main run" > /dev/null && log "restart ok" || log "restart FAILED (loop not running)"
}

if ! $PGREP -f "python -m run.v3_main run" > /dev/null; then
  act "loop dead while armed" 0
elif ! find "$V3DIR" -type f -mmin "-$STALL_MIN" -print -quit 2> /dev/null | grep -q .; then
  act "no file written for $STALL_MIN min" 1
fi
exit 0
