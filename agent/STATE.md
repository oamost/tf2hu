# STATE (2026-11-28 ~18:50 CET)

**HANDOFF: `agent/HANDOFF.md` (read first): the review-wave loop, dashboard semantics, gotchas, next steps.**

## 2026-11-28 18:50: wave 4 review feldolgozva (4 speaker), soldier-javítás, 5. HULLÁM ELKÉSZÜLT
- **Owner review (18:23-ig):** engineer 145, spy 17, redmond 9 új accept; medic 0 (mind a 3 jelölt reject).
  - **Finalize:** engineer **562** (+147: 145 accept + 2 keep), spy **652** (+17), redmond **95** (+9), medic **525** (+0); finals-check: 0.
  - **Új keep_original (2):** ENGIN-0371/0372 („az eredeti angol maradjon” — Taaank!/Húúú!) → keep_original.tsv 474→**476**, rule=copy.
  - **Új retext (1, állandó):** ENGIN-0335 „Mesterlövész le!” → **„Mesterlövésznek vége!”** (owner: „így legyen”), translation/engineer.tsv.
  - A többi „angolt hallok…” megjegyzés (ENGIN-0122/0123/0294/0332/0334/0373, SPY-0011): az átirat már magyar → sima d3.
- **Soldier terminológia owner-jóváhagyva, javítva:** pocket→**zsebes** (0039/0041 „Ki a zsebes?”, 0042 „Zsebes vagy? Rakétát kapsz!”),
  roamer→**járőr** (0040 „Ki a járőr?”); szalvéta (0038) + doki (0043/0740) változatlan. Retext újra lefutva, rebuild + check OK.
- **5. HULLÁM ELKÉSZÜLT (316 D3 + 12 also-F5):**
  - engineer r2: 98 d3 a64–66 + F5 s45–48: 0206/0299/0768 (r1-ben install_blocked — REDMO-0111 precedens).
  - spy r4: 31 d3 a70–72 + F5 s53–56: 0354 (referencia nélküli D3-reject) / 0551 (install_blocked). 0726 D3-only (owner: „drama3-al”).
  - redmond r3: 16 d3 a67–69 + F5 s49–52: 0084 (install_blocked). 0019/0023/0111 D3-only.
  - medic r5: 3 d3 a73–75, mind3 F5 s57–60 (r4 Whisper-badok).
  - soldier r1: 168 d3 a61–63 + F5 s41–44: 0045/0059/0074 (hurok); 7 retext; 164 finalize.
  - Id-listák: `/tmp/{engineer_r2,spy_r4,redmond_r3,medic_r5,soldier_r1}_ids.txt` (plan.json == listák, diff: none);
    also_f5 fájlok: `fix_work/<sp>.r<N>.also_f5.txt` (mind d3 részhalmaz).
  - Runner: `/tmp/run_wave5.sh` (bash -n OK; GPU-wait ≤15 min, `trap EXIT → llm-control start`, log `/tmp/wave5.log`, marker `/tmp/wave5.done`).
    Indítás (owner, más terminál): `llm-control stop` majd `setsid nohup bash /tmp/run_wave5.sh >/tmp/wave5.nohup 2>&1 &` (~370 szintézis, ~2.5 óra).

## Owner döntések (érvényesek)
- RVC-kapu KI; sweep MARAD; `RVC_LANES=1`; egy GPU-lépés egyszerre; `nice -n 15`.
- Mastering/kódolás/telepítés CSAK owner jóváhagyással; végső QA a legvégén.
- Véglegesítést csak a LLM; elfogadott klipet soha nem érünk; owner elutasítása ver a Whisper-kapunál.
- Qwen-szerver: GPU-hullámhoz owner állítja le (más terminálból); a runner újjaindítja.
- Terminológia: partedli→szalvéta (bibs=csecsemőkötény), pocket→**zsebes**, roamer→**járőr**, szanitéc→**doki**, ENGIN-0364 „mentesítő”.
- Install_blocked-ek a következő hullámba D3+F5-backuppal (REDMO-0111 precedens); az owner „drama3-al”-es kérelme D3-only-t jelent.

## Gotcha-k
- `install_blocked` (minden jelölt hurl): ÚJ fix-sor NINCS, a RÉGIBB kör fix-sora megmarad → a klip PIROS, a sárga listából kiesik
  → KÜLÖN jelezni! (wave 5-ben újból generálódnak: ENGIN-0206/0299/0768, SPY-0551, REDMO-0084)
- `select` log: „installed N takes” = work-id skip-ekkel; a telepítettet a „recorded M fixes” mutatja.
- `APPLY_ONLY_IDS` a d3/f5/select/rvc/record-re szűkít; a keep lépés MIND a keep_original-t feldolgozza. Keep-et finalize ELŐTT.
- `classify()`: „angol+maradjon” → keep_original; „drama” → drama3 (előbb, mint a „tag” szabály!).
- `speech_overrides.tsv`: owner override → `rule=tts`; a keep_original ver rajta; a build bejelenti a typo-s path-et.
- `/tmp` rebooton törlődik: id-listák + runner újrakészítendő review.db + plan.json-ból. Körök: r1=a61-63/s41-44, r2=a64-66/s45-48,
  r3=a67-69/s49-52, r4=a70-72/s53-56, r5=a73-75/s57-60.
- `/audio` most `no-store`: ha mégis „régi” hang: hard refresh.
- „2x hangzik el” megjegyzés = hurok → +F5 backup (SOLDI-0045/0059/0074).

## Következő lépések
1. **Owner indítja a 5. hullámot** (lásd fent). A 5 PIROS (install_blocked) a hullámban újból generálódik D3+F5-szel.
2. Hullám után: wave log (install_blocked-ek!), `mapping.lines` rebuild + `--check`, report az ownernek (sárga + piros).
3. Owner wave-5 reportja → finalize a 5 speaker + wave 6 az új rejectekre, ha marad.
4. Minden beszélő után: mastering → kódolás → telepítés (owner jóváhagyás), végső QA.

## Parancsok
- Python: `/data/project/tf2hu/thirdparty/venv/bin/python`; UI-teszt: `PLAYWRIGHT_BROWSERS_PATH=thirdparty/pw_browsers thirdparty/pw_env/bin/python`.
- Hullám kézzel: `APPLY_ONLY_IDS=<ids> bash run/apply_review.sh <speaker> <round>`.
- Dashboard: http://127.0.0.1:8765/ (él); RVC-állás: `python -m run.to_rvc_status`.
