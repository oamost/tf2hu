#!/bin/bash
# Fix the clips that failed the Whisper gate (owner policy 2026-11-26), resumable, one GPU job at a time:
#   1. run.pron_check: second ASR (Hungarian Whisper) splits the failures into
#        noise_ok (accepted) | pronunciation (-> F5) | retake_other (-> Drama 3 retakes); gap-cut clips never go to F5.
#   2. F5-TTS for the pronunciation set, F5_SEEDS passes with different seeds (each pass only the still-bad ids,
#      verified by the generic Whisper after every pass; the verifier keeps the better take).
#   3. Drama 3 retakes with fresh seeds for retake_other, up to ROUNDS rounds, verified after every round.
#   4. Final pass: pron_check again (a retaken clip may now have a pronunciation error) and one more F5 pass.
# Env: SKIP_PRON=1 (lists already built), SKIP_F5=1, SKIP_RETAKE=1, F5_SEEDS="1 2 3 4", ROUNDS=5, ROUND_START=3 (resume: the
#      retake seeds come from the round number, so a resumed run must not repeat rounds already done), WHISPER_JOBS=3, F5_JOBS=12.
cd "$(dirname "$0")/.." || exit 1
PY=/data/project/tf2hu/thirdparty/venv/bin/python
RVC_PY=/data/project/tf2hu/thirdparty/rvc_env/bin/python
ALT_PY=/data/project/tf2hu/thirdparty/alt_tts_env/bin/python
LAYERS="${LAYERS:-10}"
ROUNDS="${ROUNDS:-5}"
F5_SEEDS="${F5_SEEDS:-1 2 3 4}"
SPEAKERS="${SPEAKERS:-mann_brothers heavy scout soldier merasmus administrator demoman sniper spy engineer medic pauling wheatley blutarch redmond bombinomicon pyro}"
export PYTORCH_CUDA_ALLOC_CONF=expandable_segments:True
say() { echo "[$(date -Is)] $*"; }
STATE=/data/project/tf2hu/state

# Hardware use: Whisper ~5.6 GB per process at batch 8 -> 3 processes (~17 GB); F5 needs only ~1.4 GB -> 6 processes at once.
# (Drama 3 retakes need ~21 GB: they run alone.)
WHISPER_JOBS="${WHISPER_JOBS:-3}"
F5_JOBS="${F5_JOBS:-8}"

verify_ids() { # $1 = file pattern with {} for the speaker
  printf '%s\n' $SPEAKERS | xargs -P "$WHISPER_JOBS" -I{} sh -c \
    "[ -s $1 ] && $RVC_PY -m run.tts_verify --speaker {} --max-attempts 99 --batch-size 8 --only-ids $1 2>&1 | grep -E '^speaker=|swapped' || true"
}

pron_check() { # speakers dealt round-robin to WHISPER_JOBS shards, one model load per shard
  say "pron_check (Hungarian Whisper, $WHISPER_JOBS shards)"
  for shard in $(seq 0 $((WHISPER_JOBS - 1))); do
    mine=""; i=0
    for s in $SPEAKERS; do [ $((i % WHISPER_JOBS)) = "$shard" ] && mine="$mine $s"; i=$((i + 1)); done
    [ -n "$mine" ] && $RVC_PY -m run.pron_check --speakers $mine --batch-size 8 2>&1 | grep -v "attention\|forced" &
  done
  wait
}

f5_pass() { # $1 = seed, $2 = extra flag (--redo)
  say "F5 pass seed $1 ($F5_JOBS processes)"
  printf '%s\n' $SPEAKERS | xargs -P "$F5_JOBS" -I{} sh -c \
    "[ -s $STATE/pron_check/{}.f5.txt ] && $ALT_PY -m run.fallback_run --speaker {} --seed $1 $2 --emit-ids /tmp/f5_ids_{}.txt 2>&1 | grep -E 'speaker=.*clips|REFUSED' | tail -1 || true"
  verify_ids "/tmp/f5_ids_{}.txt"
}

[ "${SKIP_PRON:-0}" = 1 ] || pron_check

if [ "${SKIP_F5:-0}" != 1 ]; then
  first=1
  for seed in $F5_SEEDS; do
    if [ "$first" = 1 ]; then f5_pass "$seed" ""; first=0; else f5_pass "$seed" "--redo"; fi
  done
fi

if [ "${SKIP_RETAKE:-0}" != 1 ]; then
  for k in $(seq "${ROUND_START:-1}" "$ROUNDS"); do
    say "Drama 3 retake round $k"
    mkdir -p "$STATE/pause"; echo "$k" > "$STATE/pause/current_round.txt"
    any=0
    for s in $SPEAKERS; do
      [ -s "$STATE/pron_check/$s.retake.txt" ] || continue
      # ids of the retake list that are STILL bad (newest verdict)
      $RVC_PY -m run.tts_verify --speaker "$s" --max-attempts 99 --emit-only --emit-retry "/tmp/bad_$s.txt" >/dev/null 2>&1
      grep -Fxf "$STATE/pron_check/$s.retake.txt" "/tmp/bad_$s.txt" > "/tmp/retake_ids_$s.txt"
      [ -s "/tmp/retake_ids_$s.txt" ] && any=1   # the round has work even if a resume already did all of it
      # resume after a pause: clips already retaken in this round (run/resume_repairs.sh) are not retaken again
      if [ "${RESUME_DONE_ROUND:-}" = "$k" ] && [ -s "$STATE/pause/round${k}_done_$s.txt" ]; then
        grep -vFxf "$STATE/pause/round${k}_done_$s.txt" "/tmp/retake_ids_$s.txt" > "/tmp/retake_ids_$s.tmp"; mv "/tmp/retake_ids_$s.tmp" "/tmp/retake_ids_$s.txt"
      fi
      if [ -s "/tmp/retake_ids_$s.txt" ]; then
        any=1; say "retake $s: $(wc -l < /tmp/retake_ids_$s.txt) clips (round $k)"
        $PY -m run.tts_batch --speaker "$s" --only-ids "/tmp/retake_ids_$s.txt" --attempt $((30 + k)) --batch-size 48 --threads 8 --cpu-expert-layers "$LAYERS"
        rc=$?
        [ "$rc" -le 1 ] || say "retake $s FAILED rc=$rc"
        # crash-safe resume: a speaker whose retake ended normally (rc 0, or 1 = a few generation_limit lines) is not retaken again in this round
        [ "$rc" -le 1 ] && cat "/tmp/retake_ids_$s.txt" >> "$STATE/pause/round${k}_done_$s.txt"
      fi
    done
    [ "$any" = 0 ] && break
    verify_ids "/tmp/retake_ids_{}.txt"
    touch "$STATE/pause/round_${k}_finished"
  done
  say "final pass: pronunciation errors that appeared after the retakes"
  pron_check
  f5_pass 9 "--redo"
fi
touch "$STATE/pause/fix_loop_done"
say "fix_loop done"
