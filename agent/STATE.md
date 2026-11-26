# STATE (2026-11-26 ~03:30 CET)

## Állapot: III TTS szintézis kész (11 668/11 669), minőségjavítás folyik (csendvágás -> F5 fallback), utána IV RVC-konverzió
- README "Munkafolytatás" tartalmazza a teljes tervet és a parancsokat; ez a fájl a pillanatnyi részlet.
- Whisper-kapu (hosszfüggő küszöb): 6167 ok / 5501 bad. Drama 3 újrapróba körönként csak 13-32 %-ot javít => az újrapróba-kör kikerült a láncból (owner: kiejtési hiba a modell korlátja).
- 1. csendvágás: `python -m pipeline.gap_compact --all` LEFUTOTT (1351 klip, sidecar `state/gap_compact/*.tsv`, régi take: `<wav dir>/_takes/<stem>.attempt<K-1>.wav`);
  a Whisper-újraellenőrzés (`run.tts_verify --only-ids /tmp/gap_ids/<speaker>.txt`) FUT háttérben: `/tmp/tf2hu_scripts/verify_gap.sh` (kimenet /tmp/tf2hu_scripts/verify_gap.out, végén `ALLDONE`).
  Ha elveszne a /tmp: az ids = a sidecar sorai, ahol `attempt` == a beszélő verify-táblájának következő próbaszáma (gap_compact.next_attempt).
- 2. F5-fallback: impl-free (DeepSeek) építi `run/fallback_run.py` (spec: agent/tasks/iii9-fallback-tts.md); szabályok: a `state/gap_compact/*.tsv`-ben lévő klipekre TILOS; célhossz = eredeti hossz; referencia = a beszélő egy `ok` klipje; klipenként a jobb take marad (`tts_verify --only-ids`).
  A teljes futást a parent indítja a smoke után. A GPU szabad, a játék maradjon zárva.
- 3. Utána: mastering (`pipeline/mastering.py`: +-8 % auto, +-15 % határ), IV RVC (`rvc_sweep` -> `rvc_batch` -> `rvc_gate`), V isolator ha mérhetően javít, VI `encode_final` -> `run.install_dub` (owner jóváhagyás a telepítés előtt), szúrópróba.
- Kész, tesztelt (229 teszt), valódi GPU-futás nélkül: IV-VI kód (rvc_batch, speaker_sim [EER 22,9 % => beszélői átlagkapu], rvc_gate, rvc_sweep, voice_isolator, mastering, encode_final, install_dub).

## Parancsok
- Monitor: `watch -n 15 /data/project/tf2hu/thirdparty/venv/bin/python -m run.tts_status` (verified/ok/bad/medián wer, stage). Minták: `python -m run.tts_preview --per-speaker 5`.
- Python: `/data/project/tf2hu/thirdparty/venv/bin/python`; Whisper/RVC/torch: `thirdparty/rvc_env/bin/python`; hasonlóság: `thirdparty/gate_env`; isolator: `thirdparty/isolator_env`.
- pgrep/pkill -f mintája a saját shellt is eltalálja: `[r]vc_train` alakot használj, külön hívásban.

## Owner döntések
- Egyszerre egy pipeline-lépéssor; nincs kézi meghallgatás (automatikus kapuk); nincs pilot/részhalmaz-benchmark (teljes halmazon dolgozunk).
- hhh, monoculus, robotok, sfx: copy (nincs RVC); a 913 nem-beszéd `rvc_only` klip RVC-n megy át. II.4, II.5 megszűnt. Zepheniah (MB-0027/28) a sor saját hangján. Max. újrapróba 5 volt, de a kör megszűnt.
- Hosszas belső csendű klipekre tilos a fallback: csak csendvágás. Fallback = F5-TTS (owner tapasztalata). TF2 hangcsere működik secure hivatalos szervereken is.
- Qwen leállítva; DeepSeek ingyenes kerete gyorsan kimerül (60 perc cooldown), olyankor Claude `general` alügynökök (owner engedély).

## Nyitott
- A ±15 %-on kívüli LONG klipek (4296 klip, csak ~489 javul csendvágástól): mastering időillesztés + F5 célhossz; a maradék `needs_retake` döntés a mastering után.
- 1 sor véglegesen hiányzik (ENGIN-0483, "Teleport épül."): a motor nem tud hangot adni rá; F5 fallbackkel pótolható.
