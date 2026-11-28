# STATE (2026-11-28 ~14:30 CET)

**HANDOFF: `agent/HANDOFF.md` (read first): the review-wave loop, dashboard semantics, gotchas, next steps.**

## 2026-11-28 14:30: medic+spy+redmond review feldolgozva, KÖVETKEZŐ HULLÁM ELKÉSZÜLT
- **Hullám LEFUTOTT (07:55, rc=0)** medic r2 + spy r1: medic 32 fix (MEDIC-0288 → **F5 s46 nyert**, accept;
  **MEDIC-0303 MIND hurok → install_blocked, PIROS**, r1-es F5-s43 fix-sorja maradt a DB-ben → a sárga listából kiesik, KÜLÖN jelezni!),
  spy 34 fix. Log `/tmp/wave_medic_r2.log`, marker `.done`.
- **redmond = Redmond Mann** (Halloween, REDMO-####, 111 klip) — eddig nem review-zott speaker; az owner most lefuttatta.
  Infra teljes: 111 converted wav, sweep/gate/batch done, rvc_params/redmond.json.
- **Finalize (owner report után):** medic +25 (→ **520**), spy +268 (→ **578**, ebből 8 új keep_original,
  ami az ELŐBB lefutott `keep` lépésként: keep_original.tsv +8 → 286 sor), redmond +51. `finals-check`: 0/0/0.
  Finals: blutarch 132, bombinomicon 62, heavy 763, mann_brothers 28, medic 520, redmond 51, spy 578, wheatley 231.
- **Következő hullám ELKÉSZÜLT (medic r3 + spy r2 + redmond r1):**
  - **medic r3 (8):** 0143/0163/0242/0246/0276/0563/0589 („újra kell generálni”) + **0303 „drama 3-al”** → +F5 s49–52
    (D3 kétszer is hurcolt rajta: r1, r2 → `fix_work/medic.r3.also_f5.txt`). Id: `/tmp/medic_r3_ids.txt`.
  - **spy r2 (105 D3 a64–66):** 2 retext (SPY-0882/0883: „gúnyos tag” → `[sarcastic]`, `fix_work/spy.r2.text_overrides.tsv`);
    SPY-0011/0726 „magyar átiratból” = sima D3. 8 keep_original a hullám ELŐTT alkalmazva+finalizálva. Id: `/tmp/spy_r2_ids.txt`.
  - **redmond r1 (60 D3 a61–63):** REDMO-0013/0019/0023 („2x hallatszódik pedig 1x kellene”) +F5 s41–44
    (`fix_work/redmond.r1.also_f5.txt`); REDMO-0059 („vágni kell - csendes rész a végén”) = sima D3 friss take. Id: `/tmp/redmond_r1_ids.txt`.
- **Runner ELKÉSZÜLT:** `/tmp/run_wave_med3_sp2_rd1.sh` (bash -n OK): GPU-wait ≤15 min, medic r3 → spy r2 → redmond r1,
  `trap EXIT → llm-control start`, log `/tmp/wave_med3_sp2_rd1.log`, marker `/tmp/wave_med3_sp2_rd1.done`.
- Hullám után rebuild: `python -m mapping.lines` (0 sor diff) + `--check: OK`; spy retext commit (`translation/spy.tsv`).

## 2026-11-28 07:50: re-review feldolgozva (medic r1 sárgák + spy 76 keep + blutarch kész)
- Finalize: medic 44, blutarch 1 (BLUTA-0104, F5 s49 → blutarch 132/132 KÉSZ), spy 310. Szaniték-ügy FELOLDVA (böngésző-cache;
  `/audio` → `Cache-Control: no-store`, hard refresh kell). `review.sh` pipefail-fix (buildhibára nem indul a régi dll).
  `snapshot_rejected()` (tts_batch elmozdítja a régi take-et a szintézis előtt; teszt: test_apply_review.py).

## Owner döntések (érvényesek)
- RVC-kapu KI; sweep MARAD; `RVC_LANES=1`; egy GPU-lépés egyszerre; `nice -n 15`.
- Mastering/kódolás/telepítés CSAK owner jóváhagyással; végső QA a legvégén.
- Véglegesítést csak a LLM; elfogadott klipet soha nem érünk; owner elutasítása ver a Whisper-kapunál.
- Qwen-szerver: GPU-hullámhoz owner állítja le (más terminálból); a runner újjaindítja.

## Gotcha-k
- `install_blocked` (minden jelölt hurl): ÚJ fix-sor NINCS, de a RÉGIBB kör fix-sora megmarad a DB-ben (pl. MEDIC-0303)
  → a klip PIROS, a sárga listából kiesik → KÜLÖN jelezni az ownernek!
- `select` log: „installed N takes” = az N work-id (skip-ekkel együtt!); a ténylegesen telepítetteket a „recorded M fixes” mutatja.
- A `verdicts`/`fixes` LEFT JOIN-ből számolt „blocked” lista a soha nem futott hullámú rejecteket is blokkoltnak mutatja
  (pl. spy r2 előtt: 83 „fix=N” = csak elbírálásra váró). A blokkoltak a wave log „every candidate loops” sorából jönnek ki.
- `APPLY_ONLY_IDS` a d3/f5 lépésekre szűkít; a keep lépés MIND a keep_original-t feldolgozza. Keep-et finalize ELŐTT alkalmazni
  (a deliverable az angol eredeti legyen, ne a magyar take!).
- `classify()`: „angol+maradjon” → keep_original; „drama” → drama3 (előbb, mint a „tag” szabály!); „gúnyos drama3 tag” ezért
  sima drama3 → text_overrides kell hozzá.
- `/tmp` rebooton törlődik: id-listák + runner újrakészítendő. Körök: r1=a61-63/s41-44, r2=a64-66/s45-48, r3=a67-69/s49-52.
- `/audio` most `no-store`: cache-probléma nem maradhat; ha mégis „régi” hang: hard refresh.
- A `select` WER>1 take-t is telepíthet, ha minden más hurl; „2x hangzik el” megjegyzés = hurok → +F5 backup.

## Következő lépések
1. **Owner indítja a hullámot** (más terminál): `llm-control stop` majd
   `setsid nohup bash /tmp/run_wave_med3_sp2_rd1.sh >/tmp/wave_med3_sp2_rd1.nohup 2>&1 &`
   (medic r3 8, spy r2 105, redmond r1 60).
2. Hullám után: `python -m mapping.lines` rebuild + `--check`; spy retext commit (`translation/spy.tsv`); wave log ellenőrzése
   (install_blocked-ek!); fixes/dash ellenőrzés.
3. Owner újrahallgatja a sárgákat → LLM finalize + következő kör vagy kész.
4. Minden beszélő után: mastering → kódolás → telepítés (owner jóváhagyás), végső QA.

## Parancsok
- Python: `/data/project/tf2hu/thirdparty/venv/bin/python`; UI-teszt: `PLAYWRIGHT_BROWSERS_PATH=thirdparty/pw_browsers thirdparty/pw_env/bin/python`.
- Hullám kézzel: `APPLY_ONLY_IDS=<ids> bash run/apply_review.sh <speaker> <round>`.
- Dashboard: http://127.0.0.1:8765/ (él); RVC-állás: `python -m run.to_rvc_status`.
