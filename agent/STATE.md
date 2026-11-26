# STATE (2026-11-26 ~03:35 CET)

## Állapot: III szintézis kész; hibajavítás (fix_loop) indul; utána IV RVC-konverzió
- A README "Munkafolytatás" és "Futtatási szabályok" a teljes terv/szabálykönyv. SZABÁLY: a hardvert mindig ki kell használni (VRAM ~22-23 GB, GPU ~100 %): kevés VRAM-ú folyamatból több párhuzamosan (Whisper batch 8 x3, F5 x6); Drama 3 (21 GB) egyedül.
- Whisper-kapu: 6228 ok / 5440 bad. Besorolás kész (`state/pron_check/`): 1115 zaj (elfogadva), 960 kiejtési hiba -> F5 (`<speaker>.f5.txt`), 3365 egyéb -> Drama 3 újrapróba (`<speaker>.retake.txt`).
- KÖVETKEZŐ: `SKIP_PRON=1 setsid nohup bash run/fix_loop.sh > /tmp/fix_loop.log 2>&1 &` (F5 4 seed, 6 proc + Whisper 3 shard; majd Drama 3 retake max 5 kör; záró besorolás). Figyelem: a retake kör a Drama 3-mal 21 GB-ot foglal, addig Whisper nem fér mellé.
- Csendvágás (gap_compact) kész (1351 klip); az újrapróbázott klipekre újra kell futtatni mastering előtt: `--redo` opció még nincs (a sidecar azonosító szerint kihagy).
- Kész, tesztelt (277 teszt), valódi GPU-futás nélkül: IV-VI kód (rvc_batch, speaker_sim, rvc_gate, rvc_sweep, voice_isolator, mastering, encode_final, install_dub).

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
