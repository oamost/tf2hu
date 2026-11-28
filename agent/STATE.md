# STATE (2026-11-28 ~17:30 CET)

**HANDOFF: `agent/HANDOFF.md` (read first): the review-wave loop, dashboard semantics, gotchas, next steps.**

## 2026-11-28 17:30: hullám 3 kész, engineer review feldolgozva, 4. HULLÁM ELKÉSZÜLT
- **Hullám 3 LEFUTOTT (14:53, rc=0):** medic r3 8/8, spy r2 103/105, redmond r1 59/60.
  - **SPY-0354/0551 „no candidates”** → ok kifogva + javítva: a `nonspeech_rules.tsv` nevetés-regex `rule=rvc_only`-t
    adott nekik → új `mapping/speech_overrides.tsv` mechanizmus (owner override → `rule=tts`; a keep_original ver rajta;
    a hash-tábla és a build-report figyeli) → a D3 most referencia nélkül szintetizálja (nincs angol sor; az RVC adja vissza a hangot). pytest 324.
  - **REDMO-0111 install_blocked** (minden jelölt hurl, best ratio 1.90) → owner: „újra kell generálni” → r2-ben D3+F5 backup (PIROS).
- **Engineer = ÚJ speaker** (961 sor, infra teljes): 291 accept / 369 reject. A rejectekből 124 = keep_original
  (`keep` lefutott: keep_original.tsv +124 → 410 sor), a többi a 4. hullámba.
- **Finalize:** engineer **415** (291 accept + 124 keep), medic +5 (→ **525**), spy +57 (→ **635**), redmond +35 (→ **86**).
  `finals-check`: 0/0/0/0.
- **Állandó retextek (commit 920efbb):** engineer: 0133/0134/0135 le→lent!, 0161/0310/0332 szanitéc→doki,
  0364 „Szapper a roboton!” → **„Mentesítő a roboton!”** (owner: a szapper hivatalos wiki-neve a „mentesítő”);
  SPY-0726 „Haha! Igen!” → „Ha ha! Igen!” (rebuild + check OK).
  FIGYELEM: az MVM-variánsok (ENGIN-0493/0494/0495/0521/0660) még a régi „le”/„szanitéc” szöveggel vannak (nincs még verdictjük).
- **4. hullám ELKÉSZÜLT (engineer r1 + spy r3 + redmond r2 + medic r4):**
  - **engineer r1 (245 D3 a61–63):** első hullám; 0284/0462 (owner: újragenerálni), 5 „angolt hallom” (0122/0123/0294/0373/0805) = sima D3.
  - **spy r3 (48 D3 a67–69):** benne a SPY-0354/0551 (most már szintetizálható) + SPY-0726 (retext megvan, +F5 s49–52: `spy.r3.also_f5.txt`).
  - **redmond r2 (25 D3 a64–66):** 0013/0019/0023/0111 +F5 s45–48 (`redmond.r2.also_f5.txt`).
  - **medic r4 (3 D3 a70–72):** MEDIC-0163/0246/0276 (a 0303-ot az owner elfogadta → nem a hullámba).
  - Id-listák: `/tmp/{engineer_r1,spy_r3,redmond_r2,medic_r4}_ids.txt` — a finalize utáni plan és a listák tökéletesen egyeznek (245/48/25/3, keep=0).
- **Runner ELKÉSZÜLT:** `/tmp/run_wave_eng1_sp3_rd2_med4.sh` (bash -n OK): GPU-wait ≤15 min, engineer→spy→redmond→medic,
  `trap EXIT → llm-control start`, log `/tmp/wave_eng1_sp3_rd2_med4.log`, marker `/tmp/wave_eng1_sp3_rd2_med4.done`.

## Owner döntések (érvényesek)
- RVC-kapu KI; sweep MARAD; `RVC_LANES=1`; egy GPU-lépés egyszerre; `nice -n 15`.
- Mastering/kódolás/telepítés CSAK owner jóváhagyással; végső QA a legvégén.
- Véglegesítést csak a LLM; elfogadott klipet soha nem érünk; owner elutasítása ver a Whisper-kapunál.
- Qwen-szerver: GPU-hullámhoz owner állítja le (más terminálból); a runner újjaindítja.
- ENGIN-0364: a szapper helyett „mentesítő” (hivatalos név); ENGIN-0284/0462: újragenerálni.

## Gotcha-k
- `install_blocked` (minden jelölt hurl): ÚJ fix-sor NINCS, de a RÉGIBB kör fix-sora megmarad a DB-ben → a klip PIROS,
  a sárga listából kiesik → KÜLÖN jelezni az ownernek! (MEDIC-0303, REDMO-0111)
- `select` log: „installed N takes” = az N work-id (skip-ekkel együtt!); a ténylegesen telepítetteket a „recorded M fixes” mutatja.
- A `verdicts`/`fixes` LEFT JOIN-ból számolt „blocked” lista a soha nem futott hullámú rejecteket is blokkoltnak mutatja.
  A valódi blokkoltak a wave log „every candidate loops” sorából jönnek ki.
- `APPLY_ONLY_IDS` a d3/f5/select/rvc/record lépésekre szűkít; a keep lépés MIND a keep_original-t feldolgozza. Keep-et finalize ELŐTT alkalmazni.
- `classify()`: „angol+maradjon” → keep_original; „drama” → drama3 (előbb, mint a „tag” szabály!).
- `speech_overrides.tsv`: owner override → `rule=tts` (D3 angol nélkül referencia nélkül szintetizál); a keep_original ver rajta;
  a build bejelenti a typo-s path-et (nem kitalál).
- `/tmp` rebooton törlődik: id-listák + runner újrakészítendő review.db + plan.json-ból. Körök: r1=a61-63/s41-44, r2=a64-66/s45-48,
  r3=a67-69/s49-52, r4=a70-72/s53-56.
- `/audio` most `no-store`: ha mégis „régi” hang: hard refresh.
- A `select` WER>1 take-t is telepíthet, ha minden más hurl; „2x hangzik el” megjegyzés = hurok → +F5 backup.

## Következő lépések
1. **Owner indítja a hullámot** (más terminál): `llm-control stop` majd
   `setsid nohup bash /tmp/run_wave_eng1_sp3_rd2_med4.sh >/tmp/wave_eng1_sp3_rd2_med4.nohup 2>&1 &`
   (engineer r1 245, spy r3 48, redmond r2 25, medic r4 3; ~321 klip, pár óra).
2. Hullám után: `python -m mapping.lines` rebuild + `--check`; wave log ellenőrzése (install_blocked-ek!); fixes/dash ellenőrzés.
3. Owner újrahallgatja a sárgákat → LLM finalize + következő kör vagy kész. (Az engineernek még ~300 sor verdictje hiányzik.)
4. Minden beszélő után: mastering → kódolás → telepítés (owner jóváhagyás), végső QA.

## Parancsok
- Python: `/data/project/tf2hu/thirdparty/venv/bin/python`; UI-teszt: `PLAYWRIGHT_BROWSERS_PATH=thirdparty/pw_browsers thirdparty/pw_env/bin/python`.
- Hullám kézzel: `APPLY_ONLY_IDS=<ids> bash run/apply_review.sh <speaker> <round>`.
- Dashboard: http://127.0.0.1:8765/ (él); RVC-állás: `python -m run.to_rvc_status`.
