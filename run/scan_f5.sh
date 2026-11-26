#!/bin/bash
# F5 for the hidden pronunciation errors that passed the gate (state/pron_check/<speaker>.f5scan.txt, from `run.pron_check --scan-ok`).
# Pass 1 takes every listed clip; later passes (new seeds) only the clips whose newest Whisper transcript still differs
# from the text; after each pass the generic Whisper verifies the new takes and keeps the better one (run.tts_verify).
cd "$(dirname "$0")/.." || exit 1
PY=/data/project/tf2hu/thirdparty/venv/bin/python
RVC_PY=/data/project/tf2hu/thirdparty/rvc_env/bin/python
ALT_PY=/data/project/tf2hu/thirdparty/alt_tts_env/bin/python
SPEAKERS="${SPEAKERS:-heavy scout soldier merasmus administrator demoman sniper spy engineer medic pauling wheatley blutarch redmond bombinomicon pyro mann_brothers}"
SEEDS="${SEEDS:-11 12 13 14}"
F5_JOBS="${F5_JOBS:-12}"; WHISPER_JOBS="${WHISPER_JOBS:-3}"
export PYTORCH_CUDA_ALLOC_CONF=expandable_segments:True
STATE=/data/project/tf2hu/state
say() { echo "[$(date -Is)] $*"; }

still_off() { # speaker -> /tmp/scan_next_<speaker>.txt: listed clips whose newest transcript is not exactly the text
  $PY - "$1" <<'PYEOF'
import csv, sys
sys.path.insert(0, '/project/tf2hu')
from run.tts_verify import normalise
s = sys.argv[1]
listed = set(open(f'/data/project/tf2hu/state/pron_check/{s}.f5scan.txt').read().split())
newest = {}
for r in csv.DictReader(open(f'/data/project/tf2hu/state/tts_verify/{s}.tsv'), delimiter='\t'):
    newest[r['id']] = r
ids = [i for i in sorted(listed) if i in newest and normalise(newest[i]['hyp_text']) != normalise(newest[i]['ref_text'])]
open(f'/tmp/scan_next_{s}.txt', 'w').write(''.join(i + '\n' for i in ids))
print(s, len(ids))
PYEOF
}

first=1
for seed in $SEEDS; do
  say "scan F5 pass seed $seed"
  if [ "$first" = 1 ]; then
    printf '%s\n' $SPEAKERS | xargs -P "$F5_JOBS" -I{} sh -c \
      "[ -s $STATE/pron_check/{}.f5scan.txt ] && $ALT_PY -m run.fallback_run --speaker {} --scan --seed $seed --emit-ids /tmp/scan_ids_{}.txt 2>&1 | grep -E 'speaker=.*clips|REFUSED' | tail -1 || true"
    first=0
  else
    for s in $SPEAKERS; do still_off "$s" > /dev/null; done
    printf '%s\n' $SPEAKERS | xargs -P "$F5_JOBS" -I{} sh -c \
      "[ -s /tmp/scan_next_{}.txt ] && $ALT_PY -m run.fallback_run --speaker {} --scan --redo --seed $seed --ids-file /tmp/scan_next_{}.txt --emit-ids /tmp/scan_ids_{}.txt 2>&1 | grep -E 'speaker=.*clips|REFUSED' | tail -1 || true"
  fi
  printf '%s\n' $SPEAKERS | xargs -P "$WHISPER_JOBS" -I{} sh -c \
    "[ -s /tmp/scan_ids_{}.txt ] && $RVC_PY -m run.tts_verify --speaker {} --max-attempts 99 --batch-size 8 --only-ids /tmp/scan_ids_{}.txt 2>&1 | grep -E '^speaker=|swapped' || true"
  rm -f /tmp/scan_ids_*.txt
done
say "scan_f5 done"
