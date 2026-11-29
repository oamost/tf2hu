# STATE (2026-11-29 ~02:00 CET)

**HANDOFF: `agent/HANDOFF.md` (read first): the review-wave loop, dashboard semantics, gotchas, next steps.**

## 2026-11-29: WAVE 7 ELŐKÉSZÍTVE — owner indíthat
- **Runner:** `/tmp/run_wave7.sh` (bash -n OK): GPU-wait ≤15 mp, trap EXIT → llm-control start, marker `/tmp/wave7.done`, log `/tmp/wave7.log`.
- **Indítás (owner, MÁS terminálból):** `llm-control stop` → `setsid nohup bash /tmp/run_wave7.sh >/tmp/wave7.nohup 2>&1 &`
- **Hullámok (6 speaker, 205 synth + 3 keep; redmond 0 pending; id fájlok /tmp/wave7_<sp>_ids.txt):**
  - eng r4 28: 1 d3 a70-72 (0393 blocked r3 + also-F5), 27 f5 s53-56 also-d3
  - spy r6 10: mind f5 a76-78 + s61-64 also-d3
  - med r7 1: f5 a79-81 + s65-68 also-d3
  - sold r3 117: d3 a67-69; 9 also-F5 s49-52 (0847/1058/1078/1374 blocked r2; 0023/0100 blocked r1; 0774/1255 angol D3; 0956 „I hear English”); 3 keep 1020/1029/1093
  - pyro r2 1: d3 a64-66 + also-F5 0221 (blocked r1)
  - pauling r2 48: 2 d3 a64-66; 46 f5 s45-48 also-d3 (köztük 0311: block után „f5 fallback”-dal újrareject); also-F5 0264 (blocked r1)
- **Wave-6 blocked 11 sorsa (owner review):** SOLDI-0074, PAULI-0129/0143 **elfogadva** („Magyar RVC-zett elfogadva”) → fix NINCS, finalize-re mennek; PAULI-0311 újrareject f5 → D3+F5.
- **Retext (állandó translation/soldier.tsv, 31, applied, ⊆ pending ellenőrzve):** férgek→**kukacok** x26 (agyféreg→agykukac), égethetsz→**perzselhetsz** x3, őrtorony→**gépőrtorony** x2.
- **Keep (keep_original.tsv 599→602 data-sor):** SOLDI-1020/1029/1093. Rebuild + check OK (12728); plan==DB: mindegyik match.
- **Következő:** owner indítja a wave 7-et → review (sárga = új take) → LLM finalize (a 3 elfogadott blocked-del együtt) → wave 8 (eng r5, spy r7, med r8, sold r4, pyro r3, pauling r3).

## 2026-11-28 23:25: WAVE 6 LEFUTOTT (rc=0) — 7 speaker, 456 klip
- **Hullámok (mind done, 0 konvert-hiba):** eng r3 62, spy r5 20, red r4 10, med r6 1, sold r2 266, pyro r1 14, pauling r1 83.
- **Recorded fixes:** 61/20/10/1/261/13/79. **install_blocked 11 (piros, régi take):** ENGIN-0393; SOLDI-0074/0847/1058/1078/1374; PYRO-0221; PAULI-0129/0143/0264/0311.
- **Post-wave:** mapping.lines rebuild + check OK; Qwent a runner újraindította.

## Owner döntések (érvényesek)
- RVC-kapu KI; sweep MARAD; `RVC_LANES=1`; egy GPU-lépés egyszerre; `nice -n 15`.
- Mastering/kódolás/telepítés CSAK owner jóváhagyással; végső QA a legvégén.
- Véglegesítést csak a LLM; elfogadott klipet soha nem érünk; owner elutasítása ver a Whisper-kapunál.
- Qwen-szerver: GPU-hullámhoz owner állítja le (más terminálból); a runner újjaindítja.
- Terminológia: partedli→szalvéta, pocket→**zsebes**, roamer→**járőr**, szanitéc→**doki**, Doktor→**Doki**, „le”→**„lent”**, lealáz*→**szégyenít***, ENGIN-0364 „mentesítő”, pauling: Szanitéc→**Doktor**/„doki!”, **férgek→kukacok (agyféreg→agykukac)**, **égethetsz→perzselhetsz**, **őrtorony→gépőrtorony**.
- „f5 fallback” comment = D3 fő + F5 fallback (APPLY_ALSO_D3); „drama3-al/ban” = D3-only; install_blocked → következő hullám D3+F5.

## Gotcha-k
- `install_blocked` (minden jelölt loop): ÚJ fix-sor NINCS, a RÉGIBB fix-sor megmarad → a klip PIROS; mindig külön jelezni.
- `select` logja: „installed N takes” a work-id skip-eket is számolja; tényleges = „recorded M fixes”.
- SPY-0354 nincs angol referenciája (rule=tts): D3+F5 referencia nélkül is szintetizál, hang az RVC-tól jön.
- Owner közben review-zik → finalize/keep ELŐTT mindig újra számolni a verdicteket (stabilitási watch).
- `/tmp` törlődik reboot után: id-listák + runner review.db + `fix_work/*.plan.json`-ból újra építendők.
- keep_original.tsv sorai DATA sorok (602); NS-keep-ek üres id-sorai (187); a `keep` step automatikus.
- APPLY_ALSO_D3 env a runnerban section-onként: ahol nincs, `unset` (hiányzó fájlra throw-olna); also_f5 automatikus `fix_work/<sp>.r<N>.also_f5.txt`-ből.
- Wave-6 blocked 11 → sors: 3 elfogadva (SOLDI-0074, PAULI-0129/0143 → finalize), PAULI-0311 f5-osztály, a többi wave 7-ben also_f5 (D3+F5).
