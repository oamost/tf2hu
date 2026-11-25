# STATE (2026-11-24 ~15:40 CET)

## Állapot (2026-11-25 16:45 CET): RVC kész (17/17), a GPU szabad. Következő: III. Drama 3 TTS
- Az owner KILÖVI a játékot a III. előtt: indítás előtt kérdezz rá, és `nvidia-smi` < ~2 GB. Qwen leállítva marad.
- Kész és tesztelt kód (75 teszt), valódi GPU-futás még NEM volt: `run/tts_batch.py` (+`pipeline/two_voice.py`), `run/tts_verify.py`.
- Első lépések: pilot (heavy, state/pilot/lines.tsv) `run.tts_batch`; mann_brothers MB-0001 és MB-0027 `--only-ids` (a `<|speaker:N|>` utáni [tag] elfogadása?);
  tts_verify a pilot klipeken (Whisper egyedül fut, ~9,6 GB); majd teljes TTS beszélőnként (14 réteg ~19 GB, ~2,2x rt).
- mann_brothers: `<redmond>/<blutarch>` -> `<|speaker:0/1|>`, két egyhangú referencia; Zepheniah (MB-0027/28) a sor saját hangján (owner).

## Kész
- 0.1-0.6, I.1-I.6, II.1 (17 beszélő, 11358 klip, 502,5 perc; --check rc 0). I.5: unknown=0, 913 rvc_only, 146 copy, 11669 speech.
- Whisper ASR: state/english.tsv (11835 klip). A játékban nincs VO-felirat.
- III.1 Drama 3: referencia nélkül és referenciával igazolva (14 réteg 18,6 GB / 2,2x rt; 32 réteg ~10,5 GB lassabb; 24 réteg RVC mellett OOM).
- P.1: state/pilot/lines.tsv (10 Heavy-sor); pilot TTS a tts/heavy/**.wav alatt (prototípus: agent/notes/pilot_tts_prototype.py).
- II.2-II.3: mind a 17 RVC-modell exportálva (model.pth ~57 MB, index.faiss 43-627 MB). A minőséget a IV.3 kapu méri a magyar TTS-klipeken (II.4 megszűnt).

## Owner döntések
- II.5 (Pyro-vizsgálat) felesleges: nincs külön kezelés. Qwen marad leállítva (a VRAM-ot a Drama 3/Whisper/RVC kell).
- Horseman (hhh), Monoculus, robotok (bot_worker), sfx: NINCS RVC-modell, az eredeti klip változatlanul települ (rule=copy; speaker-szabályok a nonspeech_rules.tsv-ben).
- Egyszerre egy pipeline-lépéssor; nincs kézi meghallgatás (automatikus kapuk, P.3); RVC-ben legjobb minőség; RVC VRAM ~22-23 GB.
- Qwen leállítva az owner által; impl-local nem elérhető, csak impl-free (DeepSeek). Más lépés NEM indul, amíg az RVC fut.

## Teendő (az RVC-fázis után, sorban)
1. III.5 `agent/tasks/iii5-tts-batch.md` (kész spec, impl-free) + Whisper-visszaátírásos WER-kapu hozzáadása; mann_brothers 28 sor slot-tagek (III.3). II.4 és II.5 megszűntek (owner): nincs külön RVC-modell-ellenőrzés, a kapu a IV.3 (hasonlóság, WER, f0 a magyar TTS-klipeken).
2. IV.1-IV.3 RVC-konverzió + prozódia-mérés; V: `agent/tasks/v1-voice-isolator.md`; VI.x mastering spec még nincs.
3. P.3 QA-kapuk, P.4 skálázás. Ismert kockázat: rövid sorok hosszabbak a TTS-ben (HEAVY-0235: 0,9 s -> 1,2 s).

## Gotchák
- `pkill/pgrep -f` mintája a saját shell parancssorát is eltalálja (a tool shellje megöli magát): használj `[r]vc_train` alakú mintát, külön hívásban.
- Python: /data/project/tf2hu/thirdparty/venv/bin/python; RVC/Whisper: thirdparty/rvc_env/bin/python (torch cu118 is fut a kártyán).
