# STATE (2026-11-26 ~03:35 CET)

## Állapot (2026-11-26 ~11:45): SZÜNETEL (owner kérésére, a GPU kell neki) - a Drama 3 újrapróba a 3. körben megállt
- A lánc (finish_repairs/fix_loop/tts_batch) leállítva, a GPU szabad, a félbehagyott klipek visszaállítva (restore_missing: 24 heavy klip).
- FOLYTATÁS (ha az owner szól): `setsid nohup bash run/resume_repairs.sh > /tmp/resume_repairs.log 2>&1 &` - visszaállít, leellenőrzi a szünet előtt újrapróbázott klipeket
  (state/pause/round3_done_*.txt: mann_brothers 6, heavy 288), majd a fix_loop 3-5. kört viszi tovább (ezeket nem próbázza újra). A native F5 NEM fut újra.
- Állás a szünetkor: ~73,3 % jó (8557/11668), Drama3 89 % / F5 11 %. A 3. körből hátravan: heavy ~105 klip + 15 beszélő; majd 4., 5. kör (~6-7 óra összesen).
- A megszakított 3. kör a szünet előtti klipeket még nem verifikálta (a verify a kör végén fut): a resume script ezt pótolja.
- Hardver-szabály: VRAM ~22-23 GB, de az asztal reagálóképessége számít: nice 15, F5 <= 8 proc, Whisper 3 shard. Dashboard: `watch -n 15 .../python -m run.tts_status`.
- Kész, tesztelt (296 teszt), valódi adaton még nem futott: IV-VI kód. Újraépítés: `./rebuild.sh --list|--dry-run` (nulláról még nem futott végig).

## Owner döntések
- Egyszerre egy pipeline-lépéssor; nincs kézi meghallgatás (automatikus kapuk); nincs pilot/részhalmaz-benchmark; a hardvert ki kell használni.
- Kiejtési hiba = magyar szó angolos közelítéssel (siker->sziker, céltábla->széltábla), a Drama 3 korlátja: csak erre F5; csendvágott klipekre tilos az F5; minden más hiba Drama 3 újrapróba friss seeddel (max 5 kör).
- hhh, monoculus, robotok, sfx: copy; a 913 nem-beszéd rvc_only klip RVC-n megy át. Zepheniah (MB-0027/28) a sor saját hangján. TF2 hangcsere működik secure hivatalos szervereken is.
- Qwen leállítva; DeepSeek keret gyorsan kimerül (60 perc cooldown), olyankor Claude `general` alügynök (owner engedély).

## Parancsok
- Monitor: `watch -n 15 /data/project/tf2hu/thirdparty/venv/bin/python -m run.tts_status`; minták: `python -m run.tts_preview --per-speaker 5`.
- Python: `/data/project/tf2hu/thirdparty/venv/bin/python`; Whisper/RVC: `thirdparty/rvc_env/bin/python`; F5: `thirdparty/alt_tts_env/bin/python`; hasonlóság: `gate_env`; isolator: `isolator_env`.
- pgrep/pkill -f mintája a saját shellt is eltalálja: `[r]vc_train` alakot használj, külön hívásban.

## Nyitott
- A ±15 %-on kívüli LONG klipek (mastering időillesztés + needs_retake), 1 hiányzó sor (ENGIN-0483, F5-tel pótolható), a `different_words` osztály (2033 klip) tágabb kiejtési hiba is lehet: ha az F5 jól teljesít, a NEAR_MISS küszöb (0,65) lazítható.
