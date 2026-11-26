# STATE (2026-11-26 ~03:35 CET)

## Állapot (2026-11-26 ~11:35): TTS kész, Drama 3 újrapróba 3. kör fut (finish_repairs.sh), utána rendbetétel + IV
- A teljes terv/állás/szabály: README (1:1 az állapottal), docs/{REBUILD,ENVIRONMENT,DECISIONS,DONE}.md. Újraépítés: `./rebuild.sh --list|--dry-run`.
- FUT: `bash run/finish_repairs.sh` (log /tmp/finish_repairs.log): native F5 passes (kész) -> `fix_loop.sh` retake rounds 3-5. ~73,3 % jó (8557/11668), Drama3 89 % / F5 11 %.
- Utána: `restore_missing --all`, `reeval_verify`, `gap_compact` az újrapróbázott klipekre (--redo hiányzik), záró besorolás; majd IV (`./rebuild.sh --only convert`), mastering (gyorsítás <= +20 %), kódolás, telepítés (owner jóváhagyás!), szúrópróba.
- Hardver-szabály: VRAM ~22-23 GB, de az asztal reagálóképessége számít: nice 15, F5 <= 8 proc, Whisper 3 shard. Dashboard: `watch -n 15 .../python -m run.tts_status`.
- Kész, tesztelt (290+ teszt), valódi adaton még nem futott: IV-VI kód. A rebuild.sh --dry-run tesztelt; a teljes nulláról futás és az audio.cpp új gépi fordítása nem.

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
