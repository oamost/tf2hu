#!/bin/bash
# After run/bulk_regen.sh: round 2 (full tag review changes) -> +2 variants for every other clip -> pack + install ->
# measurements -> readiness.  Log: /tmp/after_bulk.log.  The full tag review must be finished first: it waits for
# state/review/emotion/FULL_REVIEW_DONE (written by the LLM when the last chunk is applied).
set -u
ROOT=/project/tf2hu; DATA=/data/project/tf2hu; T=$DATA/thirdparty; cd "$ROOT"
export PYTORCH_CUDA_ALLOC_CONF=expandable_segments:True
say() { echo "[$(date '+%F %T')] $*"; }
until grep -q "bulk regeneration + pack .* done" /tmp/bulk_regen.log 2>/dev/null && ! pgrep -f "[b]ulk_regen.sh" >/dev/null; do sleep 120; done
say "bulk round 1 finished"
until [ -f $DATA/state/review/emotion/FULL_REVIEW_DONE ]; do sleep 300; done
say "full tag review done -> round 2"
bash run/bulk_regen2.sh >> /tmp/bulk_regen2.log 2>&1 || { say "round 2 FAILED"; exit 1; }
say "round 2 done -> extra variants"
bash run/extra_variants.sh >> /tmp/extra_variants.log 2>&1 || { say "extra variants FAILED"; exit 1; }
say "extra done -> pack"
V=v10_$(date +%m%d%H%M); cd $DATA
PYTHONPATH=$ROOT nice -n 15 $T/venv/bin/python -m run.preview_master --src $DATA/final --out out/preview/src_$V --jobs 12 && touch out/preview/src_$V/FROM_FINAL || exit 1
awk -F'\t' 'BEGIN{OFS="\t"} NR>1 && $NF=="copy"{$NF="tts"} {print}' state/lines.tsv > out/preview/lines_$V.tsv
PYTHONPATH=$ROOT nice -n 15 $T/venv/bin/python -m pipeline.encode_final --all --src-root out/preview/src_$V --input-root input --pack-root out/preview/pack_$V --lines out/preview/lines_$V.tsv --state out/preview/state_$V --jobs 12 || exit 1
PYTHONPATH=$ROOT $T/venv/bin/python -m pipeline.encode_final --check --pack-root out/preview/pack_$V --lines out/preview/lines_$V.tsv --state out/preview/state_$V || exit 1
mv out/preview/tf2hu_hungarian_vo out/preview/tf2hu_hungarian_vo_before_$V && mv out/preview/pack_$V out/preview/tf2hu_hungarian_vo
ln -sfn src_$V out/preview/src_current && ln -sfn src_${V}_table.tsv out/preview/src_current_table.tsv
GAME="/game/Steam/steamapps/common/Team Fortress 2/tf/custom"
if ! pgrep -f '[t]f_linux64' >/dev/null; then
  [ -d "$GAME/tf2hu_hungarian_vo" ] && mv "$GAME/tf2hu_hungarian_vo" "$DATA/out/preview/installed_backup_$V"
  cp -a out/preview/tf2hu_hungarian_vo "$GAME/" && say "installed $V"
fi
cd "$ROOT"
$T/rvc_env/bin/python -m run.pitch_plan --jobs 6; $T/rvc_env/bin/python -m run.voice_metrics --jobs 6; $T/rvc_env/bin/python -m run.emotion_cues --jobs 6
$T/venv/bin/python -m run.word_flags; $T/venv/bin/python -m run.tts_inputs; $T/venv/bin/python -m run.review_ready
say "ALL DONE ($V)"
