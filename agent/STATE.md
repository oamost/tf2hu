# STATE (2026-11-27 ~04:50 CET)

## 2026-11-27 04:50: FUT a hibatűrő lánc: `run/to_rvc_supervisor.sh` -> `run/to_rvc.sh` (log /tmp/to_rvc.log, markerek: state/to_rvc/*.done|*.failed, SUMMARY.txt+FINISHED a végén). 4-5. kör -> restore/reeval/gap_compact/besorolás -> RVC (beszélőnként sweep->batch->gate, fallbackkel). Mastering/kódolás/telepítés NEM indul (owner: az RVC végéig). Újraindítás: `(setsid nohup bash run/to_rvc_supervisor.sh >> /tmp/to_rvc.log 2>&1 &)` (resumable, egy példány: flock). 90 percenként watchdog automation ébreszt (30 óráig).

## Állapot (2026-11-26 ~17:35): SZÜNETEL (owner kérésére) - a Drama 3 újrapróba a 4. körben megállt
- A lánc leállítva, a GPU szabad, a félbehagyott klipek visszaállítva (restore_missing: 28 klip). Jó klip a szünetkor: 76,3 % (8907/11668); a 4. kör eddigi retake-jei még nincsenek verifikálva.
- 4. kör: kész a mann_brothers, heavy, scout, soldier, merasmus, administrator, demoman első 48 klipje (state/pause/round4_done_*.txt, 1246 klip). Hátra: demoman maradék, sniper, spy, engineer, medic, pauling, wheatley, blutarch, redmond, bombinomicon, pyro.
- FOLYTATÁS: `setsid nohup bash run/resume_repairs.sh > /tmp/resume_repairs.log 2>&1 &` - visszaállít, verifikálja a szünet előtti 4. körös retake-eket, folytatja a 4. kört (azokat nem ismétli), AZUTÁN lefut az 5. kör is (owner végleges döntése: mind az 5 kör kell, ROUNDS=5); a fix_loop záró lépései (pron_check + F5 pass 9) a végén futnak.
- Utána: restore_missing, reeval_verify, gap_compact az újrapróbázott klipekre (--redo hiányzik), záró besorolás; majd IV (`./rebuild.sh --only convert`), mastering (gyorsítás <= +20 %), kódolás, telepítés (owner jóváhagyás!), szúrópróba (`python -m run.tts_preview --per-speaker 5 --good-only`).
- Retake `FAILED rc=1` = néhány sor generation_limit_reached, ismert, nem hiba. Az 5. kör része a folytatásnak (a resume script a 4. kör után viszi).
- Hardver-szabály: VRAM ~22-23 GB, de az asztal reagálóképessége számít: nice 15, F5 <= 8 proc, Whisper 3 shard. Dashboard: `watch -n 15 .../python -m run.tts_status`.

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
