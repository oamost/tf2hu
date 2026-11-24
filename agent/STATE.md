# STATE (2026-11-24, ~15:10 helyi)

## Kész
- 0.1-0.6, I.1-I.5 kész (I.5: unknown = 0; 985 rvc_only + 74 copy nem-beszéd, 11669 speech).
- Whisper ASR (`mapping/asr_english.py`, rvc_env python): `state/english.tsv` 11835 klip, 967 s, 8-11 GB VRAM. (A játékban nincs VO-felirat.)
- III.1 bizonyítva (referencia nélkül ÉS referenciával): Drama 3 18,6 GB VRAM (14 réteg), 2,2x valós idő egyedül.
  cpu_expert_layers 32: ~10,5 GB, ~0,7-0,9x valós idő (RVC mellett); 24 réteg RVC mellett OOM.
- II.2 lánc végigfut (smoke: preprocess -> f0 -> hubert -> train -> index -> export): RVC tanítás ~8,1 GB VRAM, ~1,5 perc/epoch (heavy, 1299 klip).
- P.1: `state/pilot/lines.tsv` (10 Heavy sor, angol ASR-szöveggel). Pilot TTS lefutott: `tts/heavy/**.wav` (10 klip, 50 s,
  32 réteg), prototípus-szkript: agent/notes/pilot_tts_prototype.py. Ismert kockázat: HEAVY-0235 (0,9 s eredeti -> 1,2 s).

## Fut
- RVC heavy tanítás (30 epoch): `run.rvc_train heavy --session heavy-30e`, napló /tmp/tf2hu_scripts/rvc_heavy.log + state/log.txt.
- impl-free: II.1 `mapping/rvc_dataset.py` (agent/tasks/ii1-rvc-dataset.md). Heavy dataset kész (1299 train), többi készül.
  Utána sorban: agent/tasks/iii5-tts-batch.md, agent/tasks/v1-voice-isolator.md (specek megírva, commitolva).

## Teendő
1. II.1 kész -> én újraellenőrzöm (pytest, --check) -> README II.1 kész; commit worker munkája.
2. Heavy RVC kész -> IV.1 egy klip (pilot TTS-ből) `pipeline/rvc_convert.py`-val; VI.x mastering spec (még nincs).
3. Több beszélő RVC tanítás párhuzamosan: 2 egyszerre (2x8 GB); Drama 3 (14 réteg) csak RVC nélkül/18,6 GB.
4. QA-kapuk (P.3): tts WER (Whisper), rvc hasonlóság/f0, isolator dinamika - specek még nincsenek; NINCS kézi meghallgatás (owner döntés).
5. mann_brothers 28 sor (`<redmond>` slot tag) a Request.problems() szerint érvénytelen: III.3 nyitott.
6. VRAM-tervezés: RVC előfeldolgozás (~2,7 GB) átfedhet Drama 3-mal (18,6 GB); tanítás (8 GB) + Drama 3 (32 réteg, 10,5 GB) is elfér.
