# Report ii1-rvc-dataset (README II.1)

New `mapping/rvc_dataset.py` (+ `tests/test_rvc_dataset.py`). Python: `/data/project/tf2hu/thirdparty/venv/bin/python`.
1) `-m pytest -q tests` -> **rc 0** (45 passed; 41 of them mine, the rest another task's tests).
2) `-m mapping.rvc_dataset --speaker heavy` -> **rc 0** ("this run: 1347 clips, 55.7 min, 0 converted, 25 short");
   `-m mapping.rvc_dataset --check --speaker heavy` -> **rc 0** ("check: heavy: 1299 train, 48 val clips", "check: OK").
3) `-m mapping.rvc_dataset` -> **rc 0** ("this run: 11358 clips, 502.5 min, 0 converted, 286 short, 25 duplicates");
   `-m mapping.rvc_dataset --check` -> **rc 0** (17 speakers, "check: OK"; ffprobe 48 kHz/mono on every wav, split re-derived).
Skipped speakers (no speech rows): bot_worker, hhh, monoculus, sfx. Output: `rvc/dataset/<speaker>/{train,val}/` + `index.tsv`.

| speaker | tr/val | min | speaker | tr/val | min | speaker | tr/val | min |
|---|---|---|---|---|---|---|---|---|
| administrator | 776/26 | 48.2 | demoman | 902/24 | 42.3 | merasmus | 810/26 | 70.5 |
| blutarch | 126/5 | 10.0 | engineer | 805/32 | 27.3 | pauling | 321/14 | 19.4 |
| bombinomicon | 59/3 | 6.1 | heavy | 1299/48 | 55.7 | pyro | 191/6 | 4.7 |
| mann_brothers | 25/3 | 5.7 | medic | 588/24 | 21.8 | redmond | 106/5 | 8.0 |
| scout | 1488/58 | 45.9 | sniper | 1183/28 | 38.6 | soldier | 1279/32 | 53.4 |
| spy | 841/17 | 32.2 | wheatley | 199/9 | 12.8 | - | - | - |

Val share 3.0-3.8 % per speaker (>=5 and <=5 % above 100 clips, 3 below); every source clip in exactly one split.
Per-speaker short/duplicate details and minutes: `state/rvc_dataset.json`. Idempotent: rerun converts 0 files.
