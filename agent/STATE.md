# STATE (2026-11-29 ~03:30 CET)

**HANDOFF: `agent/HANDOFF.md` (read first): the review-wave loop, dashboard semantics, gotchas, next steps.**

## 2026-11-29 02:32: WAVE 7 LEFUTOTT (rc=0, 38 perc) — 6 speaker, 208 klip
- **Hullámok (mind done, 0 konvert-hiba):** eng r4 28, spy r6 10, med r7 1, sold r3 117, pyro r2 1, pauling r2 48.
- **Recorded fixes: 28/10/1/114/1/48 (202/205).**
- **install_blocked 3 (PIROS, régi take, mind soldier krónikus looper):** SOLDI-0903 (1.87), SOLDI-1114 (2.21), SOLDI-1227 (2.12).
- **Megjavult ebben a körben:** ENGIN-0393, PYRO-0221, PAULI-0264, PAULI-0311 (wave-6 blocked-ek).
- **Post-wave:** rebuild + check OK (12728); Qwent a runner újraindította.

## 2026-11-29 03:2x: WAVE 8 ELŐKÉSZÍTVE (6 section, 293 synth + 115 keep) — OWNER INDÍTJA
- **Owner jelzett ~03:0x:** wave-7 sárgák review-izve; mind 9 speaker STABLE (eng 520, spy 588, sold 654, pauling 325, demoman 357, admin 85 accept).
- **Pending rejects:** eng 14 f5, spy 9 f5, sold 67 (64 d3 + 3 keep), pauling 18 f5, demoman 213 (101 d3 + 112 keep), **admin 87 d3 (03:2x: owner jelezte, első hullám; 71 „drama3al”, 16 sima, 1 üres comment)**. **Medic/pyro/redmond: 0** → nem kerül a hullámba.
- **Classes:** „f5-el újragenerálni - fallback” → D3+F5 (also_d3: eng 14, spy 9, pauling 18 = minden synth id). Soldier 64 D3-only + **3 also_F5 (SOLDI-0903/1114/1227, r3-ban blocked, újra reject)**. Demoman 101 D3 + 2 also_F5 (0186 „2x”, 0891 „angolul”). Admin 87 D3-only (0 f5/keep/retext).
- **Keeps:** sold 1020/1029/1093 (wave 7) + demoman 112 (r1 prep; 47 NS id) — mind éles; a keep-step a runnerben idempotens (keep_original.tsv + rule=copy már van).
- **Retext:** új NINCS; demoman 2 (DEMOM-0089 rossebbe, DEMOM-0287 őrgepágyú) forrásban (translation/demoman.tsv).
- **Plan==DB ✓ mind 6-on;** id-fájlok /tmp/wave8_<sp>_ids.txt (14/9/64/18/101/87); runner /tmp/run_wave8.sh (bash -n OK, 6 section).
- **F5 native referencia ✓ mind 6-on** (demoman első F5-je: native_imre, admin: native_berta). **RVC chain DONE** (11-27, 17/17 ok, nincs proc) → GPU a hullámé.
- **Indítás (owner, másik terminál):** `llm-control stop` + `setsid nohup bash /tmp/run_wave8.sh >/tmp/wave8.nohup 2>&1 &` → log /tmp/wave8.log, marker /tmp/wave8.done.

## Következő
- Wave 8 lefutása után: log ellenőrzés (recorded M fixes, „every candidate loops” = új blocked lista + ratio-k), rebuild + check, magyar report.
- Owner a wave-8 sárgákat + a keep-take-eket (112 demoman angol + 3 sold angol) + az **admin** 87 új take-jeit review-zi → jelzés után **LLM finalize** (benne SOLDI-0074, PAULI-0129/0143 wave-6 blocked accepts; admin: 85 korábbi accept + a 87-ből az elfogadottak).
- A 3 blocked (SOLDI-0903/1114/1227) wave 8-ban D3+F5-jel: ha ismét blocked → 3. kör, ownerrel döntés (másik szövegváltozat).

## Owner döntések (érvényesek)
- RVC-kapu KI; sweep MARAD; `RVC_LANES=1`; egy GPU-lépés egyszerre; `nice -n 15`.
- Mastering/kódolás/telepítés CSAK owner jóváhagyással; végső QA a legvégén.
- Véglegesítést csak a LLM; elfogadott klipet soha nem érünk; owner elutasítása ver a Whisper-kapunál.
- Qwen-szerver: GPU-hullámhoz owner állítja le (más terminálból); a runner újjaindítja.
- Terminológia: partedli→szalvéta, pocket→**zsebes**, roamer→**járőr**, szanitéc→**doki**, Doktor→**Doki**, „le”→**„lent”**, lealáz*→**szégyenít***, ENGIN-0364 „mentesítő”, pauling: Szanitéc→**Doktor**/„doki!”, soldier: férgek→**kukacok** (agyféreg→agykukac), égethetsz→**perzselhetsz**, őrtorony→**gépőrtorony**, demoman: francba→**rossebbe**, őrtorony→**őrgépágyú**.
- „f5 fallback” comment = D3 fő + F5 fallback (APPLY_ALSO_D3); „drama3-al/ban” = D3-only; install_blocked → következő hullám D3+F5.

## Gotcha-k
- `install_blocked` (minden jelölt loop): ÚJ fix-sor NINCS, a RÉGIBB fix-sor megmarad → a klip PIROS; mindig külön jelezni.
- `select` logja: „installed N takes” a work-id skip-eket is számolja; tényleges = „recorded M fixes”.
- SPY-0354 nincs angol referenciája (rule=tts): D3+F5 referencia nélkül is szintetizál, hang az RVC-tól jön.
- Owner közben review-zik → finalize/keep ELŐTT mindig újra számolni a verdicteket (stabilitási watch).
- `/tmp` törlődik reboot után: id-listák + runner review.db + `fix_work/*.plan.json`-ból újra építendők.
- keep_original.tsv sorai DATA sorok (714); NS-keep-ek üres id-sorai (187); a `keep` step automatikus + idempotens (restore_missing csak hiányzó fájlt állít vissza).
- APPLY_ALSO_D3 env a runnerban section-onként: ahol nincs, `unset` (hiányzó fájlra throw-olna); also_f5 automatikus `fix_work/<sp>.r<N>.also_f5.txt`-ből.
- Zsh: `set -- "$var"` NEM szórja a stringet (SH_WORD_SPLIT ki) — explicit paramétereket írni.
