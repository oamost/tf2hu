#!/bin/bash
# Review-v2 bulk regeneration (GPU, after run/gpu_chain.sh): every line the line review changed (state/review/emotion/
# changed_ids.txt) plus every clip whose take is still F5 (F5 is abolished) gets 3 new Drama 3 takes, each through
# RVC -> isolator -> preview mastering (apply_review.sh steps with APPLY_BULK_FILE); the dashboard shows A/B/C.
# Resumable per speaker: $DATA/state/bulk_regen/<speaker>.done ; log /tmp/bulk_regen.log
set -u
ROOT=/project/tf2hu; DATA=/data/project/tf2hu; M=$DATA/state/bulk_regen; mkdir -p "$M"; cd "$ROOT"
ROUND=${BULK_ROUND:-30}   # a round of its own: v1 review rounds left d3_done_61..81 markers and old candidates
curl -fs http://127.0.0.1:8765/api/clips > "$M/clips.json" || { echo "dashboard not running"; exit 1; }
$DATA/thirdparty/venv/bin/python - "$M" <<'PY'
import json, sys, collections
from pathlib import Path
m = Path(sys.argv[1]); clips = json.loads((m / "clips.json").read_text())
changed = set()
for f in ("/data/project/tf2hu/state/review/emotion/changed_ids.txt", "/data/project/tf2hu/state/review/prescan_ids.txt"):
    if Path(f).is_file():
        changed |= set(Path(f).read_text().split())   # line-review changes + machine pre-scan hits (duplicated / English)
by = collections.defaultdict(set)
for c in clips:
    if c["rule"] == "tts" and (c["id"] in changed or c.get("engine") == "f5"):
        by[c["speaker"]].add(c["id"])
for s, ids in by.items():
    (m / f"{s}.ids").write_text("".join(f"{i}\n" for i in sorted(ids)))
print({s: len(i) for s, i in sorted(by.items())})
PY
for F in "$M"/*.ids; do
  S=$(basename "$F" .ids)
  [ -f "$M/$S.done" ] && { echo "skip $S"; continue; }
  echo "[$(date '+%F %T')] START $S ($(wc -l < "$F") clips)"
  if APPLY_BULK_FILE="$F" bash run/apply_review.sh "$S" "$ROUND"; then date > "$M/$S.done"; else echo "FAILED $S"; exit 1; fi
done
echo "bulk regeneration finished"
# new pack from final/ (regenerated clips included) and install; then refresh the dashboard measurements
T=$DATA/thirdparty; V=v9_$(date +%m%d%H%M)
cd "$DATA"
PYTHONPATH=$ROOT nice -n 15 $T/venv/bin/python -m run.preview_master --src $DATA/final --out out/preview/src_$V --jobs 12 && touch out/preview/src_$V/FROM_FINAL || exit 1
awk -F'\t' 'BEGIN{OFS="\t"} NR>1 && $NF=="copy"{$NF="tts"} {print}' state/lines.tsv > out/preview/lines_$V.tsv
PYTHONPATH=$ROOT nice -n 15 $T/venv/bin/python -m pipeline.encode_final --all --src-root out/preview/src_$V --input-root input --pack-root out/preview/pack_$V --lines out/preview/lines_$V.tsv --state out/preview/state_$V --jobs 12 || exit 1
PYTHONPATH=$ROOT $T/venv/bin/python -m pipeline.encode_final --check --pack-root out/preview/pack_$V --lines out/preview/lines_$V.tsv --state out/preview/state_$V || exit 1
mv out/preview/tf2hu_hungarian_vo out/preview/tf2hu_hungarian_vo_before_$V && mv out/preview/pack_$V out/preview/tf2hu_hungarian_vo
ln -sfn src_$V out/preview/src_current && ln -sfn src_${V}_table.tsv out/preview/src_current_table.tsv
GAME="/game/Steam/steamapps/common/Team Fortress 2/tf/custom"
if ! pgrep -f '[t]f_linux64' >/dev/null; then
  [ -d "$GAME/tf2hu_hungarian_vo" ] && mv "$GAME/tf2hu_hungarian_vo" "$DATA/out/preview/installed_backup_$V"
  cp -a out/preview/tf2hu_hungarian_vo "$GAME/" && echo "installed $V"
fi
cd "$ROOT"
$T/rvc_env/bin/python -m run.voice_metrics --jobs 6; $T/rvc_env/bin/python -m run.emotion_cues --jobs 6
$T/venv/bin/python -m run.word_flags; $T/venv/bin/python -m run.review_ready
echo "bulk regeneration + pack $V done"
