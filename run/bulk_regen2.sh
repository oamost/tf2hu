#!/bin/bash
# Bulk regeneration round 2: every line the FULL tag review changed (state/review/emotion/changed_ids_full.txt) gets
# 3 fresh Drama 3 takes, each through RVC -> isolator -> mastering (apply_review.sh with APPLY_BULK_FILE, round 31).
# Resumable per speaker: $DATA/state/bulk_regen2/<speaker>.done.  No pack here (run/after_bulk.sh packs at the end).
set -u
ROOT=/project/tf2hu; DATA=/data/project/tf2hu; M=$DATA/state/bulk_regen2; mkdir -p "$M"; cd "$ROOT"
ROUND=${BULK2_ROUND:-31}
$DATA/thirdparty/venv/bin/python - "$M" <<'PY'
import sys, collections
from pathlib import Path
sys.path.insert(0, "/project/tf2hu")
from run.tts_batch import read_rows, row_key
m = Path(sys.argv[1])
full = Path("/data/project/tf2hu/state/review/emotion/changed_ids_full.txt")
ids = set(full.read_text().split()) if full.is_file() else set()
by = collections.defaultdict(list)
for r in read_rows(Path("/data/project/tf2hu/state/lines.tsv")):
    if row_key(r) in ids and r.get("rule") == "tts":
        by[r["speaker"]].append(row_key(r))
for s, l in by.items():
    (m / f"{s}.ids").write_text("".join(f"{i}\n" for i in sorted(l)))
print({s: len(l) for s, l in sorted(by.items())})
PY
for F in "$M"/*.ids; do
  [ -e "$F" ] || continue
  S=$(basename "$F" .ids)
  [ -f "$M/$S.done" ] && { echo "skip $S"; continue; }
  echo "[$(date '+%F %T')] START $S ($(wc -l < "$F") clips)"
  if APPLY_BULK_FILE="$F" bash run/apply_review.sh "$S" "$ROUND"; then date > "$M/$S.done"; else echo "FAILED $S"; exit 1; fi
done
echo "bulk regeneration round 2 finished"
