# STATE (2026-11-28 ~22:30 CET)

**HANDOFF: `agent/HANDOFF.md` (read first): the review-wave loop, dashboard semantics, gotchas, next steps.**

## 2026-11-28 22:30: wave-5 review TELJES feldolgozva (7 speaker), wave 6 ELKÉSZÜLT — owner indíthat
- **Wave 5 (soldier 19:37-indítás, 20:00-kor kész, rc=0):** 316 D3 + 12 also-F5, minden speaker `done`, Qwen újjaindítva.
- **Owner review lezárult (20:00–22:13):** soldier extra review (318 reject), **pyro is lereview-ezve** (88 accept / 85 reject), **pauling is** (260 accept / 83 reject).
- **Finals:** engineer **598** (+36), spy **663** (+11), redmond **101** (+6), medic **527** (+2), soldier **571** (+407), pyro **159** (+159 = 88 accept + 71 keep), pauling **260** (+260). finals-check mindenkinek 0.
- **Retext (állandó, translation/*.tsv):** engineer r3: 8 (Doki x3, „lent" x4, ENGIN-0122 „Jóvá, jő a teleport!"); soldier r2: 20 (Lealázva/Lealáztalak/Lealáztam→**Szégyenítve/Szégyeníttelek/Szégyenítettem** x16, Szanitéc→**Doki** x4); pauling r1: 12 (Szanitéc→**Doktor** x3, Szanitéc→**Doki** x9, ebből 7 a globális terminológia szerint; PAULI-0334 elfogadott, „Szanitéc" maradt rajta — jelezve ownernek).
- **Keep (keep_original.tsv 476→599 data-sor, rule=copy + [EN]):** spy 2 (0551/0614), soldier 51 (49+2 NS), pyro 71 (28+43 NS).
- **SOLDI-0045:** comment „Magyar RVC-zett elfogadva" + reject verdict → **verdict elfogadottra átállítva** (LLM, jelezve ownernek) → finalize-elve.
- **Soldier r2 also-F5 (9):** 0023/0100 (wave-5 install_blocked: „every candidate loops"), 0774/1255 (r1 D3 output angol, Whisper: bad → F5 fallback), 0901/0902/0903/1114/1227 (hurok „2x hangzik el"). 0774/1255 textje már magyar (nem retext) — csak új take.
- **Wave-6 konfiguráció:** „f5 fallback" comment = `f5` osztály → `APPLY_ALSO_D3` (D3+F5): engineer 26, spy 20, redmond 4, medic 1. `also_f5` (d3 + extra F5): engineer 0816 (blocked); redmond 0019/0023 (hurok) + 0111 (blocked); soldier 9 (l. fent). Pyro r1: tiszta D3. Pauling r1: tiszta D3.
- **Wave-6 indítás (owner):** `llm-control stop` majd `setsid nohup bash /tmp/run_wave6.sh >/tmp/wave6.nohup 2>&1 &` — log `/tmp/wave6.log`, marker `/tmp/wave6.done`.
  - Id-listák (plan.json == DB, diff: none): eng 62, spy 20, red 10, med 1, soldier 266, pyro 14, pauling 83 (össz 456).
  - Seedek: eng r3 a67-69/s49-52; spy r5 a73-75/s57-60; red r4 a70-72/s53-56; med r6 a76-78/s61-64; **sold r2 a64-66/s45-48; pyro r1 a61-63 (nincs F5); pauling r1 a61-63**.
- **Miután lefut:** owner review → újabb hullám (r3/r6/r5/r7/r3/r2/r2) ugyanebben a ciklusban.

## Owner döntések (érvényesek)
- RVC-kapu KI; sweep MARAD; `RVC_LANES=1`; egy GPU-lépés egyszerre; `nice -n 15`.
- Mastering/kódolás/telepítés CSAK owner jóváhagyással; végső QA a legvégén.
- Véglegesítést csak a LLM; elfogadott klipet soha nem érünk; owner elutasítása ver a Whisper-kapunál.
- Qwen-szerver: GPU-hullámhoz owner állítja le (más terminálból); a runner újjaindítja.
- Terminológia: partedli→szalvéta, pocket→**zsebes**, roamer→**járőr**, szanitéc→**doki**, ENGIN-0364 „mentesítő", Doktor→**Doki**, „le"→**„lent"**, lealáz*→**szégyenít***.
- „f5 fallback" comment = D3 fő + F5 fallback (APPLY_ALSO_D3); „drama3-al/ban" = D3-only; install_blocked → következő hullám D3+F5.

## Gotcha-k
- `install_blocked` (minden jelölt hurl): ÚJ fix-sor NINCS, a RÉGIBB fix-sor megmarad → a klip PIROS; mindig külön jelezni.
- `select` logja: „installed N takes" a work-id skip-eket is számolja; tényleges = „recorded M fixes".
- SPY-0354 nincs angol referenciája (rule=tts): D3+F5 referencia nélkül is szintetizál, hang az RVC-tól jön.
- Owner közben review-zik → finalize/keep ELŐTT mindig újra számolni a verdicteket (stabilitási watch).
- `/tmp` törlődik reboot után: id-listák + runner review.db + `fix_work/*.plan.json`-ból újra építendők.
- keep_original.tsv sorai DATA sorok (599); NS-keep-ek üres id-sorai (187); a `keep` step automatikus.
- APPLY_ALSO_D3 env a runnerban section-onként: ahol nincs, `unset` (hiányzó fájlra throw-olna).
- Wave-5 soldier blocked id-k: **SOLDI-0023, SOLDI-0100** (0045/0059/0074 a „3 loopers" volt, F5 fallback take kapott).
