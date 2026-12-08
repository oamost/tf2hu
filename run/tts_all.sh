#!/bin/bash
# Full Hungarian TTS (README III): synthesise every speaker, verify with Whisper, retake the bad clips (up to ROUNDS=5 rounds, owner decision).
#   setsid nohup bash run/tts_all.sh > /tmp/tts_all.log 2>&1 &
# Resumable: finished clips are skipped (content-bound), so a rerun only continues. Monitor:
#   watch -n 15 /data/project/tf2hu/thirdparty/venv/bin/python -m run.tts_status
# One Drama 3 process with LAYERS CPU-offloaded expert layers (default 10: 8 layers hit ~24 GB and half the batches crashed; 8 benchmarked ~22.5 GB, ~1.6x realtime,
# measured; 5 layers OOM, 14 layers ~19 GB and only ~1.3x). The GPU must be free (no game).
# Whisper (verify) runs alone, never next to Drama 3.
cd "$(dirname "$0")/.." || exit 1
PY=/data/project/tf2hu/thirdparty/venv/bin/python
RVC_PY=/data/project/tf2hu/thirdparty/rvc_env/bin/python
LAYERS="${LAYERS:-10}"
SPEAKERS="${SPEAKERS:-mann_brothers heavy scout soldier merasmus administrator demoman sniper spy engineer medic pauling wheatley blutarch redmond bombinomicon pyro}"
ROUNDS="${ROUNDS:-5}"          # verifier: retakes after which a bad line counts as failed
RETAKE_ROUNDS="${RETAKE_ROUNDS:-0}"  # legacy blanket retake rounds; 0 = off (the review-v2 GPU queue, run/gpu_queue.sh, regenerates what needs it)
export PYTORCH_CUDA_ALLOC_CONF=expandable_segments:True
say() { echo "[$(date -Is)] $*"; }

synth() { # one pass over all speakers
  for s in $SPEAKERS; do
    say "synth $s"
    $PY -m run.tts_batch --speaker "$s" --batch-size 48 --threads 8 --cpu-expert-layers "$LAYERS" || say "synth $s FAILED rc=$?"
  done
}

say "stage 1: synthesis (layers=$LAYERS)"
# SKIP_SYNTH=1: all rows were already tried with their first seed; do not bisect the same failing lines again.
[ "${SKIP_SYNTH:-0}" = 1 ] || synth
say "stage 1b: skipped (same seeds would fail again); see the missing-lines step below"

verify() { # args: extra flags; VERIFY_JOBS speakers at once (Whisper ~8.3 GB each; 2 jobs ~17 GB)
  printf '%s\n' $SPEAKERS | xargs -P "${VERIFY_JOBS:-2}" -I{} sh -c \
    "echo \"[\$(date -Is)] verify {} $*\"; $RVC_PY -m run.tts_verify --speaker {} --max-attempts $ROUNDS --batch-size 16 $* || echo \"verify {} FAILED rc=\$?\""
}

# Lines the engine could not render with their first seed ("ended before producing an audio frame") have no WAV,
# so neither a second pass (same seed) nor the verifier (existing clips only) ever helps them. Retry them with new seeds.
# Attempt numbers 11..13 keep these seeds apart from the verifier retakes (attempt 1..ROUNDS). SKIP_FILL=1 skips this step.
if [ "${SKIP_FILL:-0}" != 1 ]; then
  for k in 11 12 13; do
    any=0
    for s in $SPEAKERS; do
      ids="/tmp/tts_missing_${s}.txt"
      n=$($PY -m run.tts_missing --speaker "$s" --out "$ids")
      if [ "$n" -gt 0 ]; then
        any=1; say "missing $s: $n lines, new seed (attempt $k)"
        $PY -m run.tts_batch --speaker "$s" --only-ids "$ids" --attempt "$k" --batch-size 48 --threads 8 --cpu-expert-layers "$LAYERS" || say "fill $s FAILED rc=$?"
      fi
    done
    [ "$any" = 0 ] && break
  done
fi

say "stage 2: verification"
[ "${SKIP_VERIFY:-0}" = 1 ] || verify
# Retake rounds. The retry list comes from the NEWEST verdicts already in the table (--emit-only: no
# re-transcription); after the round only the retaken clips are verified again. verify_retaken: Whisper, VERIFY_JOBS at once.
verify_retaken() {
  printf '%s\n' $SPEAKERS | xargs -P "${VERIFY_JOBS:-2}" -I{} sh -c \
    "[ -s /tmp/tts_retry_{}.txt ] && $RVC_PY -m run.tts_verify --speaker {} --max-attempts $ROUNDS --batch-size 16 --only-ids /tmp/tts_retry_{}.txt || true"
}
for k in $(seq 1 "$RETAKE_ROUNDS"); do
  say "stage 3: retake round $k"
  any=0
  for s in $SPEAKERS; do
    ids="/tmp/tts_retry_${s}.txt"
    $RVC_PY -m run.tts_verify --speaker "$s" --max-attempts "$ROUNDS" --emit-only --emit-retry "$ids" >/dev/null 2>&1
    if [ -s "$ids" ]; then
      any=1; say "retake $s: $(wc -l < "$ids") clips, attempt $k"
      $PY -m run.tts_batch --speaker "$s" --only-ids "$ids" --attempt "$k" --batch-size 48 --threads 8 --cpu-expert-layers "$LAYERS" || say "retake $s FAILED rc=$?"
    fi
  done
  [ "$any" = 0 ] && break
  say "stage 3: verify the retaken clips (round $k)"
  verify_retaken
done
say "done"
