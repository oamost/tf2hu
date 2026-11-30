#!/bin/bash
# Review-v2 GPU chain (owner 2026-11-30: the GPU is ours until the review): resumable, one GPU step at a time.
#   1. per speaker: RVC re-conversion with the RMVPE-based pitch (state/rvc_params, run.pitch_plan --apply)
#   2. per speaker: voice isolator converted/ -> final/
#   3. preview mastering from final/ (per clip: original LUFS + 3 dB) -> out/preview/src_v8 (+ FROM_FINAL marker)
#   4. pack v8 (built aside, checked, atomic swap; src_current -> src_v8), install into the game (old copy -> backup)
#   5. readiness + measurements for the dashboard (pitch, voice thinness, emotion cues, word flags)
# Markers: $DATA/state/gpu_chain/<step>.done ; log: /tmp/gpu_chain.log
# Start: (setsid nohup bash run/gpu_chain.sh >> /tmp/gpu_chain.log 2>&1 &)
set -u
ROOT=/project/tf2hu
DATA=/data/project/tf2hu
T=$DATA/thirdparty
M=$DATA/state/gpu_chain
GAME="/game/Steam/steamapps/common/Team Fortress 2/tf/custom"
mkdir -p "$M"
cd "$ROOT"
export PYTORCH_CUDA_ALLOC_CONF=expandable_segments:True   # long two-voice lines OOM'd the default allocator (mann_brothers)
say() { echo "[$(date '+%F %T')] $*"; }
step() { # step <name> <command...>
  local name=$1; shift
  [ -f "$M/$name.done" ] && { say "skip $name (done)"; return 0; }
  say "START $name"
  if "$@"; then date > "$M/$name.done"; say "DONE $name"; else say "FAILED $name rc=$?"; date > "$M/$name.failed"; exit 1; fi
}
SPEAKERS=$(awk -F'\t' 'NR>1 && $NF=="tts"{print $1}' $DATA/state/lines.tsv | sort -u)

# 0. keep the v1 RVC output (hard links: instant, the batch replaces files atomically)
step backup_converted bash -c "[ -d $DATA/converted_v1 ] || cp -al $DATA/converted $DATA/converted_v1"
for S in $SPEAKERS; do
  step "rvc_$S" bash -c "nice -n 15 $T/rvc_env/bin/python -m pipeline.rvc_batch --speaker $S || nice -n 15 $T/rvc_env/bin/python -m pipeline.rvc_batch --speaker $S --chunk-size 2"
done
for S in $SPEAKERS; do
  step "iso_$S" nice -n 15 $T/isolator_env/bin/python -m pipeline.voice_isolator --speaker "$S" --device cuda
done
step master_v8 bash -c "PYTHONPATH=$ROOT nice -n 15 $T/venv/bin/python -m run.preview_master --src $DATA/final --out $DATA/out/preview/src_v8 --jobs 12 && touch $DATA/out/preview/src_v8/FROM_FINAL"
step pack_v8 bash -c "cd $DATA && awk -F'\t' 'BEGIN{OFS=\"\t\"} NR>1 && \$NF==\"copy\"{\$NF=\"tts\"} {print}' state/lines.tsv > out/preview/lines_v8.tsv \
  && rm -rf out/preview/state_v8 out/preview/tf2hu_hungarian_vo_v8 \
  && PYTHONPATH=$ROOT nice -n 15 $T/venv/bin/python -m pipeline.encode_final --all --src-root out/preview/src_v8 --input-root input --pack-root out/preview/tf2hu_hungarian_vo_v8 --lines out/preview/lines_v8.tsv --state out/preview/state_v8 --jobs 12 \
  && PYTHONPATH=$ROOT $T/venv/bin/python -m pipeline.encode_final --check --pack-root out/preview/tf2hu_hungarian_vo_v8 --lines out/preview/lines_v8.tsv --state out/preview/state_v8 \
  && mv out/preview/tf2hu_hungarian_vo out/preview/tf2hu_hungarian_vo_v7 && mv out/preview/tf2hu_hungarian_vo_v8 out/preview/tf2hu_hungarian_vo \
  && ln -sfn src_v8 out/preview/src_current && ln -sfn src_v8_table.tsv out/preview/src_current_table.tsv"
step install_v8 bash -c "pgrep -f '[t]f_linux64' >/dev/null && { echo 'game running: install skipped'; exit 1; }; \
  B=$DATA/out/preview/installed_backup_\$(date +%Y%m%d_%H%M); [ -d \"$GAME/tf2hu_hungarian_vo\" ] && mv \"$GAME/tf2hu_hungarian_vo\" \$B; \
  cp -a $DATA/out/preview/tf2hu_hungarian_vo \"$GAME/\" && diff -rq $DATA/out/preview/tf2hu_hungarian_vo \"$GAME/tf2hu_hungarian_vo\""
step measure bash -c "$T/rvc_env/bin/python -m run.pitch_plan --jobs 6 && $T/rvc_env/bin/python -m run.voice_metrics --jobs 6 \
  && $T/rvc_env/bin/python -m run.emotion_cues --jobs 6 && $T/venv/bin/python -m run.word_flags && $T/venv/bin/python -m run.review_ready"
say "chain finished"
