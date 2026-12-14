#!/bin/bash
# One-click start / stop of the review dashboard (ASP.NET Core MVC + SQLite).
#   ./review.sh            toggle: starts the server if it is stopped (and opens the browser), stops it if it runs
#   ./review.sh start | stop | restart | status | build
# Server: http://127.0.0.1:8765/   verdicts: $TF2HU_DATA/state/review/review.db (SQLite)
# The pipeline is not touched: the server only reads the audio and writes its own database.
cd "$(dirname "$0")" || exit 1
set -o pipefail   # a failed dotnet build must not be masked by the "| tail" below
ROOT="$(pwd)"
DATA="${TF2HU_DATA:-/data/project/tf2hu}"
RUN="$DATA/state/review"; PIDFILE="$RUN/server.pid"; LOG="$RUN/server.log"
ART="$DATA/dotnet-artifacts"            # build output stays out of the repository
PORT="${TF2HU_DASHBOARD_PORT:-8765}"; URL="http://127.0.0.1:$PORT"
export TF2HU_DATA="$DATA" TF2HU_ROOT="$ROOT" TF2HU_DASHBOARD_URL="$URL" DOTNET_CLI_TELEMETRY_OPTOUT=1 DOTNET_NOLOGO=1
mkdir -p "$RUN" "$ART"

is_running() { [ -s "$PIDFILE" ] && kill -0 "$(cat "$PIDFILE")" 2>/dev/null; }

do_build() { dotnet build "$ROOT/dashboard/Dashboard.csproj" --artifacts-path "$ART" -c Release -v q 2>&1 | tail -3; }

do_start() {
  if is_running; then echo "already running (pid $(cat "$PIDFILE")): $URL"; return 0; fi
  dll="$ART/bin/Dashboard/release/Tf2huDashboard.dll"
  if [ ! -f "$dll" ] || [ -n "$(find "$ROOT/dashboard" -name '*.cs' -newer "$dll" -print -quit)" ]; then
    echo "building..."
    do_build || return 1    # never start a stale binary after a failed build
    [ -f "$dll" ] || { echo "build failed (see above)"; return 1; }
  fi
  PYV="$DATA/thirdparty/venv/bin/python"   # the original audio path (game install) shown in the dashboard
  [ -x "$PYV" ] && export TF2HU_GAME_VPK="$(cd "$ROOT" && "$PYV" -c 'from common import paths; print(paths.game_root() / paths.VO_VPK)' 2>/dev/null)"
  setsid nohup dotnet "$dll" > "$LOG" 2>&1 &
  echo $! > "$PIDFILE"
  for _ in $(seq 1 40); do
    curl -fs "$URL/health" >/dev/null 2>&1 && { echo "started (pid $(cat "$PIDFILE")): $URL"; return 0; }
    is_running || break
    sleep 0.5
  done
  echo "the server did not come up; last log lines:"; tail -8 "$LOG"; rm -f "$PIDFILE"; return 1
}

do_stop() {
  if ! is_running; then echo "not running"; rm -f "$PIDFILE"; return 0; fi
  pid="$(cat "$PIDFILE")"; kill "$pid"
  for _ in $(seq 1 20); do kill -0 "$pid" 2>/dev/null || break; sleep 0.25; done
  kill -0 "$pid" 2>/dev/null && kill -9 "$pid"
  rm -f "$PIDFILE"; echo "stopped"
}

case "${1:-toggle}" in
  start)   do_start && { command -v xdg-open >/dev/null && [ -n "$DISPLAY$WAYLAND_DISPLAY" ] && xdg-open "$URL" >/dev/null 2>&1 & } ;;
  stop)    do_stop ;;
  restart) do_stop; do_start ;;
  status)  if is_running; then echo "running (pid $(cat "$PIDFILE")): $URL"; else echo "stopped"; fi ;;
  build)   do_build ;;
  toggle)  if is_running; then do_stop; else do_start && { command -v xdg-open >/dev/null && [ -n "$DISPLAY$WAYLAND_DISPLAY" ] && xdg-open "$URL" >/dev/null 2>&1 & }; fi ;;
  *) echo "usage: $0 [start|stop|restart|status|build]"; exit 2 ;;
esac
