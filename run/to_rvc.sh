#!/bin/bash
# One unattended chain (owner 2026-11-27): finish Drama 3 retake rounds 4-5, close the repairs, then the RVC conversion stage.
# Stops BEFORE mastering / encoding / install (install needs the owner's approval).  Background priority (nice 15).
#   setsid nohup bash run/to_rvc.sh > /tmp/to_rvc.log 2>&1 &
# Steps: 1 resume_repairs (restore, verify paused retakes, rounds 4..5, final pron_check + F5 pass 9)
#        2 restore_missing  3 reeval_verify  4 gap_compact on clips that never had a cut (+ Whisper check)
#        5 final classification (pron_check)  6 reeval_verify  7 ./rebuild.sh --only convert (RVC sweep + conversion + gate).
cd "$(dirname "$0")/.." || exit 1
DATA="${TF2HU_DATA:-/data/project/tf2hu}"; THIRD="$DATA/thirdparty"
PY="$THIRD/venv/bin/python"; RVC_PY="$THIRD/rvc_env/bin/python"
WHISPER_JOBS="${WHISPER_JOBS:-3}"; GAP_IDS="$DATA/tmp_gap_ids"
SPEAKERS="${SPEAKERS:-heavy scout soldier merasmus administrator demoman sniper spy engineer medic pauling wheatley blutarch redmond bombinomicon pyro mann_brothers}"
export PYTORCH_CUDA_ALLOC_CONF=expandable_segments:True
say() { echo "[$(date -Is)] to_rvc: $*"; }

say "1/7 resume_repairs (rounds 4..5)"
ROUNDS=5 bash run/resume_repairs.sh

say "2/7 restore_missing"
"$PY" -m run.restore_missing --all

say "3/7 reeval_verify"
"$PY" -m run.reeval_verify

say "4/7 gap compaction of clips not cut before + Whisper check (the verifier keeps the better take)"
rm -rf "$GAP_IDS"; mkdir -p "$GAP_IDS"
"$PY" -m pipeline.gap_compact --all --emit-ids-dir "$GAP_IDS"
ls "$GAP_IDS"/*.txt 2>/dev/null | xargs -r -P "$WHISPER_JOBS" -I{} sh -c \
  's=$(basename {} .txt); [ -s {} ] && nice -n 15 '"$RVC_PY"' -m run.tts_verify --speaker $s --max-attempts 99 --batch-size 8 --only-ids {} 2>&1 | grep -E "^speaker=|swapped" || true'

say "5/7 final classification (Hungarian Whisper, $WHISPER_JOBS shards)"
for shard in $(seq 0 $((WHISPER_JOBS - 1))); do
  mine=""; i=0
  for s in $SPEAKERS; do [ $((i % WHISPER_JOBS)) = "$shard" ] && mine="$mine $s"; i=$((i + 1)); done
  [ -n "$mine" ] && nice -n 15 "$RVC_PY" -m run.pron_check --speakers $mine --batch-size 8 2>&1 | grep -v "attention\|forced" &
done
wait

say "6/7 reeval_verify + dashboard"
"$PY" -m run.reeval_verify
"$PY" -m run.tts_status | tail -40

say "7/7 RVC conversion stage"
nice -n 15 ./rebuild.sh --only convert
rc=$?
say "done (convert rc=$rc); next: mastering / encoding / install (owner approval) are NOT started"
