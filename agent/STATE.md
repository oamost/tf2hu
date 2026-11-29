# STATE (2026-11-29 ~02:45 CET)

**HANDOFF: `agent/HANDOFF.md` (read first): the review-wave loop, dashboard semantics, gotchas, next steps.**

## 2026-11-29 02:32: WAVE 7 LEFUTOTT (rc=0, 38 perc) — 6 speaker, 208 klip
- **Hullámok (mind done, 0 konvert-hiba):** eng r4 28, spy r6 10, med r7 1, sold r3 117, pyro r2 1, pauling r2 48.
- **Recorded fixes: 28/10/1/114/1/48 (202/205).**
- **install_blocked 3 (PIROS, régi take, mind soldier krónikus looper):** SOLDI-0903 (1.87), SOLDI-1114 (2.21), SOLDI-1227 (2.12).
- **Megjavult ebben a körben:** ENGIN-0393, PYRO-0221, PAULI-0264, PAULI-0311 (wave-6 blocked-ek).
- **Post-wave:** rebuild + check OK (12728); Qwent a runner újraindította.

## 2026-11-29: DEMOMAN R1 ELŐKÉSZÍTVE (első hullám; review kész 02:35, stabil)
- **213 pending reject = 112 keep + 101 d3 synth** (plan==DB ✓; a 112 keepben 47 NS id van).
- **Keep (keep_original.tsv 602→714 data-sor):** 112 („maradjon az angol eredeti”) — az angol eredeti szól.
- **Retext (állandó translation/demoman.tsv, 2, applied):** DEMOM-0089 francba→**rossebbe**, DEMOM-0287 őrtorony→**őrgépágyú**.
- **Also_F5 (2):** DEMOM-0186 („2x hangzik el” — TTS-artefaktum, a szöveg egységes), DEMOM-0891 (angol D3 take).
- **„f5 fallback” comment NINCS → demomanra NEM kell APPLY_ALSO_D3 (unset).** Ids: `/tmp/wave8_demoman_ids.txt` (101).
- **Owner a wave-7 sárgákat review-zi (eng 1 elfogadva 02:36); a másik 6 speaker wave-8 id-jei azt követően jönnek.**

## Következő
- Owner a wave-7 sárgákat (~202 take) review-zi, utána **jelzi** (02:45: „még most nézem az előző kör eredményeit, jelzek utána”) → akkor jön a runner.
- Döntés a jelzésnél: demoman r1 magának, vagy mind a 7 speaker egyben (round-ok: eng r5, spy r7, med r8, sold r4, pyro r3, pauling r3, demoman r1 a61-63/s41-44).
- Ids a review utáni DB-állapotból (stabilitási watch); demoman plan/also_f5 (0186/0891) friss.
- A 3 blocked (SOLDI-0903/1114/1227) review közben: accept → finalize-re; reject → wave-ben again also_f5.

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
- keep_original.tsv sorai DATA sorok (714); NS-keep-ek üres id-sorai (187); a `keep` step automatikus.
- APPLY_ALSO_D3 env a runnerban section-onként: ahol nincs, `unset` (hiányzó fájlra throw-olna); also_f5 automatikus `fix_work/<sp>.r<N>.also_f5.txt`-ből.
- Wave-7 blocked (3): SOLDI-0903/1114/1227 — wave 5-6-7 óta loopolnak (a „2x hangzik el” családba tartoznak); ha ismét reject, wave 8-ban again also_f5.
