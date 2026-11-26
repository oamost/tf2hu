# STATE (2026-11-26 ~03:35 CET)

## Állapot (2026-11-26 ~10:00): fix_loop fut (Drama 3 újrapróba 2. kör); utána restore_missing, tábla-újraértékelés, mastering, IV
- README = teljes terv/szabályok/állás; docs/DONE.md = a kész feladatsorok. ~8200/11668 jó (70 %), ~3470 hibás.
- FUT: `bash run/fix_loop.sh` (log /tmp/fix_loop.log; SKIP_PRON=1 F5_JOBS=12 mellett indult). Utána KÖTELEZŐ: `python -m run.restore_missing --all` (retake elvitt klipek), tts_verify tábla újraértékelés (`nospace` szabály, 288 klip), gap_compact újra az újrapróbázott klipekre (`--redo` hiányzik).
- Kapu-hiányosság: egyetlen torzult szó átmegy (siker->sziker CER 0,2; 3 szavas WER 0,33). Terv: `pron_check` a JÓ klipekre is, torzult szó => F5. Még nincs megírva; owner jóváhagyás kell a futtatáshoz (Whisper+F5 ~1 óra).
- Kész, tesztelt (279 teszt), valódi GPU-futás nélkül: IV-VI kód (rvc_batch, speaker_sim [EER 22,9 %], rvc_gate, rvc_sweep, voice_isolator, mastering, encode_final, install_dub).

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
