#!/bin/bash
# tf2hu: rebuild the whole Hungarian TF2 voice-over from a freshly cloned repository, stage by stage.
#
#   ./rebuild.sh --list                 # the stages with rough durations
#   ./rebuild.sh --dry-run              # print every command, run nothing (except the read-only prerequisite check)
#   ./rebuild.sh                        # stages 0-8 (everything up to the repaired Hungarian TTS)
#   ./rebuild.sh --through package      # ... up to and including a stage
#   ./rebuild.sh --only repair          # one stage;  --from STAGE  starts there
#   ./rebuild.sh --install --yes        # also write the overlay into the game (stage "install" only runs with --install)
#
# Every stage is resumable/idempotent: finished work is skipped, so an interrupted run is simply started again.
# Heavy data never goes into the repository: it lives under TF2HU_DATA (default /data/project/tf2hu).
# See docs/REBUILD.md (prerequisites, durations, what is NOT reproducible bit for bit) and README.md.
set -euo pipefail
cd "$(dirname "$0")" || exit 1
ROOT="$(pwd)"
export TF2HU_DATA="${TF2HU_DATA:-/data/project/tf2hu}"
THIRD="$TF2HU_DATA/thirdparty"
export UV_CACHE_DIR="$THIRD/uv-cache" UV_PYTHON_INSTALL_DIR="$THIRD/uv-python" TMPDIR="$THIRD/tmp"
PY="$THIRD/venv/bin/python"; RVC_PY="$THIRD/rvc_env/bin/python"; GATE_PY="$THIRD/gate_env/bin/python"
ISO_PY="$THIRD/isolator_env/bin/python"
export PYTORCH_CUDA_ALLOC_CONF=expandable_segments:True
SPEAKERS="${SPEAKERS:-heavy scout soldier merasmus administrator demoman sniper spy engineer medic pauling wheatley blutarch redmond bombinomicon pyro mann_brothers}"

STAGES=(check init envs audiocpp download data rvc tts repair convert isolate master package install)
declare -A DESC=(
  [check]="read-only prerequisite check (tools, GPU, TF2 installation)                      ~1 min"
  [init]="data directories, TF2 discovery, project venv                                     ~2 min"
  [envs]="rvc_env (+RVC checkout), gate_env (ECAPA), isolator_env, piper_env                 ~10 min, ~10 GB download"
  [audiocpp]="build audio.cpp (Drama 3 engine) from source + pins.json  (UNTESTED on a new box) ~30 min"
  [download]="hash-pinned model downloads (Drama 3 GGUF 25.6 GB, Whisper x2, F5, RVC, ...) + F5 env ~1-3 h, ~45 GB"
  [data]="extract the VO from the game, per-line table, English Whisper transcripts, RVC data ~1 h"
  [rvc]="train one RVC model per speaker, 17 speakers (batch 10, ~15000 steps each)          ~25-30 h GPU"
  [tts]="Drama 3 synthesis of all ~11.7k Hungarian lines + Whisper gate                       ~12 h GPU"
  [repair]="gap cutting, two-ASR classification, F5 (native reference), Drama 3 retakes        ~10-15 h GPU"
  [convert]="RVC parameter sweep + conversion + gate  (code ready, never run on real data)    ~3-4 h GPU"
  [isolate]="voice isolator (optional: ISOLATE=1; only if it measurably helps)                ~1 h"
  [master]="loudness + speed-up (<= +20 %) to the original length + Whisper check            ~1 h CPU"
  [package]="encode every clip to the original format and path -> pack/                       ~30 min CPU"
  [install]="copy the pack into <game>/tf/custom/tf2hu_hungarian_vo (needs --install)         ~5 min"
)

DRY=0; FROM=""; THROUGH="repair"; ONLY=""; YES=0; INSTALL=0; LIST=0
while [ $# -gt 0 ]; do
  case "$1" in
    --dry-run) DRY=1 ;; --list) LIST=1 ;; --yes) YES=1 ;; --install) INSTALL=1; THROUGH="install" ;;
    --from) FROM="$2"; shift ;; --through) THROUGH="$2"; shift ;; --only) ONLY="$2"; shift ;;
    -h|--help) sed -n '2,13p' "$0"; exit 0 ;;
    *) echo "unknown option: $1 (try --help)"; exit 2 ;;
  esac
  shift
