#!/bin/bash
# Apply the owner's dashboard review for one speaker, end to end (see run/apply_review.py).  Resumable: finished candidate runs are skipped.
#   setsid nohup bash run/apply_review.sh heavy > /tmp/apply_review_heavy.log 2>&1 &
# GPU: Drama 3 needs ~21 GB alone, Whisper ~6 GB, RVC <= 11 GB, F5 ~1.4 GB: the RVC chain must be paused first.
cd "$(dirname "$0")/.." || exit 1
S="${1:?usage: apply_review.sh <speaker> [round]}"
R="${2:-1}"
T=/data/project/tf2hu/thirdparty
export PYTORCH_CUDA_ALLOC_CONF=expandable_segments:True
say() { echo "[$(date -Is)] apply_review $S: $*"; }
step() { # step <interpreter> <name>
  say "$2"; nice -n 15 "$1" -m run.apply_review "$2" --speaker "$S" --round "$R" || { say "$2 FAILED rc=$?"; exit 1; }
}
step "$T/venv/bin/python" choose
step "$T/venv/bin/python" plan
step "$T/venv/bin/python" reword
step "$T/venv/bin/python" retext
step "$T/venv/bin/python" keep
step "$T/venv/bin/python" revert-keep
step "$T/venv/bin/python" drama3
step "$T/rvc_env/bin/python" select
step "$T/venv/bin/python" rvc
step "$T/venv/bin/python" candidates
step "$T/venv/bin/python" record
say "done"
