# STATE (2026-11-24, ~15:10 helyi)

## Kész
- 0.1-0.6, I.1-I.5 kész (I.5: unknown = 0; 985 rvc_only + 74 copy nem-beszéd, 11669 speech).
- Whisper ASR (`mapping/asr_english.py`, rvc_env python): `state/english.tsv` 11835 klip, 967 s, 8-11 GB VRAM. (A játékban nincs VO-felirat.)
- III.1 bizonyítva (referencia nélkül ÉS referenciával): Drama 3 18,6 GB VRAM (14 réteg), 2,2x valós idő egyedül.
  cpu_expert_layers 32: ~10,5 GB, ~0,7-0,9x valós idő (RVC mellett); 24 réteg RVC mellett OOM.
- II.2 lánc végigfut (smoke: preprocess -> f0 -> hubert -> train -> index -> export): RVC tanítás ~8,1 GB VRAM, ~1,5 perc/epoch (heavy, 1299 klip).
- P.1: `state/pilot/lines.tsv` (10 Heavy sor, angol ASR-szöveggel). Pilot TTS lefutott: `tts/heavy/**.wav` (10 klip, 50 s,
  32 réteg), prototípus-szkript: agent/notes/pilot_tts_prototype.py. Ismert kockázat: HEAVY-0235 (0,9 s eredeti -> 1,2 s).

## Fut (egyetlen aktív sor: II. RVC-tanítás, owner döntés: nincs párhuzamos pipeline-lépés)
- `/tmp/tf2hu_scripts/launch_rvc.sh <beszélők>` -> `run.rvc_train --workers 2`, session `rvc-b10`, napló: /tmp/tf2hu_scripts/rvc_all.log + state/log.txt.
  Paraméterek: `--target-steps 15000 --min-epochs 40 --max-epochs 500 --batch 10 --cache-gpu 1 --nproc 4 --fresh`,
  PYTORCH_CUDA_ALLOC_CONF=expandable_segments:True. VRAM 22,7 GB (2 job ~10-11 GB), GPU 99-100 %.
  Sorrend: heavy scout soldier merasmus administrator demoman sniper spy engineer medic pauling wheatley blutarch redmond bombinomicon pyro mann_brothers.
  Heavy 108 epoch, scout 103 epoch, ETA ~5 óra párban. batch 12 két jobbal OOM (scout/soldier elbukott), batch 10 stabil.
- Újraindítás: a kész beszélőt `rvc_train` kihagyja (dataset hash + súly egyezés), --force nélkül; a launch script --force-ot tartalmaz: kész modellre ELŐBB szedd ki.
- impl-free (II.1) kész, a tts-batch és v1-isolator specek NEM indultak el (várnak az RVC-fázis végéig).

## Teendő
1. RVC fázis végén: II.4 modell-ellenőrzés, II.5 Pyro/robot döntés. Utána IV.1.
2. QA-kapuk (P.3) specjei, VI.x mastering spec, mann_brothers slot-tagek (III.3).
