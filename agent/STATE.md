# STATE (2026-11-24 ~15:40 CET)

## Fut: II. RVC-tanítás, minden beszélő (egyetlen aktív sor, owner döntés)
- Indult 15:22 CET: `sh run/rvc_all.sh` (run.rvc_train --workers 2, session `rvc-b10`). Becsült 25-30 óra; ETA a `run.rvc_status`-ban.
  Először: `pgrep -af run.rvc_train` + `python -m run.rvc_status` (a folyamat leválasztott, a session bezárását valószínűleg túléli).
- Leállás esetén: `RESUME=1 setsid nohup sh run/rvc_all.sh > /tmp/rvc_all.log 2>&1 &` (folytatás UNTESTED: az epoch ne 0-ról induljon).
- Beállítások: --target-steps 15000 (epoch 40..500 beszélőnként), batch 10, --cache-gpu 1, expandable_segments, VRAM ~22,7 GB, GPU ~99 %.
  batch 12 két jobbal OOM (scout/soldier így bukott el); batch 8 csak ~16 GB. Sorrend: heavy scout soldier merasmus administrator demoman
  sniper spy engineer medic pauling wheatley blutarch redmond bombinomicon pyro mann_brothers.
- Kimenet: rvc/models/<beszélő>/{model.pth,index.faiss,provenance.txt}; munka: thirdparty/rvc/logs/tf2hu_<beszélő>/ (kész után törölhető).

## Kész
- 0.1-0.6, I.1-I.6, II.1 (17 beszélő, 11358 klip, 502,5 perc; --check rc 0). I.5: unknown=0, 913 rvc_only, 146 copy, 11669 speech.
- Whisper ASR: state/english.tsv (11835 klip). A játékban nincs VO-felirat.
- III.1 Drama 3: referencia nélkül és referenciával igazolva (14 réteg 18,6 GB / 2,2x rt; 32 réteg ~10,5 GB lassabb; 24 réteg RVC mellett OOM).
- P.1: state/pilot/lines.tsv (10 Heavy-sor); pilot TTS a tts/heavy/**.wav alatt (prototípus: agent/notes/pilot_tts_prototype.py).
- RVC smoke (2 epoch) végigfutott: a lánc és az export működik. A modellminőség még NINCS mérve (II.4).

## Owner döntések
- II.5 (Pyro-vizsgálat) felesleges: nincs külön kezelés. Qwen marad leállítva (a VRAM-ot a Drama 3/Whisper/RVC kell).
- Horseman (hhh), Monoculus, robotok (bot_worker), sfx: NINCS RVC-modell, az eredeti klip változatlanul települ (rule=copy; speaker-szabályok a nonspeech_rules.tsv-ben).
- Egyszerre egy pipeline-lépéssor; nincs kézi meghallgatás (automatikus kapuk, P.3); RVC-ben legjobb minőség; RVC VRAM ~22-23 GB.
- Qwen leállítva az owner által; impl-local nem elérhető, csak impl-free (DeepSeek). Más lépés NEM indul, amíg az RVC fut.

## Teendő (az RVC-fázis után, sorban)
1. II.4 modell-ellenőrzés (automatikus: val klipek visszakonvertálása, beszélői hasonlóság, f0, Whisper-WER) - specet kell írni. II.5 megszűnt (owner): Pyro nem kap külön vizsgálatot; robot/hhh/monoculus = copy.
2. III.5 `agent/tasks/iii5-tts-batch.md` (kész spec, impl-free) + Whisper-visszaátírásos WER-kapu hozzáadása a speckhez; mann_brothers 28 sor slot-tagek (III.3).
3. IV.1-IV.3 RVC-konverzió + prozódia-mérés; V: `agent/tasks/v1-voice-isolator.md`; VI.x mastering spec még nincs.
4. P.3 QA-kapuk, P.4 skálázás. Ismert kockázat: rövid sorok hosszabbak a TTS-ben (HEAVY-0235: 0,9 s -> 1,2 s).

## Gotchák
- `pkill/pgrep -f` mintája a saját shell parancssorát is eltalálja (a tool shellje megöli magát): használj `[r]vc_train` alakú mintát, külön hívásban.
- Python: /data/project/tf2hu/thirdparty/venv/bin/python; RVC/Whisper: thirdparty/rvc_env/bin/python (torch cu118 is fut a kártyán).
