# STATE (2026-11-27 ~17:30 CET)

**HANDOFF: `agent/HANDOFF.md` (read it first): the review-wave loop, dashboard semantics, gotchas, next steps.** Claude -> DeepSeek handover at 16:45.

## 2026-11-27 17:30: wheatley review 1. kör FUT (owner átnézte mind a 231 klipet: 194 elfogad / 37 elutasít)
- Finalize: 194 klip zárolva, `finals-check wheatley`: 0 változás. Plan: 30 drama3 + 7 keep_original (a 7 angol már a `mapping/keep_original.tsv`-ban).
- Indítva: `setsid nohup bash run/apply_review.sh wheatley 1 >> /tmp/apply_review_wheatley_r1.log` (Drama 3, 30 klip x 3 seed).
- **Új védelem** (`7abadd4`): `apply_review.drop_looping` eldobja a hurkolt take-et (hossz > 1.6x az eredetihez, ha van értelmes jelölt); a wheatley elutasítások 17 klipjénél a take 2-12x hosszú volt (pl. WHEAT-0188: 1,8 s helyett 22,4 s).
- Szövegmódosítás 2 klipre (`wheatley.r1.text_overrides.tsv`): WHEAT-0166 „Szevasz” -> „Szia”/„Szevasz”/„Helló” (sévas-nak hangzott), WHEAT-0204 magyar átirat + 3 tag-változat (a take angolul szólt).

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
