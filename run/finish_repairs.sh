#!/bin/bash
# The remaining repairs in order (owner plan): F5 passes with the native reference, then Drama 3 retake rounds 3-5.
# Background priority (nice 15) so the desktop stays responsive.  Resumable: every step skips what is done.
cd "$(dirname "$0")/.." || exit 1
echo "[$(date -Is)] finish_repairs: native F5 passes"
SEEDS="${SEEDS:-22 23 24}" nice -n 15 bash run/native_f5.sh
echo "[$(date -Is)] finish_repairs: Drama 3 retake rounds ${ROUND_START:-3}..${ROUNDS:-5}"
SKIP_PRON=1 SKIP_F5=1 ROUND_START="${ROUND_START:-3}" ROUNDS="${ROUNDS:-5}" nice -n 15 bash run/fix_loop.sh
echo "[$(date -Is)] finish_repairs: done"
