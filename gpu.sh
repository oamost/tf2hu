#!/bin/bash
# The review-v2 GPU queue (run/gpu_queue.sh): ./gpu.sh status | pause | resume
#   pause   stops every GPU job cleanly (e.g. to play); nothing is lost, the interrupted step resumes later
#   resume  starts / continues the queue in the background (log /tmp/gpu_queue.log)
#   status  where the queue is and whether it is healthy
cd "$(dirname "$0")" || exit 1
case "${1:-status}" in
  status|pause|resume) exec /data/project/tf2hu/thirdparty/venv/bin/python -m run.gpu_queue "${1:-status}" ;;
  *) echo "usage: ./gpu.sh status|pause|resume"; exit 2 ;;
esac
