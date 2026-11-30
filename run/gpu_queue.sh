#!/bin/bash
# Review-v2 GPU queue: ONE resumable job for everything left before the owner's review (replaces bulk_regen.sh,
# after_bulk2.sh, bulk_regen2.sh, extra_variants.sh).  No game pack, no install (owner 2026-12-01): the dashboard
# plays the mastered WAVs of out/preview/src_current.
#
#   start / resume:  ./gpu.sh resume        pause: ./gpu.sh pause        status: ./gpu.sh status
#
# Every step leaves state/gpu_queue/<step>.done; a killed step reruns from its own resume point (apply_review attempt
# markers, rvc_batch sidecars, isolator mtimes, RVC training checkpoints).  Clip lists are frozen the first time they
# are written, so a resume never recomputes them from files that changed meanwhile.
#  1. bulk1_<sp>     bulk round 1 (round 30, frozen ids in state/bulk_regen/<sp>.ids)
#  2. train          separate HUMAN and ROBOT RVC models of the 9 mercenaries (RESUME=1: checkpoint resume, never --fresh)
#  3. robot_params   first pitch guess of the robot models
#  4. pitch_tune     closed-loop pitch per voice (trial conversions, every voice within 0.75 st if possible)
#  5. wait           until the LLM's full tag review is done (state/review/emotion/FULL_REVIEW_DONE)
#  6. round2_<sp>    every line the full tag review changed: 3 fresh Drama 3 takes (round 31)
#  7. extra_<sp>     every other clip: A = current take + 2 new takes (round 40)
#  8. rvc_<sp>/iso_<sp>  main re-conversion of every speaker with the new models and pitch, isolator
#  9. candidates     re-convert the round-30 candidates (made with the old models)
# 10. master         preview mastering of final/ -> out/preview/src_v11 (+ src_current link), no pack
# 11. measure        voice metrics, emotion cues, word flags, Drama 3 inputs, readiness
# 12. verify         python -m run.gpu_queue verify (every clip has its mastered take and A/B/C, pitch within 1.5 st)
set -u
ROOT=/project/tf2hu; DATA=/data/project/tf2hu; T=$DATA/thirdparty; Q=$DATA/state/gpu_queue
mkdir -p "$Q"; cd "$ROOT" || exit 1
exec 9>"$Q/lock"
flock -n 9 || { echo "[$(date '+%F %T')] gpu_queue is already running"; exit 0; }
[ -f "$Q/PAUSED" ] && { echo "[$(date '+%F %T')] paused: ./gpu.sh resume"; exit 0; }
echo $$ > "$Q/queue.pid"
rm -f "$Q/FAILED"
export PYTORCH_CUDA_ALLOC_CONF=expandable_segments:True
PY="nice -n 15 $T/venv/bin/python"; RVC="nice -n 15 $T/rvc_env/bin/python"; ISO="nice -n 15 $T/isolator_env/bin/python"
say() { echo "[$(date '+%F %T')] $*"; }
stop_if_paused() { [ -f "$Q/PAUSED" ] && { say "paused"; exit 0; }; }
step() {  # step <name> <command...>; one automatic retry (transient OOM / engine hiccup), then FAILED
  local n=$1; shift
  [ -f "$Q/$n.done" ] && return 0
  stop_if_paused
  echo "$n" > "$Q/current"; date +%s > "$Q/current.since"
  say "START $n"
  local try
  for try in 1 2; do
    if "$@"; then date > "$Q/$n.done"; say "DONE $n"; return 0; fi
    stop_if_paused
    [ "$try" = 1 ] && { say "RETRY $n in 120 s"; sleep 120; stop_if_paused; }
  done
  echo "$n" > "$Q/FAILED"; say "FAILED $n"; exit 1
}
SPEAKERS="administrator blutarch bombinomicon demoman engineer heavy mann_brothers medic merasmus pauling pyro redmond scout sniper soldier spy wheatley"
MERCS="heavy scout soldier demoman sniper spy engineer medic pyro"

