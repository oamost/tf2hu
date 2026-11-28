# STATE (2026-11-28 ~17:50 CET)

**HANDOFF: `agent/HANDOFF.md` (read first): the review-wave loop, dashboard semantics, gotchas, next steps.**

## 2026-11-28 17:50: hullám 4 lefutott, soldier review feldolgozva, soldier r1 hullám ELKÉSZÜLT
- **Hullám 4 LEFUTOTT (17:00, rc=0): 316/321 telepítve** — engineer 242, spy 47, redmond 24, medic 3. `mapping --check` OK.
  - **PIROS (install_blocked, régi take maradt): ENGIN-0206 (1.87) / 0299 (1.86) / 0768 (8.81), SPY-0551 (3.15), REDMO-0084 (2.59)** —
    új fix-sor NINCS; REDMO-0084-en r1-ből megvan a fix-sor → ha sárga, az a régi. Terv: wave 5-ben D3+F5 (REDMO-0111 precedens).
  - SPY-0354: referencia nélküli D3, Whisper „bad” (wer 1.0) — ha rossz: r4-be F5. MEDIC-0246 (wer .33) / 0276 (wer .50): a füled dönt.
  - SPY-0726 + REDMO-0013/0019/0023/0111: F5 backup nyert mind; ENGIN-0284/0462/0364 (Mentesítő) wer 0.00.
- **SOLDIER = ÚJ speaker (1452 sor, infra teljes: 1447 converted, 4241 tts): 100 accept / 232 reject (review kész, 16:34 óta stabil).**
  - 64 keep_original („angol maradjon” — 21 rvc_only nonspeech köztük: RVC-nevetés stb. → nyers angol) → `keep` lefutott:
    keep_original.tsv +64 → 474 sor.
  - 7 állandó retext (`soldier.r1.text_overrides.tsv`, translation/soldier.tsv-ben, rebuild + check OK):
    partedli→**szalvéta** (0038), pocket→**zsebkatonánk** (0039/0041/0042), roamer→**kóválónk** (0040), szanitéc→**doki** (0043/0740).
    **Terminológia owner-döntésre vár** (owner: „magyar megfelelő az átiratban” — delegált).
  - 3 „2x hallatszik” hurok → D3+F5 s41–44: SOLDI-0045/0059/0074 (`soldier.r1.also_f5.txt`).
  - Finalize soldier **164** (100 accept + 64 keep); finals-check: 0.
- **Soldier r1 hullám ELKÉSZÜLT (168 D3 a61–63):** id-lista `/tmp/soldier_r1_ids.txt` (== plan, diff: none),
  runner `/tmp/run_wave_soldi1.sh` (bash -n OK; GPU-wait ≤15 min, `trap EXIT → llm-control start`, log `/tmp/wave_soldi1.log`,
  marker `/tmp/wave_soldi1.done`). A hullám a retext/keep-et újból lefuttatja (no-op, az értékek ugyanazok).

## Owner döntések (érvényesek)
- RVC-kapu KI; sweep MARAD; `RVC_LANES=1`; egy GPU-lépés egyszerre; `nice -n 15`.
- Mastering/kódolás/telepítés CSAK owner jóváhagyással; végső QA a legvégén.
- Véglegesítést csak a LLM; elfogadott klipet soha nem érünk; owner elutasítása ver a Whisper-kapunál.
- Qwen-szerver: GPU-hullámhoz owner állítja le (más terminálból); a runner újjaindítja.
- ENGIN-0364: „mentesítő” (hivatalos név); ENGIN-0284/0462: újragenerálni. REDMO-0111: újragenerálni (r2 D3+F5).

## Gotcha-k
- `install_blocked` (minden jelölt hurl): ÚJ fix-sor NINCS, a RÉGIBB kör fix-sora megmarad → a klip PIROS, a sárga listából kiesik
  → KÜLÖN jelezni! (hullám 4: ENGIN-0206/0299/0768, SPY-0551, REDMO-0084)
- `select` log: „installed N takes” = work-id skip-ekkel; a telepítettet a „recorded M fixes” mutatja.
- `APPLY_ONLY_IDS` a d3/f5/select/rvc/record-re szűkít; a keep lépés MIND a keep_original-t feldolgozza. Keep-et finalize ELŐTT.
- `classify()`: „angol+maradjon” → keep_original; „drama” → drama3 (előbb, mint a „tag” szabály!).
- `speech_overrides.tsv`: owner override → `rule=tts`; a keep_original ver rajta; a build bejelenti a typo-s path-et.
- `/tmp` rebooton törlődik: id-listák + runner újrakészítendő review.db + plan.json-ból. Körök: r1=a61-63/s41-44, r2=a64-66/s45-48,
  r3=a67-69/s49-52, r4=a70-72/s53-56, r5=a73-75/s57-60.
- `/audio` most `no-store`: ha mégis „régi” hang: hard refresh.
- „2x hangzik el” megjegyzés = hurok → +F5 backup (SOLDI-0045/0059/0074).

## Következő lépések
1. **Owner indítja a soldier r1 hullámot** (más terminál; a GPU most free, de Qwen fut): `llm-control stop` majd
   `setsid nohup bash /tmp/run_wave_soldi1.sh >/tmp/wave_soldi1.nohup 2>&1 &` (~171 klip, ~2 óra).
2. Hullám után: wave log (install_blocked-ek!), `mapping.lines` rebuild + `--check`, report az ownernek (sárga + piros).
3. Owner hullám 4-es reportja (eng/spy/red/medic sárgák) → finalize a 4 speaker + wave 5 az új rejectekre
   (a 5 blokkolt is D3+F5-be).
4. Minden beszélő után: mastering → kódolás → telepítés (owner jóváhagyás), végső QA.

## Parancsok
- Python: `/data/project/tf2hu/thirdparty/venv/bin/python`; UI-teszt: `PLAYWRIGHT_BROWSERS_PATH=thirdparty/pw_browsers thirdparty/pw_env/bin/python`.
- Hullám kézzel: `APPLY_ONLY_IDS=<ids> bash run/apply_review.sh <speaker> <round>`.
- Dashboard: http://127.0.0.1:8765/ (él); RVC-állás: `python -m run.to_rvc_status`.
