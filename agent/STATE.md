# STATE (2026-11-27 ~12:35 CET)

## SZÜNETEL: az RVC-lánc (owner kérésére, a heavy review-javításáig)
- 14/17 beszélő kész (sniper, spy, engineer, medic, pauling, wheatley, blutarch, redmond is); hátra: bombinomicon (a sweep félbeszakadt), pyro, mann_brothers.
- Most fut: `bash run/apply_review.sh heavy` (log `/tmp/apply_review_heavy.log`): a heavy elutasításainak javítása (keep_original kész: 107 klip rule=copy; F5 jelöltek kész; Drama 3 jelöltek 61-63; utána select -> rvc -> record).
- FOLYTATÁS az RVC-lánccal, ha az apply_review kész: `rm state/to_rvc/PAUSED; (setsid nohup bash run/to_rvc_supervisor.sh >> /tmp/to_rvc.log 2>&1 &)` ÉS a watchdog `tools.automation.resume` (aut_21b2105ec001DBo6eS0KNIneyc, jelenleg szüneteltetve). Szólni az ownernek, hogy a heavy kész.

## Az RVC-lánc (hibatűrő; most szünetel)
- `run/to_rvc_supervisor.sh` -> `run/to_rvc.sh`, log `/tmp/to_rvc.log`, jelzőfájlok `state/to_rvc/` (`*.done`, `*.failed`, a végén `SUMMARY.txt` + `FINISHED`).
- Élő nézet: `watch -n 10 /data/project/tf2hu/thirdparty/venv/bin/python -m run.to_rvc_status` (RUN k/8 = sweep, RUN = konverzió).
- Újraindítás (folytatható, egy példány): `(setsid nohup bash run/to_rvc_supervisor.sh >> /tmp/to_rvc.log 2>&1 &)`.
- Állás: heavy, scout, soldier, merasmus kész (a nem-beszéd klipekkel együtt); az administrator sweep-je fut; 12 beszélő hátra. Beszélőnként ~25-40 perc (sweep ~10 + konverzió).
- 90 percenként a watchdog automation ébreszt (lejár ~2026-11-28 13:00); FINISHED esetén jelent és törli magát.
- A lánc az RVC végén megáll: mastering / kódolás / telepítés NEM indul (owner jóváhagyás kell).

## Kész (a lánc előtt)
- TTS (11 668 / 11 669 klip), Whisper-kapu, csendvágás (1581), hibabesorolás, F5 passok, **mind az 5 Drama 3 újrapróba-kör** (`state/pause/fix_loop_done`).
- Jó klip a Whisper-kapu szerint: 80,6 % (9408 / 11 668); hang: Drama 3 88 %, F5 12 %.
- Értékelő dashboard kész és tesztelt (`./review.sh`); a repó gyökere kitakarítva (`common/paths.py`, `requirements/`).

## Owner döntések (érvényesek)
- Az RVC-kapu KI van kapcsolva (a hallgatás szerint minden klip jó); a sweep MARAD (max. minőség). `RVC_GATE=1` visszakapcsolja.
- Egy RVC-sáv (`RVC_LANES=1`): két sáv CUDA OOM-ot okozott (sweep csúcs ~13 GB).
- Végső QA: az owner a legvégén, a dashboardon (elfogad / elutasít + megjegyzés); az elutasítottakat javítjuk.
- Mind az 5 retake-kör kellett (kész). Nincs pilot, nincs kézi meghallgatás a láncban; hhh, monoculus, robotok, sfx = copy; 913 nem-beszéd klip RVC-n megy át.
- Qwen leállítva; a GPU a pipeline-é. DeepSeek keret gyorsan kimerül (60 perc cooldown), olyankor Claude `general` alügynök.

## Tanulságok ebből a szakaszból
- 584 nem-beszéd sor üres azonosítóval csendben kimaradt az RVC-ből/masteringből -> `row_key` (NS-<sha1>) javította; a kész beszélők pótlása megtörtént (batch újrafuttatás).
- Az `rvc_sweep` csak teljes (>= 90 %) rácspontból írhat nyertest; az `rvc_batch` hash-kötött, a megváltozott klipeket újra konvertálja.
- A `gap_compact` archív név ütközése már nem hiba (`-k` utótag).

## Következő lépések
1. A lánc vége (`SUMMARY.txt`, `FINISHED`): a hibás lépések / beszélők (`*.failed`, `rvc_open_speakers.txt`) ellenőrzése.
2. Voice isolator CSAK ha az RVC-kimeneten mérhetően javít (`ISOLATE=1 ./rebuild.sh --only isolate`).
3. Mastering (gyorsítás <= +20 %): `./rebuild.sh --only master`; a kódolás: `--only package`; telepítés: csak owner jóváhagyással (`--install --yes`).
4. Végső QA a dashboardon; az elutasított klipek javítása (`state/review/rejected_<beszélő>.txt`).

## Nyitott
- A ±15 %-on kívüli LONG klipek (mastering időillesztés + needs_retake), ENGIN-0483 (F5-tel pótolható), a `different_words` osztály (2033 klip) tágabb kiejtési hiba lehet.
- `run.tts_status` "FUT" sora és a 5-6. lépés jelzése a retake utáni állapotot nem tükrözi pontosan (kozmetikai).

## Parancsok
- Python: `/data/project/tf2hu/thirdparty/venv/bin/python`; Whisper/RVC: `thirdparty/rvc_env/bin/python`; F5: `alt_tts_env`; hasonlóság: `gate_env`; isolator: `isolator_env`.
- Minták: `python -m run.rvc_preview --no-mvm --speaker heavy -n 10` (eredeti -> TTS -> RVC), `python -m run.tts_preview --per-speaker 5 --good-only`.
- pgrep/pkill -f mintája a saját shellt is eltalálja: `[r]vc_train` alakot használj, külön hívásban, vagy PID-del ölj.
