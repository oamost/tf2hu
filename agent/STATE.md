# STATE (2026-11-28 ~03:30 CET)

**HANDOFF: `agent/HANDOFF.md` (read it first): the review-wave loop, dashboard semantics, gotchas, next steps.**

## 2026-11-28 03:30: wheatley - 212 klip VÉGLEGES, a 3. kör FUT (19 elutasított)
- Véglegesítve: 194 (1. hullám) + 7 angol (`keep_original`, rule=copy) + 11 új elfogadás = **212**; `finals-check wheatley`: 0 változás.
- A 2. kör félbeszakadt (az owner közben elfogadta a 0105/0154/0204/0227-et, a Drama 3 már felülírta a fájljaikat): a 17 érintett take visszaállítva (`cands/` + `_takes/review/`), `rvc_batch` 17/17 **skipped** (hash egyezik) -> a rögzített hash a helyes, hallott take-é.
- A 0105/0154 szövegét visszaállítottam a kör-1 változatra (a felvett hang a régi szöveggel készült): a korpusz és a hang nem térhet el (`d4c0845`).
- **3. kör (fut)**: mind a 19 elutasított (`/tmp/wheatley_r3_ids.txt`), `also_f5` mind a 19-re (`wheatley.r3.also_f5.txt`). Szövegmódosítás 2 klipre (`wheatley.r3.text_overrides.tsv`): 0081 (angolnak hallatszott) + 0216.
- A „csend van benne, vágni kell" (0001, 0125) NEM `gap_compact`: a szünetek halk zajok, nem digitális csend (0125-nél csak 1 s vágható) -> a javítás az F5, ami az eredeti hosszra céloz (39,7 s / 5,8 s).
- Log: `/tmp/apply_review_wheatley_r3.log`; indítás: `APPLY_ONLY_IDS=/tmp/wheatley_r3_ids.txt setsid nohup bash run/apply_review.sh wheatley 3 >> ... &`.
- Védelem (`5698a00`): `drop_looping` + `install_blocked` (ha minden jelölt hurkol, nem telepít) + `APPLY_ONLY_IDS`; `gap_compact --only-ids`.

## 2026-11-28 03:45: bombinomicon 1. kör - 55/62 VÉGLEGES, a 7 elutasított javítása sorban
- Finalize: **55 klip zárolva**, `finals-check bombinomicon`: 0 változás. Plan: 7 drama3.
- A 7 elutasított (0009, 0010, 0018, 0048, 0051, 0052, 0058): generikus „újra kell generálni", a 0058-nál „2x". Mérés: 0018 1,82x, 0051 2,03x, 0058 1,72x és low=0,007 (nagyon vékony) -> hurkolás/vékonyság.
- `also_f5` mind a 7-re (`bombinomicon.r1.also_f5.txt`); szövegváltozat nem kell (nincs kiejtési panasz). Indítás a wheatley 3. kör UTÁN (GPU): `APPLY_ONLY_IDS=/tmp/bombi_r1_ids.txt setsid nohup bash run/apply_review.sh bombinomicon 1 >> /tmp/apply_review_bombi_r1.log 2>&1 &`.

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
