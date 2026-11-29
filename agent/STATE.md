# STATE (2026-11-29 ~00:50 CET)

**HANDOFF: `agent/HANDOFF.md` (read first): the review-wave loop, dashboard semantics, gotchas, next steps.**

## 2026-11-28 23:25: WAVE 6 LEFUTOTT (rc=0) — owner review-zhat (7 speaker, 456 klip)
- **Hullámok (mind `done`, 0 konvert-hiba):** eng r3 62 (a67-69/s49-52), spy r5 20, red r4 10, med r6 1, sold r2 266 (a64-66/s45-48), pyro r1 14 (a61-63), pauling r1 83 (a61-63).
- **Recorded fixes:** eng 61, spy 20, red 10, med 1, sold 261, pyro 13, pauling 79.
- **install_blocked (11 — PIROS marad, RÉGI take, új fix-sor nincs):** ENGIN-0393 (best ratio 1.73); SOLDI-0074 (2.25; wave 5-ben is loopolt), 0847 (1.61), 1058 (3.64), 1078 (2.35), 1374 (2.26); PYRO-0221 (1.72); PAULI-0129 (2.01), 0143 (2.37), 0264 (1.94), 0311 (2.40).
- **Post-wave:** Qwent a runner újraindította; `mapping.lines` rebuild + `--check` fut.
- **Következő:** owner review (sárga = új take; a 11 blocked piros, régi take) → LLM finalize → wave 7 (r3/r6/r5/r7/r3/r2/r2), új runner.

## 2026-11-28: wave-5 review feldolgozás (ami a wave 6-ba ment)
- **Finals (finals-check 0):** eng 598, spy 663, red 101, med 527, sold 571, pyro 159, pauling 260.
- **Retext (állandó, translation/*.tsv):** eng r3: 8 (Doki x3, „lent" x4, 0122 „Jóvá, jő a teleport!"); sold r2: 20 (lealáz*→**szégyenít*** x16, Szanitéc→**Doki** x4); pauling r1: 12 (→**Doktor** x3, →**Doki** x9, ebből 7 globális szabály; PAULI-0334 elfogadott, rajta maradt a „Szanitéc" — ownernek jelezve).
- **Keep (keep_original.tsv 476→599 data-sor, rule=copy + [EN]):** spy 2, soldier 51 (49+2 NS), pyro 71 (28+43 NS).
- **SOLDI-0045:** reject verdict + „Magyar RVC-zett elfogadva" → LLM elfogadottra állította → final.
- **Wave-6 konfig:** „f5 fallback" comment = f5 osztály → APPLY_ALSO_D3 (D3+F5): eng 26, spy 20, red 4, med 1. also_f5 (d3 + extra F5): eng 0816; red 0019/0023/0111; sold 9 (0023/0100 blocked, 0774/1255 angol D3 take, 0901/0902/0903/1114/1227 hurok).
- **Runner:** `/tmp/run_wave6.sh` (GPU-wait ≤15 mp, trap EXIT → llm-control start, marker `/tmp/wave6.done`, log `/tmp/wave6.log`).

## Owner döntések (érvényesek)
- RVC-kapu KI; sweep MARAD; `RVC_LANES=1`; egy GPU-lépés egyszerre; `nice -n 15`.
- Mastering/kódolás/telepítés CSAK owner jóváhagyással; végső QA a legvégén.
- Véglegesítést csak a LLM; elfogadott klipet soha nem érünk; owner elutasítása ver a Whisper-kapunál.
- Qwen-szerver: GPU-hullámhoz owner állítja le (más terminálból); a runner újjaindítja.
- Terminológia: partedli→szalvéta, pocket→**zsebes**, roamer→**járőr**, szanitéc→**doki**, ENGIN-0364 „mentesítő", Doktor→**Doki**, „le"→**„lent"**, lealáz*→**szégyenít***, pauling: Szanitéc→**Doktor**/„doki!".
- „f5 fallback" comment = D3 fő + F5 fallback (APPLY_ALSO_D3); „drama3-al/ban" = D3-only; install_blocked → következő hullám D3+F5.

## Gotcha-k
- `install_blocked` (minden jelölt loop): ÚJ fix-sor NINCS, a RÉGIBB fix-sor megmarad → a klip PIROS; mindig külön jelezni.
- `select` logja: „installed N takes" a work-id skip-eket is számolja; tényleges = „recorded M fixes".
- SPY-0354 nincs angol referenciája (rule=tts): D3+F5 referencia nélkül is szintetizál, hang az RVC-tól jön.
- Owner közben review-zik → finalize/keep ELŐTT mindig újra számolni a verdicteket (stabilitási watch).
- `/tmp` törlődik reboot után: id-listák + runner review.db + `fix_work/*.plan.json`-ból újra építendők.
- keep_original.tsv sorai DATA sorok (599); NS-keep-ek üres id-sorai (187); a `keep` step automatikus.
- APPLY_ALSO_D3 env a runnerban section-onként: ahol nincs, `unset` (hiányzó fájlra throw-olna).
- Wave-5 soldier blocked id-k: **SOLDI-0023, SOLDI-0100** (0045/0059/0074 a „3 loopers" volt).
- Wave-6 blocked (11): l. fent — SOLDI-0074 2x loopolt, 0847/1058/1078/1374/0023-0100 mellett a legnehezebbek; a loop-ratio >1.6 jelöli.
