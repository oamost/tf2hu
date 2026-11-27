#!/bin/bash
# Failsafe unattended chain (owner 2026-11-27): finish Drama 3 retake rounds 4-5, close the repairs, then the RVC conversion stage.
# Stops BEFORE mastering / encoding / install (install needs the owner's approval).  Background priority (nice 15).
#   setsid nohup bash run/to_rvc_supervisor.sh > /tmp/to_rvc.log 2>&1 &      (the supervisor restarts this script if it dies)
# Failsafe design:
#   * every step has a marker in state/to_rvc/<step>.done: a restart skips finished steps (the whole chain is resumable);
#   * every step is retried (with a wait for a free GPU); a step that still fails is recorded and the chain goes on;
#   * the RVC stage runs per speaker with timeouts: a failing sweep falls back to the default parameters, a failing
#     speaker never blocks the others, failed speakers get a second pass;  state/to_rvc/SUMMARY.txt lists what is open;
#   * the retake rounds resume at the first unfinished round (state/pause/round_<k>_finished, round<k>_done_<speaker>.txt).
cd "$(dirname "$0")/.." || exit 1
ROOT="$(pwd)"
DATA="${TF2HU_DATA:-/data/project/tf2hu}"; THIRD="$DATA/thirdparty"; STATE="$DATA/state"; MK="$STATE/to_rvc"
PY="$THIRD/venv/bin/python"; RVC_PY="$THIRD/rvc_env/bin/python"; GATE_PY="$THIRD/gate_env/bin/python"
WHISPER_JOBS="${WHISPER_JOBS:-3}"; GAP_IDS="$DATA/tmp_gap_ids"
SPEAKERS="${SPEAKERS:-heavy scout soldier merasmus administrator demoman sniper spy engineer medic pauling wheatley blutarch redmond bombinomicon pyro mann_brothers}"
export TF2HU_DATA="$DATA" PYTORCH_CUDA_ALLOC_CONF=expandable_segments:True UV_CACHE_DIR="$THIRD/uv-cache" TMPDIR="$THIRD/tmp"
mkdir -p "$MK"
say() { echo "[$(date -Is)] to_rvc: $*"; }
FAILED=""

gpu_used() { nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits 2>/dev/null | head -1; }
LANES="${RVC_LANES:-1}"   # 2 lanes ran into CUDA OOM on the 24 GB GPU (2026-11-27 10:55): keep 1 unless the VRAM use is measured first
GPU_WAIT_MIB="${GPU_WAIT_MIB:-6000}"
wait_gpu() { # wait (<= 20 min) until the GPU holds < GPU_WAIT_MIB (a dead job may still release its memory)
  local i=0 used
  while used=$(gpu_used); [ -n "$used" ] && [ "$used" -ge "$GPU_WAIT_MIB" ] && [ "$i" -lt 40 ]; do
    [ "$i" = 0 ] && say "waiting for the GPU (${used} MiB used)"; sleep 30; i=$((i + 1))
  done
}
# step <name> <tries> <function>: skip when done, retry, record failure, never abort the chain
step() {
  local name="$1" tries="$2" fn="$3" n=0
  [ -e "$MK/$name.done" ] && { say "step $name: already done"; return 0; }
  while [ "$n" -lt "$tries" ]; do
    n=$((n + 1)); say "step $name: attempt $n/$tries"
    wait_gpu
    if "$fn"; then touch "$MK/$name.done"; rm -f "$MK/$name.failed"; say "step $name: ok"; return 0; fi
    say "step $name: attempt $n failed"; sleep 30
  done
  echo "$(date -Is)" > "$MK/$name.failed"; FAILED="$FAILED $name"; say "step $name: GIVING UP (the chain goes on)"; return 1
}