done

if [ "$LIST" = 1 ]; then
  for s in "${STAGES[@]}"; do printf '  %-10s %s\n' "$s" "${DESC[$s]}"; done
  exit 0
fi

say() { echo; echo "=== [$(date +%H:%M:%S)] $*"; }
run() { echo "+ $*"; [ "$DRY" = 1 ] || "$@"; }
need() { command -v "$1" >/dev/null 2>&1 || { echo "  MISSING: $1   ($2)"; MISSING=1; }; }

stage_check() {
  MISSING=0
  need uv "Arch: pacman -S uv"; need git "pacman -S git"; need curl "pacman -S curl"
  need ffmpeg "pacman -S ffmpeg (needs the rubberband filter)"; need ffprobe "part of ffmpeg"
  need rubberband "pacman -S rubberband"; need nvidia-smi "NVIDIA driver"
  need cmake "pacman -S cmake (audiocpp stage)"; need ninja "pacman -S ninja (audiocpp stage)"
  need gcc "pacman -S gcc (audiocpp stage)"; need python3 "pacman -S python"
  [ -x "${CUDA_HOME:-/opt/cuda}/bin/nvcc" ] || { echo "  MISSING: nvcc in ${CUDA_HOME:-/opt/cuda} (CUDA toolkit 13.x; audiocpp stage; set CUDA_HOME)"; MISSING=1; }
  filters="$(ffmpeg -hide_banner -filters 2>/dev/null || true)"   # not piped into grep -q: SIGPIPE + pipefail gives a false negative
  grep -q rubberband <<<"$filters" || { echo "  MISSING: ffmpeg rubberband filter (mastering)"; MISSING=1; }
  if command -v nvidia-smi >/dev/null; then
    echo "  GPU: $(nvidia-smi --query-gpu=name,memory.total --format=csv,noheader | head -1)  (developed on 24 GB: the VRAM plans in README assume it)"
  fi
  python3 -c "from common import paths; print('  TF2 :', paths.game_root())" 2>/dev/null || { echo "  MISSING: Team Fortress 2 not found via Steam libraryfolders.vdf (set TF2HU_GAME / TF2HU_STEAM_VDF)"; MISSING=1; }
  df -h "$(dirname "$TF2HU_DATA")" | tail -1 | awk '{print "  disk: " $4 " free on the data volume (need ~300 GB: models 45 GB, RVC checkpoints 80 GB, dataset/clips 20 GB, env caches)"}'
  [ "$MISSING" = 0 ] || { echo "prerequisites missing (see above); install them and run again"; return 1; }
  echo "  prerequisites ok"
}

stage_init() {
  run mkdir -p "$THIRD/tmp" "$UV_CACHE_DIR" "$UV_PYTHON_INSTALL_DIR"
  run python3 -m run.bootstrap --init --discover-game
  [ -x "$PY" ] || run uv venv --python 3.13 "$THIRD/venv"   # the development venv is Python 3.13; the other envs are 3.12
  run uv pip install --python "$PY" -r requirements/base.txt
}

# Order matters: the RVC checkout must exist before the RVC weights are downloaded INTO it, the F5 env builder
# hashes the F5 weights (so they must be downloaded first), and audio.cpp must be built before the final check.
stage_envs() {
  run "$PY" -m run.rvc_env
  run "$PY" -m run.gate_env
  run "$PY" -m run.isolator_env
  run "$PY" -m run.piper_env
}

stage_audiocpp() { run bash run/build_audiocpp.sh $([ "$DRY" = 1 ] && echo --dry-run); }

