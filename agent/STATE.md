# STATE (2026-11-28 ~07:50 CET)

**HANDOFF: `agent/HANDOFF.md` (read first): the review-wave loop, dashboard semantics, gotchas, next steps.**

## 2026-11-28 07:50: re-review feldolgozva + KÖVETKEZŐ HULLÁM ELKÉSZÜLT
- **Finalize:** medic 44 (→ **495**), blutarch 1 (BLUTA-0104 → **132/132 KÉSZ**), spy 310 (234 accept + 76 keep_original).
  `finals-check` mindhárom: 0. Finals: blutarch 132, bombinomicon 62, heavy 763, mann_brothers 28, medic 495, spy 310, wheatley 231.
- **Szaniték-ügy (0156/0157/0173) FELOLDVA:** a lemezi take-ek HIBÁTLANOK (Whisper CPU-ver: „Doki!” / „Doktii~” / „A Doki halott.”
  — RVC-változat is). Az owner a **böngésző-cache-ből** hallotta a régi RVC fájlt: `/audio`-on nem volt Cache-Control (stabil URL,
  05:46-kor cached). **Javítva:** `/audio` → `Cache-Control: no-store` (ApiController.cs, rebuild + restart lefutott).
  Az ownernek **hard refresh** (Ctrl+Shift+R) kell; a 3 klip r2-ben újak lesznek mindenképp.
- **Archív-quirk (r1) + FIX:** r1-ben a `_takes/review/*.rejected.wav` a ÚJ a63 jelölt copy-ja lett (tts_batch a szintézis előtt
  a `_takes/`-be mossa a régi fájlt, `restore_missing` csak hiányzót állít vissza). T_orig veszteség NINCS (`_takes/` attempt-fájlban).
  **`snapshot_rejected()`** (apply_review.py): a drama3 lépés elején snapshotolja az elutasított take-et; teszt: test_apply_review.py.
- **medic r2 (33):** minden reject drama3-os; 0156/0157/0173 már retextelt szöveggel („Doki!”/„Dokiiiiii!”/„a doki halott”) friss seeddel.
  **MEDIC-0288** („2x hangzik el”) +F5 s45–48 (`fix_work/medic.r2.also_f5.txt`). Id: `/tmp/medic_r2_ids.txt`.
- **spy r1 (111 reject):** 76 keep_original **ALKALMAZVA+FINALIZÁLVA a hullám előtt** (`keep_original.tsv` +76 → 278 sor, commit);
  35 D3 a61–63, ebből 3 retext (SPY-0408/0433/0524: szanitéc→doki, `fix_work/spy.r1.text_overrides.tsv`, a hullám retext-lépése
  patcheli a `translation/spy.tsv`-t → hullám után commitolni). Id: `/tmp/spy_r1_ids.txt`.
- **Runner ELKÉSZÜLT:** `/tmp/run_wave_medic_r2.sh` (bash -n OK): GPU-wait ≤15 min, medic r2 → spy r1, `trap EXIT → llm-control start`,
  log `/tmp/wave_medic_r2.log`, marker `/tmp/wave_medic_r2.done`.
- `review.sh` fix: `set -o pipefail` + build-sikertelnessen NEM indul a régi dll (ezt a hibát éli: a NoStore build elbukott, a régi dll indult).

## 2026-11-28 06:35: hullám LEFUTOTT (medic r1 + blutarch r3), rc=0
- Log `/tmp/wave_medic_r1.log`, marker `/tmp/wave_medic_r1.done`; a runner a Qwen-t újra elindította.
- medic r1: 76 D3-fix telepítve (21 hurokosból 6 F5-nyertes), 4 retext (commit). BLUTA-0104: F5 s49 nyert.
- MEDIC-0288: minden jelölt hurcolt → `install_blocked` (PIROS, nem sárga) → **r2-ben újból** (F5-tal).
- 17 telepített take `verdict=bad` (WER≥0.33); WER≥1: 0020, 0036, 0077, 0234, 0310, 0542 (0036/0077/0542 azóta accept).

## Owner döntések (érvényesek)
- RVC-kapu KI; sweep MARAD; `RVC_LANES=1`; egy GPU-lépés egyszerre; `nice -n 15`.
- Mastering/kódolás/telepítés CSAK owner jóváhagyással; végső QA a legvégén.
- Véglegesítést csak a LLM; elfogadott klipet soha nem érünk; owner elutasítása ver a Whisper-kapunál.
- Qwen-szerver: GPU-hullámhoz owner állítja le (más terminálból); a runner újjaindítja.

## Gotcha-k
- `install_blocked` (minden jelölt hurl): fix-sor NINCS → PIROS marad, a sárga listából kiesik → KÜLÖN jelezni az ownernek!
- `/tmp` rebooton törlődik: id-listák + runner újrakészítendő (medic r2: a fenti szekció szerint; körök: r2=s45-48+a64-66, r3=s49-52+a67-69).
- `APPLY_ONLY_IDS` a d3/f5 lépésekre szűkít; a keep lépés MIND a keep_original-t feldolgozza.
- `/audio` most `no-store`: cache-probléma nem maradhat; ha mégis „régi” hang: hard refresh.
- r1 medic `_takes/review/*.rejected.wav` félrejelölt (a63 copy); a valódi régi take-ek `_takes/*.attemptN.wav`-ban.
- A `select` WER>1 take-t is telepíthet, ha minden más hurl; „2x” megjegyzés = hurok.

## Következő lépések
1. **Owner indítja a hullámot** (más terminál): `llm-control stop` majd
   `setsid nohup bash /tmp/run_wave_medic_r2.sh >/tmp/wave_medic_r2.nohup 2>&1 &`. (medic r2 33 + 0288 F5; spy r1 35.)
2. Hullám után: `python -m mapping.lines` rebuild + `--check`; spy retextek commitja (`translation/spy.tsv`); fixes/dash ellenőrzés.
3. Owner újrahallgatja a sárgákat (medic 33 + spy 35 + MEDIC-0288 ha sárga) → LLM finalize + következő kör vagy kész.
4. Minden beszélő után: mastering → kódolás → telepítés (owner jóváhagyás), végső QA.

## Parancsok
- Python: `/data/project/tf2hu/thirdparty/venv/bin/python`; UI-teszt: `PLAYWRIGHT_BROWSERS_PATH=thirdparty/pw_browsers thirdparty/pw_env/bin/python`.
- Hullám kézzel: `APPLY_ONLY_IDS=<ids> bash run/apply_review.sh <speaker> <round>`.
- Dashboard: http://127.0.0.1:8765/ (él); RVC-állás: `python -m run.to_rvc_status`.