s_repairs() { # rounds 4..5; resume at the first round without a finished marker
  local r=4
  [ -e "$STATE/pause/round_4_finished" ] && r=5
  [ -e "$STATE/pause/round_5_finished" ] && r=6
  rm -f "$STATE/pause/fix_loop_done"
  say "retake rounds: resume at round $r"
  ROUND_START="$r" ROUNDS=5 bash run/resume_repairs.sh
  [ -e "$STATE/pause/fix_loop_done" ]   # fix_loop reached its end (a kill / crash leaves no marker -> retry)
}
s_restore() { "$PY" -m run.restore_missing --all; }
s_reeval() { "$PY" -m run.reeval_verify; }
s_gap() {
  rm -rf "$GAP_IDS"; mkdir -p "$GAP_IDS"
  "$PY" -m pipeline.gap_compact --all --emit-ids-dir "$GAP_IDS" || return 1
  ls "$GAP_IDS"/*.txt 2>/dev/null | xargs -r -P "$WHISPER_JOBS" -I{} sh -c \
    's=$(basename {} .txt); [ -s {} ] && nice -n 15 '"$RVC_PY"' -m run.tts_verify --speaker $s --max-attempts 99 --batch-size 8 --only-ids {} 2>&1 | grep -E "^speaker=|swapped" || true'
}
s_classify() { # final classification: Hungarian Whisper in WHISPER_JOBS shards (feeds statistics only)
  local shard i s mine
  for shard in $(seq 0 $((WHISPER_JOBS - 1))); do
    mine=""; i=0
    for s in $SPEAKERS; do [ $((i % WHISPER_JOBS)) = "$shard" ] && mine="$mine $s"; i=$((i + 1)); done
    [ -n "$mine" ] && nice -n 15 "$RVC_PY" -m run.pron_check --speakers $mine --batch-size 8 2>&1 | grep -v "attention\|forced" &
  done
  wait; return 0
}
s_status() { "$PY" -m run.tts_status | tail -40; return 0; }
s_calibrate() { "$GATE_PY" -m pipeline.speaker_sim calibrate; }

# --- RVC stage, per speaker: sweep (fallback = default parameters) -> batch conversion -> gate
rvc_speaker() { # $1 speaker; returns 0 only when the conversion and the gate both finished
  local s="$1" n rc
  if [ ! -e "$MK/sweep_$s.done" ]; then
    for n in 1 2; do
      wait_gpu; say "rvc $s: sweep attempt $n"
      if timeout 3h nice -n 15 "$RVC_PY" -m pipeline.rvc_sweep --speaker "$s"; then touch "$MK/sweep_$s.done"; break; fi
    done
    [ -e "$MK/sweep_$s.done" ] || say "rvc $s: sweep FAILED -> default parameters (state/rvc_params/$s.json absent or previous)"
  fi
  if [ ! -e "$MK/batch_$s.done" ]; then
    for n in 1 2 3; do
      wait_gpu; say "rvc $s: conversion attempt $n"
      if timeout 5h nice -n 15 "$PY" -m pipeline.rvc_batch --speaker "$s"; then touch "$MK/batch_$s.done"; break; fi
      sleep 30
    done
  fi
  [ -e "$MK/batch_$s.done" ] || { say "rvc $s: conversion FAILED"; return 1; }
  # Owner decision 2026-11-27: the RVC quality gate is OFF (the clips were listened to and are all good; the Whisper WER
  # verdicts were false rejects).  RVC_GATE=1 turns the (slow) gate back on.
  if [ "${RVC_GATE:-0}" = 1 ] && [ ! -e "$MK/gate_$s.done" ]; then
    for n in 1 2; do
      wait_gpu; say "rvc $s: gate attempt $n"
      if timeout 3h nice -n 15 "$RVC_PY" -m pipeline.rvc_gate --speaker "$s"; then touch "$MK/gate_$s.done"; break; fi
      sleep 30
    done
    [ -e "$MK/gate_$s.done" ] || { say "rvc $s: gate FAILED (clips are converted, only the score is missing)"; return 1; }
  fi
  touch "$MK/gate_$s.done"   # gate off: the finished conversion completes the speaker
  return 0
}
s_rvc() { # LANES parallel lanes; a per-speaker flock keeps two lanes off the same speaker
  local pass l open
  export RVC_GPU_LIMIT_MIB=13000   # sweep/gate refuse to start above this (default 8000); one lane never holds more than ~11 GB
  [ "$LANES" -gt 1 ] && GPU_WAIT_MIB=12500
  for pass in 1 2; do
    rm -f "$MK/rvc_open.$pass"
    for l in $(seq 1 "$LANES"); do
      (
        sleep $(( (l - 1) * 60 ))
        for s in $SPEAKERS; do
          [ -e "$MK/gate_$s.done" ] && continue
          exec 8>"$MK/lock_$s"; flock -n 8 || continue
          [ -e "$MK/gate_$s.done" ] || rvc_speaker "$s" || echo "$s" >> "$MK/rvc_open.$pass"
          flock -u 8
        done
      ) &
    done
    wait
    open=$(cat "$MK/rvc_open.$pass" 2>/dev/null | tr '\n' ' ')
    [ -z "$open" ] && return 0
    say "rvc pass $pass: open speakers: $open"
  done
  echo "$open" > "$MK/rvc_open_speakers.txt"
  return 1
}

say "start (GPU used: $(gpu_used) MiB)"
step repairs 4 s_repairs
step restore 3 s_restore
step reeval 3 s_reeval
step gap 2 s_gap
step classify 2 s_classify
step reeval2 3 s_reeval
step status 1 s_status
step calibrate 3 s_calibrate
step rvc 2 s_rvc

{
  echo "to_rvc summary $(date -Is)"
  for f in repairs restore reeval gap classify reeval2 calibrate rvc; do
    if [ -e "$MK/$f.done" ]; then echo "  $f: done"; else echo "  $f: OPEN"; fi
  done
  for s in $SPEAKERS; do
    printf '  %-14s sweep=%s batch=%s gate=%s\n' "$s" "$([ -e "$MK/sweep_$s.done" ] && echo ok || echo no)" \
      "$([ -e "$MK/batch_$s.done" ] && echo ok || echo no)" "$([ -e "$MK/gate_$s.done" ] && echo ok || echo no)"
  done
} > "$MK/SUMMARY.txt"
cat "$MK/SUMMARY.txt"
touch "$MK/FINISHED"
say "finished (failed steps:${FAILED:- none}); mastering / encoding / install are NOT started"
