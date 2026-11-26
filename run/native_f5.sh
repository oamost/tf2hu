#!/bin/bash
# F5 with a NATIVE-Hungarian reference (state/fallback_ref/native_{imre,berta}.{wav,txt}, made with Piper) for
#   A) the pronunciation errors of failed clips  (state/pron_check/<speaker>.f5.txt)
#   B) the hidden ones that passed the gate     (state/pron_check/<speaker>.f5scan.txt)
# Pass 1 takes every listed clip (--redo: the earlier F5 passes used a Drama 3 reference); later passes (new seeds) only the clips
# whose newest Whisper transcript still differs from the text; after every pass the generic Whisper verifies and keeps the better take.
cd "$(dirname "$0")/.." || exit 1
PY=/data/project/tf2hu/thirdparty/venv/bin/python
RVC_PY=/data/project/tf2hu/thirdparty/rvc_env/bin/python
ALT_PY=/data/project/tf2hu/thirdparty/alt_tts_env/bin/python
SPEAKERS="${SPEAKERS:-heavy scout soldier merasmus administrator demoman sniper spy engineer medic pauling wheatley blutarch redmond bombinomicon pyro mann_brothers}"
SEEDS="${SEEDS:-21 22 23 24}"
F5_JOBS="${F5_JOBS:-8}"; WHISPER_JOBS="${WHISPER_JOBS:-3}"
export PYTORCH_CUDA_ALLOC_CONF=expandable_segments:True
STATE=/data/project/tf2hu/state
say() { echo "[$(date -Is)] $*"; }

# $1 = list suffix (f5 | f5scan), $2 = speaker -> /tmp/nat_next_<set>_<speaker>.txt: clips still not heard exactly
still_off() {
  $PY - "$1" "$2" <<'PYEOF'
import csv, sys
sys.path.insert(0, '/project/tf2hu')
from run.tts_verify import normalise
suffix, s = sys.argv[1], sys.argv[2]
listed = set(open(f'/data/project/tf2hu/state/pron_check/{s}.{suffix}.txt').read().split())
newest = {}
for r in csv.DictReader(open(f'/data/project/tf2hu/state/tts_verify/{s}.tsv'), delimiter='\t'):
    newest[r['id']] = r
ids = [i for i in sorted(listed) if i in newest and normalise(newest[i]['hyp_text']) != normalise(newest[i]['ref_text'])]
open(f'/tmp/nat_next_{suffix}_{s}.txt', 'w').write(''.join(i + '\n' for i in ids))
PYEOF
}

run_set() { # $1 = f5 | f5scan, $2 = seed
  local suffix="$1" seed="$2" scanflag=""
  [ "$suffix" = f5scan ] && scanflag="--scan"
  for s in $SPEAKERS; do [ -s "$STATE/pron_check/$s.$suffix.txt" ] && still_off "$suffix" "$s"; done
  printf '%s\n' $SPEAKERS | xargs -P "$F5_JOBS" -I{} sh -c \
    "[ -s /tmp/nat_next_${suffix}_{}.txt ] && $ALT_PY -m run.fallback_run --speaker {} $scanflag --redo --reference native --seed $seed --ids-file /tmp/nat_next_${suffix}_{}.txt --emit-ids /tmp/nat_ids_${suffix}_{}.txt 2>&1 | grep -E 'speaker=.*clips|REFUSED' | tail -1 || true"
  printf '%s\n' $SPEAKERS | xargs -P "$WHISPER_JOBS" -I{} sh -c \
    "[ -s /tmp/nat_ids_${suffix}_{}.txt ] && $RVC_PY -m run.tts_verify --speaker {} --max-attempts 99 --batch-size 8 --only-ids /tmp/nat_ids_${suffix}_{}.txt 2>&1 | grep -E '^speaker=|swapped' || true"
  rm -f /tmp/nat_ids_${suffix}_*.txt
}

# Step 0: bring the verify table and the files back in line. An F5 pass that was killed before its verification leaves an
# UNVERIFIED F5 take as the final file (the Drama 3 take sits in _takes/attempt<N>), and the next pass would then collide with
# that archive name and skip the clip. Verifying every listed clip once records the current take and keeps the better one.
sync_lists() {
  for s in $SPEAKERS; do cat "$STATE/pron_check/$s.f5.txt" "$STATE/pron_check/$s.f5scan.txt" 2>/dev/null | sort -u > "/tmp/nat_sync_$s.txt"; done
  printf '%s\n' $SPEAKERS | xargs -P "$WHISPER_JOBS" -I{} sh -c \
    "[ -s /tmp/nat_sync_{}.txt ] && $RVC_PY -m run.tts_verify --speaker {} --max-attempts 99 --batch-size 8 --only-ids /tmp/nat_sync_{}.txt 2>&1 | grep -E '^speaker=|swapped' || true"
}
say "step 0: verify the current takes of all listed clips"; sync_lists

for seed in $SEEDS; do
  say "native-reference F5 pass seed $seed: failed clips (pronunciation)"; run_set f5 "$seed"
  say "native-reference F5 pass seed $seed: hidden errors"; run_set f5scan "$seed"
done
say "native_f5 done"
