#!/bin/bash
# +2 variants (owner 2026-11-30) for EVERY clip that is not regenerated anyway (v1 finals first, then all others):
# the current take stays A, two new Drama 3 takes (B, C) each go through RVC -> isolator -> mastering
# (apply_review steps `drama3` + `extra` with APPLY_EXTRA_FILE, round 40 = takes 178/179).  Resumable per speaker.
# ids: state/extra_variants/<speaker>.ids (written by this script from the v1 backup DB minus bulk ids minus copy rows)
set -u
ROOT=/project/tf2hu; DATA=/data/project/tf2hu; M=$DATA/state/extra_variants; mkdir -p "$M"; cd "$ROOT"
T=$DATA/thirdparty; export PYTORCH_CUDA_ALLOC_CONF=expandable_segments:True
ROUND=${EXTRA_ROUND:-40}
$T/venv/bin/python - "$M" <<'PY'
import sqlite3, sys, glob, collections
from pathlib import Path
sys.path.insert(0, "/project/tf2hu")
from run.tts_batch import read_rows, row_key
m = Path(sys.argv[1])
con = sqlite3.connect("file:/data/project/tf2hu/state/backup_review_reset_20261130_0226/review.db?mode=ro", uri=True)
finals = {r[0] for r in con.execute("select clip_id from finals")}
redo = set()
for f in glob.glob("/data/project/tf2hu/state/bulk_regen*/*.ids"):
    redo |= set(Path(f).read_text().split())
full = Path("/data/project/tf2hu/state/review/emotion/changed_ids_full.txt")
if full.is_file():
    redo |= set(full.read_text().split())        # changed by the full tag review: they get 3 new takes (bulk round 2)
by = collections.defaultdict(list)
for r in read_rows(Path("/data/project/tf2hu/state/lines.tsv")):
    i = row_key(r)
    if i not in redo and r.get("rule") == "tts":
        by[r["speaker"]].append(i)
for s, ids in by.items():   # v1 finals first (owner's priority), then the rest
    ids = sorted(ids, key=lambda i: (i not in finals, i))
    (m / f"{s}.ids").write_text("".join(f"{i}\n" for i in ids))
print({s: len(i) for s, i in sorted(by.items())}, sum(len(i) for i in by.values()))
PY
for F in "$M"/*.ids; do
  S=$(basename "$F" .ids)
  [ -f "$M/$S.done" ] && { echo "skip $S"; continue; }
  echo "[$(date '+%F %T')] START $S ($(wc -l < "$F") clips)"
  for STEP in drama3 extra; do
    APPLY_EXTRA_FILE="$F" nice -n 15 $T/venv/bin/python -m run.apply_review $STEP --speaker "$S" --round "$ROUND" || { echo "FAILED $S $STEP"; exit 1; }
  done
  date > "$M/$S.done"
done
$T/venv/bin/python -m run.review_ready
echo "extra variants done"