# 1. bulk round 1 (the old bulk_regen.sh markers count as done)
B=$DATA/state/bulk_regen
for F in "$B"/*.ids; do
  S=$(basename "$F" .ids)
  [ -f "$B/$S.done" ] && continue
  step "bulk1_$S" bash -c "APPLY_BULK_FILE='$F' bash run/apply_review.sh '$S' 30 >> /tmp/bulk_regen.log 2>&1"
  date > "$B/$S.done"
done

# 2-4. RVC models and pitch
TRAIN=""; for S in $MERCS; do TRAIN="$TRAIN ${S}_human ${S}_robot"; done
models_ok() { for m in $TRAIN; do [ -s "$DATA/rvc/models/$m/model.pth" ] || { say "missing model $m"; return 1; }; done; }
step train bash -c "RESUME=1 sh run/rvc_all.sh $TRAIN >> /tmp/rvc_train_v2.log 2>&1"
step models_check models_ok
step robot_params bash -c "$RVC -m run.robot_params >> /tmp/pitch_tune.log 2>&1"
step pitch_tune bash -c "$RVC -m run.pitch_tune >> /tmp/pitch_tune.log 2>&1"

# 5. the LLM's full tag review
if [ ! -f "$Q/wait_review.done" ]; then
  echo "wait_review" > "$Q/current"; date +%s > "$Q/current.since"
  until [ -f "$DATA/state/review/emotion/FULL_REVIEW_DONE" ]; do stop_if_paused; sleep 120; done
  date > "$Q/wait_review.done"; say "DONE wait_review"
fi

# 6. round 2: lines changed by the full tag review (ids frozen once)
B2=$DATA/state/bulk_regen2
step round2_ids $PY -m run.gpu_queue ids round2
for F in "$B2"/*.ids; do
  [ -e "$F" ] || continue
  S=$(basename "$F" .ids)
  step "round2_$S" bash -c "APPLY_BULK_FILE='$F' bash run/apply_review.sh '$S' 31 >> /tmp/bulk_regen2.log 2>&1"
done

# 7. +2 variants for every other clip (ids frozen once)
EX=$DATA/state/extra_variants
step extra_ids $PY -m run.gpu_queue ids extra
for F in "$EX"/*.ids; do
  [ -e "$F" ] || continue
  S=$(basename "$F" .ids)
  step "extra_$S" bash -c "for STEP in drama3 extra; do APPLY_EXTRA_FILE='$F' $PY -m run.apply_review \$STEP --speaker '$S' --round 40 || exit 1; done >> /tmp/extra_variants.log 2>&1"
done

# 8. main re-conversion with the new models / pitch, isolator
step unskip rm -f "$DATA/state/gpu_chain/skip_ids.txt" "$DATA/state/gpu_chain/skip_rel.txt"
for S in $SPEAKERS; do
  step "rvc_$S" bash -c "{ $RVC -m pipeline.rvc_batch --speaker $S || $RVC -m pipeline.rvc_batch --speaker $S --chunk-size 2; } >> /tmp/reconvert.log 2>&1"
  step "iso_$S" bash -c "$ISO -m pipeline.voice_isolator --speaker $S --device cuda >> /tmp/reconvert.log 2>&1"
done

# 9. candidates made with the old models
step candidates bash -c "$PY -m run.reconvert_candidates --rounds 30 >> /tmp/reconvert_candidates.log 2>&1"

# 10. mastering (no pack, no install)
step master bash -c "cd $DATA && PYTHONPATH=$ROOT $PY -m run.preview_master --src $DATA/final --out out/preview/src_v11 --jobs 12 >> /tmp/master.log 2>&1 \
  && touch out/preview/src_v11/FROM_FINAL && ln -sfn src_v11 out/preview/src_current && ln -sfn src_v11_table.tsv out/preview/src_current_table.tsv"

# 11. measurements for the dashboard
step measure bash -c "{ $RVC -m run.pitch_plan --jobs 6 && $RVC -m run.voice_metrics --jobs 6 && $RVC -m run.emotion_cues --jobs 6 \
  && $PY -m run.word_flags && $PY -m run.tts_inputs && $PY -m run.review_ready; } >> /tmp/measure.log 2>&1"

# 12. verification: wakes the LLM on any gap
step verify $PY -m run.gpu_queue verify
echo "all" > "$Q/current"; date > "$Q/ALL_DONE"
say "ALL DONE"
