#!/bin/bash
# Review-v2 GPU queue after bulk round 1 (replaces after_bulk.sh):
#  1. train separate HUMAN and ROBOT RVC models of the 9 mercenaries (the old sets mixed in 25-50 % robot clips)
#  2. robot model pitch (run.robot_params)
#  3. round 2 (full tag review changes, waits for state/review/emotion/FULL_REVIEW_DONE) - converts with the new models
#  4. +2 variants for every other clip - new models
#  5. re-convert everything with the new models: main converted (all clips), isolator, every bulk-1 candidate
#  6. pitch check of the new models, pack + install + measurements + readiness
# Markers: state/after_bulk2/<step>.done ; log /tmp/after_bulk2.log
set -u
ROOT=/project/tf2hu; DATA=/data/project/tf2hu; T=$DATA/thirdparty; M=$DATA/state/after_bulk2; mkdir -p "$M"; cd "$ROOT"
export PYTORCH_CUDA_ALLOC_CONF=expandable_segments:True
say() { echo "[$(date '+%F %T')] $*"; }
step() { local n=$1; shift; [ -f "$M/$n.done" ] && { say "skip $n"; return 0; }; say "START $n"
  if "$@"; then date > "$M/$n.done"; say "DONE $n"; else say "FAILED $n"; exit 1; fi; }
MERCS="heavy scout soldier demoman sniper spy engineer medic pyro"
until grep -q "bulk regeneration + pack .* done" /tmp/bulk_regen.log 2>/dev/null && ! pgrep -f "[b]ulk_regen.sh" >/dev/null; do sleep 120; done
say "bulk round 1 finished"
TRAIN=""; for S in $MERCS; do TRAIN="$TRAIN ${S}_human ${S}_robot"; done
step train bash -c "sh run/rvc_all.sh $TRAIN >> /tmp/rvc_train_v2.log 2>&1"
step robot_params $T/rvc_env/bin/python -m run.robot_params
until [ -f $DATA/state/review/emotion/FULL_REVIEW_DONE ]; do sleep 300; done
step round2 bash -c "bash run/bulk_regen2.sh >> /tmp/bulk_regen2.log 2>&1"
step extra bash -c "bash run/extra_variants.sh >> /tmp/extra_variants.log 2>&1"
step unskip bash -c "rm -f $DATA/state/gpu_chain/skip_ids.txt $DATA/state/gpu_chain/skip_rel.txt"
for S in $MERCS; do
  step "rvc_$S" bash -c "nice -n 15 $T/rvc_env/bin/python -m pipeline.rvc_batch --speaker $S || nice -n 15 $T/rvc_env/bin/python -m pipeline.rvc_batch --speaker $S --chunk-size 2"
  step "iso_$S" bash -c "nice -n 15 $T/isolator_env/bin/python -m pipeline.voice_isolator --speaker $S --device cuda"
done
step candidates bash -c "nice -n 15 $T/venv/bin/python -m run.reconvert_candidates >> /tmp/reconvert_candidates.log 2>&1"
step pitch_check bash -c "$T/rvc_env/bin/python -m run.pitch_plan --jobs 6"
V=v11_$(date +%m%d%H%M)
step pack bash -c "cd $DATA && PYTHONPATH=$ROOT nice -n 15 $T/venv/bin/python -m run.preview_master --src $DATA/final --out out/preview/src_$V --jobs 12 && touch out/preview/src_$V/FROM_FINAL \
  && awk -F'\t' 'BEGIN{OFS=\"\t\"} NR>1 && \$NF==\"copy\"{\$NF=\"tts\"} {print}' state/lines.tsv > out/preview/lines_$V.tsv \
  && PYTHONPATH=$ROOT nice -n 15 $T/venv/bin/python -m pipeline.encode_final --all --src-root out/preview/src_$V --input-root input --pack-root out/preview/pack_$V --lines out/preview/lines_$V.tsv --state out/preview/state_$V --jobs 12 \
  && PYTHONPATH=$ROOT $T/venv/bin/python -m pipeline.encode_final --check --pack-root out/preview/pack_$V --lines out/preview/lines_$V.tsv --state out/preview/state_$V \
  && mv out/preview/tf2hu_hungarian_vo out/preview/tf2hu_hungarian_vo_before_$V && mv out/preview/pack_$V out/preview/tf2hu_hungarian_vo \
  && ln -sfn src_$V out/preview/src_current && ln -sfn src_${V}_table.tsv out/preview/src_current_table.tsv"
step install bash -c "G='/game/Steam/steamapps/common/Team Fortress 2/tf/custom'; pgrep -f '[t]f_linux64' >/dev/null && exit 1; \
  [ -d \"\$G/tf2hu_hungarian_vo\" ] && mv \"\$G/tf2hu_hungarian_vo\" $DATA/out/preview/installed_backup_$V; cp -a $DATA/out/preview/tf2hu_hungarian_vo \"\$G/\""
step measure bash -c "$T/rvc_env/bin/python -m run.voice_metrics --jobs 6 && $T/rvc_env/bin/python -m run.emotion_cues --jobs 6 \
  && $T/venv/bin/python -m run.word_flags && $T/venv/bin/python -m run.tts_inputs && $T/venv/bin/python -m run.review_ready"
say "ALL DONE ($V)"
