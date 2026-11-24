#!/bin/sh
# Train the RVC model of every speaker (README II.2/II.3). Detached-friendly: run with
#   setsid nohup sh run/rvc_all.sh > /tmp/rvc_all.log 2>&1 &
# Quality settings: ~15000 steps per speaker (epochs derived per speaker, 40..500), batch 10,
# dataset cached on the GPU, two speakers at once (about 22.7 GB VRAM on the 24 GB card; batch 12 OOMs).
#   RESUME=1  continue an interrupted run: no --fresh (RVC resumes from the last G_/D_ checkpoint,
#             written every 20 epochs) and no --force (finished speakers are skipped).
#   default   start from scratch: --fresh --force (retrains even finished speakers!).
# Extra arguments are the speaker slugs; default is the full list (big speakers first).
cd "$(dirname "$0")/.." || exit 1
export PYTORCH_CUDA_ALLOC_CONF=expandable_segments:True
PY=/data/project/tf2hu/thirdparty/venv/bin/python
RVC_PY=/data/project/tf2hu/thirdparty/rvc_env/bin/python
if [ "${RESUME:-0}" = 1 ]; then FRESH=""; FORCE=""; else FRESH="--fresh"; FORCE="--force"; fi
CMD="$RVC_PY -m run.rvc_step --speaker {speaker} --dataset {dataset} --output {output} --target-steps 15000 --min-epochs 40 --max-epochs 500 --save-every 20 --batch 10 --cache-gpu 1 --nproc 4 $FRESH"
SPEAKERS="${*:-heavy scout soldier merasmus administrator demoman sniper spy engineer medic pauling wheatley blutarch redmond bombinomicon pyro mann_brothers}"
# shellcheck disable=SC2086
exec $PY -m run.rvc_train $SPEAKERS --dataset-root /data/project/tf2hu/rvc/dataset --command "$CMD" --workers 2 --session rvc-b10 $FORCE
