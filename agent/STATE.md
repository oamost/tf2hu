# STATE (2026-11-28 ~03:20 CET)

**HANDOFF: `agent/HANDOFF.md` (read it first): the review-wave loop, dashboard semantics, gotchas, next steps.**

## 2026-11-28 03:20: wheatley 1. kör LEZÁRVA (8 jó klip), a 2. kör FUT (17 klip, F5 jelöltekkel)
- 1. kör eredménye: 30-ból **8 klip jó** (0068, 0145, 0166, 0188, 0198, 0215, 0218, 0223 - zöld/sárga, a Whisper szerint rendben).
- **12 hurkoló klip visszaállítva** (0001, 0023, 0089, 0091, 0112, 0116, 0119, 0120, 0121, 0131, 0138, 0231): a `fixes` soruk törölve -> piros; az RVC újrakonvertálva. FIGYELEM: a `.rejected.wav` archívum korábbról létezett, ezért a visszaállított take NEM a tegnap esti, hanem egy régebbi (szintén hurkoló) take.
- **Két új védelem** (`5698a00`): `drop_looping` (jelölt szűrés) + `install_blocked` (ha MINDEN jelölt hurkol, nem telepít, a klip piros marad) + `APPLY_ONLY_IDS` szűrő a körökhöz; `gap_compact --only-ids` (`5698a00`).
- Tanulság: a `gap_compact` a wheatley „csendjein" nem segít (halk zaj, nem néma: 0110-nél 0,18 s), a vékonyság/hossz mérés helyett a Whisper-szöveg ismétlődése a biztos hurkolás-jel.
- 2. kör (fut): 17 klip = a 12 hurkoló + 0105 („megértelek"), 0154 („feltöltem"), 0204 („zsebben eh"), 0216 („sebesz"), 0227 („lappakodunk"). Szövegmódosítás 5 klipre (`wheatley.r2.text_overrides.tsv`), **also_f5 mind a 17-re** (`wheatley.r2.also_f5.txt`): az F5 nem hurkol, az RVC úgyis wheatley hangra konvertál.
- Log: `/tmp/apply_review_wheatley_r2.log`; indítás: `APPLY_ONLY_IDS=/tmp/wheatley_r2_ids.txt setsid nohup bash run/apply_review.sh wheatley 2 >> ... &`.

## 2026-11-27 17:30: wheatley review 1. kör indult (owner: 231 klip, 194 elfogad / 37 elutasít)
- Finalize: 194 klip zárolva, `finals-check wheatley`: 0 változás. Plan: 30 drama3 + 7 keep_original.

## 2026-11-27 16:35: RVC KÉSZ (mind a 17 beszélő, `state/to_rvc/FINISHED`, hiba nincs); a heavy review 3 körön át lezárult
- Heavy (nem-MvM): 749 klip véglegesítve (642 elfogadott + 107 angol marad), `finals-check`: 0 változás. A MvM klipek még nem voltak értékelve. Az owner most a TÖBBI beszélő review-jét csinálja.
- Folyamat egy review-hullámra (beszélőnként): az owner jelentése -> `python -m run.apply_review finalize --speaker X` (elfogadottak) -> a maradék elutasításra `plan` / szükség esetén `retext` (text_overrides: `state/review/fix_work/<s>.r<N>.text_overrides.tsv`, also_f5) -> `bash run/apply_review.sh <s> <kör>` (GPU kell) -> sárga -> újrahallgatás -> újra finalize.
- Tanulságok: F5 egyszavas <1 s sorokra csendet ad hosszkényszerrel (javítva); a Whisper-ítélet rövid kiabált szavakon megbízhatatlan; a vékonyság-mérték (300 Hz alatti energia) csak irányt mutat.
- Hátra az RVC után: voice isolator (csak ha mérhetően javít), mastering, kódolás, a többi beszélő review-ja, telepítés (owner jóváhagyás).
- A watchdog automation törölve (FINISHED).

## Az RVC-lánc (hibatűrő; lefutott)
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
