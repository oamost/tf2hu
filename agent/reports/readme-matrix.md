# README Státusz mátrix – újraszámolva (2026-12-17, read-only)
### Összkép
| Mutató | Érték |
|---|---|
| A `state/lines.tsv` sorai | **12 728** |
| Ebből `rule=copy` (angolul marad) | **1 526** |
| Terv (`state/v3/plan.json`) | **8 580** egyedi klip: 251 normál köteg (7 636) + 35 MvM köteg (944); 286 köteg, 8 680 köteg-sor (100 id kétszer, régi `fix-*` kötegekben) |
| Gyártott klip (`candidates.json`) | **7 978** (mind a tervben) |
| Zárolt (`finals`, `source=accepted`) | **7 598** |
| Nyitott owner-elutasítás (`rejects`) | **0** |
| Nem hallgatott (gyártott, nincs verdikt) | **0** |
| Hátralévő TTS (tervbeli, még nem gyártott) | **602** (2. fázis MvM) |
| Származtatott MvM (3. fázis, nincs a tervben) | **2 592** |
| Véglegesített sorok összesen (`finals`) | **9 358** (7 598 accepted + 1 760 keep_original) |
### Beszélőnként
| Beszélő | Sor | Angolul marad | Gyártott klip | Zárolt | Elutasítva | Nem hallgatott | Hátralévő TTS | Származtatott |
|---|---|---|---|---|---|---|---|---|
| administrator | 803 | 0 | 802 | 799 | 0 | 0 | 0 | 0 |
| blutarch | 132 | 0 | 131 | 128 | 0 | 0 | 0 | 0 |
| bombinomicon | 134 | 0 | 134 | 134 | 0 | 0 | 0 | 0 |
| bot_worker | 9 | 9 | 0 | 0 | 0 | 0 | 0 | 0 |
| demoman | 1064 | 195 | 554 | 529 | 0 | 0 | 0 | 315 |
| engineer | 961 | 182 | 602 | 584 | 0 | 0 | 0 | 177 |
| heavy | 1500 | 179 | 761 | 712 | 0 | 0 | 0 | 560 |
| hhh | 43 | 43 | 0 | 0 | 0 | 0 | 0 | 0 |
| mann_brothers | 28 | 0 | 28 | 28 | 0 | 0 | 0 | 0 |
| medic | 716 | 125 | 469 | 438 | 0 | 0 | 0 | 122 |
| merasmus | 788 | 0 | 767 | 706 | 0 | 0 | 0 | 0 |
| monoculus | 20 | 20 | 0 | 0 | 0 | 0 | 0 | 0 |
| pauling | 343 | 0 | 343 | 343 | 0 | 0 | 0 | 0 |
| pyro | 322 | 135 | 103 | 45 | 0 | 0 | 0 | 84 |
| redmond | 111 | 0 | 111 | 108 | 0 | 0 | 0 | 0 |
| scout | 1768 | 174 | 885 | 825 | 0 | 0 | 268 | 441 |
| sfx | 44 | 44 | 0 | 0 | 0 | 0 | 0 | 0 |
| sniper | 1313 | 103 | 757 | 723 | 0 | 0 | 115 | 338 |
| soldier | 1452 | 193 | 719 | 710 | 0 | 0 | 112 | 428 |
| spy | 946 | 117 | 595 | 585 | 0 | 0 | 107 | 127 |
| wheatley | 231 | 7 | 217 | 201 | 0 | 0 | 0 | 0 |
| **ÖSSZESEN** | **12728** | **1526** | **7978** | **7598** | **0** | **0** | **602** | **2592** |
**Források:** `state/lines.tsv` (sorok, `speaker`, `rule=copy`, `id`), `state/v3/plan.json`, `state/review/candidates.json` (az `r1`/`r2`/`u1` javítási körök klipjeit is tartalmazza: `r1`/`r2` külön candidates fájl nincs, `u1/candidates.json` 633 klipje mind benne van), `state/review/review.db` (`finals` 9 358 = 7 598 `accepted` + 1 760 `keep_original`; `rejects` 0; `verdicts` 7 978), `run.v3_plan.mvm_sources(lines)` (2 592). Parancs: `/data/project/tf2hu/thirdparty/venv/bin/python` (nice -n 19, read-only SQLite `mode=ro`). Invariánsok: sorok 12 728, copy 1 526, finals 9 358 = 7 598 accepted + 1 760 keep_original, rejects 0 – teljesül.
**Pontosítások:** **Elutasítva** = nyitott elutasítás a `rejects` táblában = 0 (a `verdicts` 380 `reject` verdiktje `keep_original` final, nem nyitott). **Zárolt** = csak `source=accepted` (7 598); a `keep_original` 1 760 az összes véglegesített sorban (`finals` 9 358) van. **Gyártott klip** = tervbeli id a `candidates.json`-ban (7 978 egyedi; a javítási körök ugyanazt az id-t írják felül, nem adnak plusz klipet).
**Terv és bontás:** 8 580 egyedi klip (7 636 + 944); a 8 680 köteg-sorból 100 id (MERAS/MB) régi `fix-*` kötegekben kétszer szerepel. **Hátralévő TTS** = tervbeli id gyártott klip nélkül (scout 268, sniper 115, soldier 112, spy 107); **Származtatott** = tervben nem szereplő, normál párral bíró MvM sor, mind gyártatlan. A beszélőnkénti bontás a `lines.tsv` `speaker` mezőjéből számolt.
