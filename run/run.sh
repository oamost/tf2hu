#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
export PYTHONDONTWRITEBYTECODE=1
export PYTHONPATH="$ROOT${PYTHONPATH:+:$PYTHONPATH}"
export TMPDIR="$ROOT/thirdparty/tmp"
mkdir -p "$TMPDIR"

if [[ -x "$ROOT/thirdparty/venv/bin/python" ]]; then
    PY="$ROOT/thirdparty/venv/bin/python"
else
    PY=python3
fi

usage() {
    cat <<'EOF'
Usage: run/run.sh [--help|--preflight|--bootstrap [args...]|--plan|--plan-steps [args...]|--dry-run-steps [args...]|--execute-steps [args...]|--qwen [mode]|--dev [args...]|--status|--view|--plain|--detach -- command...|--stop]
With no arguments, run preflight, bootstrap checks, rebuild/render the workflow plan, and attach the viewer.
--dev drives the development queue (run.dev_supervisor); with no extra arguments it prints queue status.
EOF
}

if (($# == 0)); then
    python3 "$ROOT/qa/preflight.py"
    if [[ -f "$ROOT/run/bootstrap.py" ]]; then
        "$PY" "$ROOT/run/bootstrap.py" --check
        "$PY" "$ROOT/run/bootstrap.py" --discover-game
    fi
    if [[ -f "$ROOT/run/catalog_db.py" ]]; then
        "$PY" "$ROOT/run/catalog_db.py" --rebuild --plan
    fi
    "$PY" "$ROOT/run/runner_viewer.py" --view
    exit 0
fi

case "$1" in
    --help|-h)
        usage
        ;;
    --preflight)
        python3 "$ROOT/qa/preflight.py"
        ;;
    --bootstrap)
        shift
        "$PY" "$ROOT/run/bootstrap.py" "$@"
        ;;
    --plan)
        "$PY" "$ROOT/run/catalog_db.py" --rebuild --plan
        ;;
    --plan-steps|--dry-run-steps|--execute-steps)
        mode="${1#--}"
        shift
        case "$mode" in
            plan-steps) mode=plan ;;
            dry-run-steps) mode=dry-run ;;
            execute-steps) mode=execute ;;
        esac
        "$PY" -m run.step_dispatch "--$mode" "$@"
        ;;
    --qwen)
        "$PY" "$ROOT/run/bootstrap.py" --qwen "${2:-status}"
        ;;
    --dev)
        shift
        if (($# == 0)); then
            set -- --status
        fi
        "$PY" -m run.dev_supervisor "$@"
        ;;
    --status|--view|--plain|--detach|--stop)
        "$PY" "$ROOT/run/runner_viewer.py" "$@"
        ;;
    *)
        usage >&2
        exit 2
        ;;
esac
