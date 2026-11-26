#!/bin/bash
# The quality repairs of the Hungarian TTS in the order the project used them (owner policy, README "Javítási szabályok").
# Needs: state/tts_verify tables from run/tts_all.sh, the F5 env (run.alt_tts_env), the Piper env + voices (native references).
# Resumable: every step skips finished work.  Hardware rule: Whisper 3 shards, F5 8 processes, background priority.
#   bash run/repair_all.sh
# Steps: 1 gap compaction -> 2 verify the cut clips -> 3 two-ASR failure classification -> 4 scan of PASSED clips for hidden
#   distorted words -> 5 native-Hungarian reference clips -> 6 F5 passes (pronunciation sets) -> 7 Drama 3 retake rounds
#   (everything that is not a pronunciation error) -> 8 restore clips a dead retake set aside -> 9 re-apply the gate rules.
cd "$(dirname "$0")/.." || exit 1
DATA="${TF2HU_DATA:-/data/project/tf2hu}"; THIRD="$DATA/thirdparty"
PY="$THIRD/venv/bin/python"; RVC_PY="$THIRD/rvc_env/bin/python"
WHISPER_JOBS="${WHISPER_JOBS:-3}"; GAP_IDS="$DATA/tmp_gap_ids"
SPEAKERS="${SPEAKERS:-heavy scout soldier merasmus administrator demoman sniper spy engineer medic pauling wheatley blutarch redmond bombinomicon pyro mann_brothers}"
export PYTORCH_CUDA_ALLOC_CONF=expandable_segments:True
say() { echo "[$(date -Is)] $*"; }
shards() { # $1.. = extra args; speakers dealt round-robin to WHISPER_JOBS shards, one model load per shard
  for shard in $(seq 0 $((WHISPER_JOBS - 1))); do
    mine=""; i=0
    for s in $SPEAKERS; do [ $((i % WHISPER_JOBS)) = "$shard" ] && mine="$mine $s"; i=$((i + 1)); done
    [ -n "$mine" ] && nice -n 15 "$RVC_PY" -m run.pron_check --speakers $mine --batch-size 8 "$@" 2>&1 | grep -v "attention\|forced" &
  done
  wait
}

say "1/9 gap compaction (silences >= 0.5 s cut to 0.35 s; the cut clips never go to F5)"
mkdir -p "$GAP_IDS"; "$PY" -m pipeline.gap_compact --all --emit-ids-dir "$GAP_IDS"

say "2/9 Whisper check of the cut clips (the verifier keeps the better take)"
ls "$GAP_IDS"/*.txt | xargs -P "$WHISPER_JOBS" -I{} sh -c \
  's=$(basename {} .txt); [ -s {} ] && nice -n 15 '"$RVC_PY"' -m run.tts_verify --speaker $s --max-attempts 99 --batch-size 8 --only-ids {} 2>&1 | grep -E "^speaker=|swapped" || true'

say "3/9 failure classification with the Hungarian ASR (noise | pronunciation | other)"
shards

say "4/9 scan of the clips that PASSED the gate for hidden distorted words (two-ASR consensus)"
shards --scan-ok

say "5/9 native-Hungarian reference clips (Piper imre/berta) for F5"
"$PY" -m run.make_native_refs

say "6/9 F5 with the native reference: pronunciation errors of failed clips + hidden ones (4 seeds)"
nice -n 15 bash run/native_f5.sh

say "7/9 Drama 3 retake rounds for every other failure (fresh seeds, up to ${ROUNDS:-5} rounds), final classification, last F5 pass"
SKIP_PRON=1 SKIP_F5=1 ROUND_START=1 ROUNDS="${ROUNDS:-5}" nice -n 15 bash run/fix_loop.sh

say "8/9 restore the takes a dead retake set aside (nothing may be missing)"
"$PY" -m run.restore_missing --all

say "9/9 re-apply the current gate rules to the stored verdicts (idempotent)"
"$PY" -m run.reeval_verify
say "repair_all done; check the dashboard: $PY -m run.tts_status"