stage_download() {
  # first pass is tolerant: artifacts that are created by a builder (F5 env) are still missing here
  if [ "$DRY" = 1 ]; then echo "+ $PY -m run.bootstrap --download   (tolerant first pass)"; else "$PY" -m run.bootstrap --download || true; fi
  run "$PY" -m run.alt_tts_env
  run "$PY" -m run.bootstrap --check
}

stage_data() {
  run "$PY" -m mapping.extract_audio
  run "$PY" -m mapping.extract_audio --verify
  run "$PY" -m mapping.lines
  run "$RVC_PY" -m mapping.asr_english
  run "$PY" -m mapping.rvc_dataset
  run "$PY" -m mapping.rvc_dataset --check
}

stage_rvc() { run sh run/rvc_all.sh; }   # RESUME=1 continues an interrupted run

stage_tts() {
  run bash run/tts_all.sh   # synthesis, missing-line fill (new seeds), Whisper gate; retakes are done in the repair stage
}

stage_repair() { run bash run/repair_all.sh; }

stage_convert() {
  run "$GATE_PY" -m pipeline.speaker_sim calibrate
  for s in $SPEAKERS; do
    run "$RVC_PY" -m pipeline.rvc_sweep --speaker "$s"      # writes state/rvc_params/<speaker>.json
    run "$PY" -m pipeline.rvc_batch --speaker "$s"          # converts tts/ (speech) and the original rvc_only clips
    run "$RVC_PY" -m pipeline.rvc_gate --speaker "$s"
  done
}

stage_isolate() {
  [ "${ISOLATE:-0}" = 1 ] || { echo "skipped (set ISOLATE=1; first measure that it helps on the RVC output)"; return 0; }
  for s in $SPEAKERS; do run "$ISO_PY" -m pipeline.voice_isolator --speaker "$s" --src-root "$TF2HU_DATA/converted" --dst-root "$TF2HU_DATA/final"; done
}

stage_master() {
  for s in $SPEAKERS; do
    run nice -n 15 "$PY" -m pipeline.mastering --speaker "$s" --jobs 4
    run "$RVC_PY" -m pipeline.master_gate --speaker "$s"
    [ "$DRY" = 1 ] || { f="$TF2HU_DATA/state/master_gate/$s.revert.txt"; [ -s "$f" ] && nice -n 15 "$PY" -m pipeline.mastering --speaker "$s" --jobs 4 --no-speedup-ids "$f" || true; }
  done
}

stage_package() { run nice -n 15 "$PY" -m pipeline.encode_final --all --jobs 4; run "$PY" -m pipeline.encode_final --check; }

stage_install() {
  [ "$INSTALL" = 1 ] || { echo "skipped: writing into the game needs --install"; return 0; }
  run "$PY" -m run.install_dub --status
  if [ "$YES" = 0 ] && [ "$DRY" = 0 ]; then read -r -p "Install the overlay into the game now? [y/N] " a; [ "$a" = y ] || { echo "not installed"; return 0; }; fi
  run "$PY" -m run.install_dub --install
}

in_range() { # stage name -> 0 when it is selected
  local s="$1" i idx_s=-1 idx_from=0 idx_to=${#STAGES[@]}
  for i in "${!STAGES[@]}"; do [ "${STAGES[$i]}" = "$s" ] && idx_s=$i; [ -n "$FROM" ] && [ "${STAGES[$i]}" = "$FROM" ] && idx_from=$i; [ "${STAGES[$i]}" = "$THROUGH" ] && idx_to=$i; done
  [ -n "$ONLY" ] && { [ "$s" = "$ONLY" ]; return; }
  [ "$idx_s" -ge "$idx_from" ] && [ "$idx_s" -le "$idx_to" ]
}

[ "$DRY" = 1 ] && echo "DRY RUN: commands are only printed"
for s in "${STAGES[@]}"; do
  in_range "$s" || continue
  say "stage $s: ${DESC[$s]}"
  if [ "$s" = check ]; then stage_check || exit 1; else "stage_$s"; fi
done
echo; echo "rebuild finished (stages up to ${ONLY:-$THROUGH}). Dashboard: $PY -m run.tts_status"
