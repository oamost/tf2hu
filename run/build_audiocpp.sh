#!/bin/bash
# Build audio.cpp (the Drama 3 inference engine) from source and lay it out the way the project expects.
# There is no binary download: the engine is built locally and pinned by hash (run/audiocpp_pins.py).
# UNTESTED on a fresh machine (the development build was done by hand with exactly these flags).
#   bash run/build_audiocpp.sh [--dry-run]
# Env: TF2HU_DATA (data root), CUDA_HOME (default /opt/cuda), CUDA_ARCH (86 = RTX 30xx), JOBS (default 8).
set -euo pipefail
cd "$(dirname "$0")/.." || exit 1
DRY=0; [ "${1:-}" = "--dry-run" ] && DRY=1
DATA="${TF2HU_DATA:-/data/project/tf2hu}"; THIRD="$DATA/thirdparty"
TAG=v0.9.6; COMMIT=04a37f2e80ff2dbcdd84cc67848a970bd02a73e0
REPO_URL=https://github.com/0xShug0/audio.cpp.git
CUDA_HOME="${CUDA_HOME:-/opt/cuda}"; CUDA_ARCH="${CUDA_ARCH:-86}"; JOBS="${JOBS:-8}"
SRC="$THIRD/tmp/audiocpp-src"; BUILD="$THIRD/tmp/audiocpp-build"
OUT="$THIRD/audio.cpp-drama3"; RUNTIME="$THIRD/audio.cpp-bin/runtime"
run() { echo "+ $*"; [ "$DRY" = 1 ] || "$@"; }

for tool in git cmake ninja gcc; do command -v "$tool" >/dev/null || { echo "missing: $tool (Arch: pacman -S git cmake ninja gcc)"; exit 1; }; done
[ -x "$CUDA_HOME/bin/nvcc" ] || { echo "missing nvcc at $CUDA_HOME/bin/nvcc (install the CUDA toolkit, version 13.x was used; set CUDA_HOME)"; exit 1; }
echo "build audio.cpp $TAG ($COMMIT) -> $OUT   cuda=$CUDA_HOME arch=$CUDA_ARCH jobs=$JOBS"

if [ ! -d "$SRC/.git" ]; then
  run mkdir -p "$THIRD/tmp"
  run git clone --depth 1 --branch "$TAG" "$REPO_URL" "$SRC"
fi
if [ "$DRY" = 0 ]; then
  head=$(git -C "$SRC" rev-parse HEAD)
  [ "$head" = "$COMMIT" ] || { echo "source is at $head, expected $COMMIT: refusing to build"; exit 1; }
  [ -f "$SRC/external/ggml/CMakeLists.txt" ] || git -C "$SRC" submodule update --init --depth 1 external/ggml
  [ -f "$SRC/external/ggml/CMakeLists.txt" ] || { echo "external/ggml is missing"; exit 1; }
fi

run cmake -S "$SRC" -B "$BUILD" -G Ninja -DCMAKE_BUILD_TYPE=Release \
  -DAUDIOCPP_MODEL_SET=full -DENGINE_ENABLE_CUDA=ON -DENGINE_ENABLE_CUDA_GRAPHS=ON -DENGINE_ENABLE_OPENMP=ON \
  -DENGINE_ENABLE_VULKAN=OFF -DENGINE_BUILD_TESTS=OFF -DENGINE_BUILD_EXAMPLES=OFF \
  -DAUDIOCPP_BUILD_NATIVE_MODEL_MANAGER=OFF -DCMAKE_CUDA_COMPILER="$CUDA_HOME/bin/nvcc" \
  -DCMAKE_CUDA_ARCHITECTURES="$CUDA_ARCH"
run cmake --build "$BUILD" -j "$JOBS"

run mkdir -p "$OUT/app" "$OUT/model_specs" "$RUNTIME"
run cp "$BUILD/bin/audiocpp_cli" "$BUILD/bin/audiocpp_server" "$OUT/app/"
run cp "$SRC/model_specs/fish_drama3.json" "$OUT/model_specs/"   # not embedded in the binary: must stay next to app/
for lib in libcudart.so.13 libcublas.so.13 libcublasLt.so.13 libcufft.so.12; do
  run cp -L "$CUDA_HOME/targets/x86_64-linux/lib/$lib" "$RUNTIME/$lib"
done

PYBIN="$THIRD/venv/bin/python"; [ -x "$PYBIN" ] || PYBIN=python3
if [ "$DRY" = 0 ]; then
  "$PYBIN" -m run.audiocpp_pins --write
  LD_LIBRARY_PATH="$RUNTIME" "$OUT/app/audiocpp_cli" --help >/dev/null && echo "audiocpp_cli --help ok"
fi
echo "done: bootstrap --check now compares against the new pins.json"
