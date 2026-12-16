# Egyediségi menet és szóismétlés-átnézés: jelentés és terv (2026-12-15)

Owner szabályok: (1) beszélőn belül minden megszólalás teljesen egyedi legyen, NINCS duplikátum az elfogadott (végleges) magyar klipek között;
(2) beszélők közt ne legyen sok szóismétlődés (például „tökfej”), ezt globálisan át kell nézni.
Az elemzést a `python -m run.accepted_audit` készíti (csak olvas: `review.db` `mode=ro`), kimenet: `$DATA/state/audit/dups_by_speaker.tsv` és `overused_words.tsv`;
a dashboardon: **Folyamat állapota → Elemzések**. Állapot: 6 410 elfogadott magyar végleges klip.

## 1. Beszélőn belüli duplikátumok (azonos szavak, tag/írásjel/kis-nagybetű nélkül)

- **368 duplikátum-csoport, 466 „felesleges” klip** (a csoport első eleme marad, a többit át kell írni). Méret szerint: 302 pár, 43 hármas, 18 négyes, 2 ötös, 2 hatos, 1 hetes.
- Beszélőnként (felesleges klip): administrator 82 · sniper 63 · merasmus 49 · heavy 47 · spy 43 · scout 40 · soldier 33 · demoman 26 · medic 24 · engineer 23 · pauling 20 · bombinomicon 5 · wheatley 4 · redmond 3 · blutarch 2 · pyro 2.
- Legnagyobb csoportok: medic „Halott vagy” ×7, engineer „Szép munka” ×6, spy „Kitűnő” ×6, merasmus „Víz alatt” ×5, scout „Igen” ×5, administrator „Szép munka”/„Igen jó”/„Hosszabbítás” ×4.
- Jellege: a játék angol szövege is sokszor ugyanaz („Excellent!”, „Yes”, „Nice work”), tehát a duplikátum a fordítás egysíkúságából jön. Az egyedivé tétel itt szinonimákat jelent („Kitűnő!” → „Remek!”, „Pazar!”, „Tökéletes!”).

### Kiválasztás (U1)
- Eszköz: `python -m run.repair_u_select [--write]` (csak olvas, `--write` nélkül csak listáz): **710 elfogadott magyar klip** kap új szöveget = **468 duplikátum** (a beszélő csoportjának első elemén kívül minden klip) + **256 beszélők közti szó-tik**.
- Beszélőnként: scout 118 · administrator 84 · sniper 76 · demoman 72 · merasmus 65 · spy 57 · soldier 48 · heavy 47 · engineer 40 · medic 26 · bombinomicon 26 · pauling 25 · wheatley 11 · redmond 8 · blutarch 4 · pyro 2 · mann_brothers 1.
- Egy klip egyszer kerül a körbe: ha duplikátum és tik is érinti, egy új szöveg készül.

### Terv (U-menet)
1. **Owner döntése előtte:** a zárolt (véglegesített) klipekhez nem nyúlunk. A felesleges klip átírásához az owner kifejezett szavára le kell oldani a zárolását (`unfinalize`, soha nem automatikusan). Javaslat: az owner a csoportból kiválasztja, melyik marad; alapértelmezés: a legkisebb azonosító marad.
2. **Szöveg:** ugyanaz a szerzői folyamat, mint az R1-nél (`docs/REPAIR-R1-AUTHORING.md`): soronként 10 különböző változat × 2 hangulat-készlet, a kemény ellenőrzők (`repair_check`) kiegészítve: a v1 és minden változat egyedi a beszélő MINDEN elfogadott és javított sora között (a `taken` ellenőrzés már nézi a végleges sorokat).
3. **Gyártás:** a már kész javító lánc **staged körként** (`./repair.sh start --round u1`, külön gyökér `$DATA/v3u1`, klippenként 20 take, duplikált mondat elleni védelem, rollback); részletek a 4. pontban.
4. **Review:** a zárolt nézetben a zárolt take mellett staged jelöltek jelennek meg („🆕 U1 jelöltek”); a régi végleges csak az owner kifejezett szavára cserélődik (`unfinalize` + váltás; a `finals` hash-ek frissülnek, a 2. gen utófeldolgozás újra lefut).
5. **Záró ellenőrzés:** `run.accepted_audit` újra: 0 duplikált csoport, ez a kapu a végső telepítés előtt.
6. **Mellékhatás:** az MvM származtatott klipek (3. fázis) a normál sor szövegéből készülnek, ezért az egyedi szövegek az MvM-be is átmennek.

## 2. Beszélők közti szóismétlés (szó-tikek)

A leggyakoribb tartalmas szavak (≥8 sor, ≥3 beszélő, `overused_words.tsv`) közül a gyanúsak, amelyek egy-két szerző „tikjének” hatnak:

| Szó | Sor | Beszélők | Fő használó |
|---|---|---|---|
| átkozott | 95 | 10 | sniper 32, demoman 26, scout 22 |
| fenébe | 47 | 12 | engineer 8, scout 8, demoman 7 |
| pokolba | 47 | 11 | blutarch 13, redmond 11 |
| haver | 53 | 9 | sniper 26, scout 12 |
| hülye | 26 | 11 | scout 7 |
| tökfej | 26 | 4 | sniper 13, scout 9, demoman 3 |
| féreg | 23 | 3 | soldier 15, sniper 7 |
| gyáva | 23 | 7 | heavy 9, soldier 6 |
| szép | 202 | 14 | pauling 43, sniper 29 („szép munka”) |
| fiúk | 107 | 8 | demoman 37, engineer 23, soldier 23 |

Megjegyzés: a „gépágyús”, „doktor”, „mérnök”, „felderítő” stb. a játék szerepnevei, a „fiúk”, „szép” pedig általános megszólítások: ezek természetesen ismétlődnek, nem tik.

### Tulajdonosok és keret (V-menet, az U1 szerzésben már él)
- **Tulajdonos:** tökfej = sniper · átkozott = soldier + sniper · féreg = soldier · gyáva = heavy · pokolba = blutarch/redmond/mann_brothers · haver = sniper. Más beszélő sorában a szó cserére jelölt.
- **Gárdaszintű keret:** a „hülye” és a „fenébe” legfeljebb 12 sor az egész szereplőgárdában, bármely beszélőnél.
- **Szerzési szabály (él):** a tik-szavak nem lehetnek v1, és legfeljebb 2 változatban szerepelhetnek; a `run.accepted_audit` továbbra is méri és jelenti a keretet.
- **Záró ellenőrzés:** `overused_words.tsv` újra; a keret feletti szavak száma legyen 0.

## 3. Sorrend és ütemezés
R1 javítás lefut → az owner átnézi az új take-eket (R2: szöveges kérések) → **U1 renderelés** (staged kör az R1 után, egyszerre egy GPU munka) → az owner átnézi a jelölteket; zárolt klipet csak az owner szavára cserélünk → MvM fázis (v3) befejezése → 3. fázis (derive, csak 0 elutasított mellett) → visszhang utófeldolgozás → új preview → végső QA.

## 4. Az U1 kör állapota (2026-12-16)
- **Szerzés KÉSZ:** 710/710 klip, 38 fájl `translation/repair_u1/*.tsv`, klippenként 10 szóváltozat × 2 érzelem-tag készlet (ugyanaz a formátum és ellenőrző, mint az R1-nél). Ellenőrzés: `python -m run.repair_check translation/repair_u1/*.tsv --dossier $DATA/state/repair/u1/dossier` → 710 sor, 0 hiba. Dossier: `$DATA/state/repair/u1/dossier`, kötegek: `agent/repair/u1/batches`.
- **Renderelés = staged kör ugyanazzal a javító lánccal:** `./repair.sh start --round u1` (a partial mód implikált), saját gyökér `$DATA/v3u1`, klippenként **20 take (A–T)** — az elfogadott régi szöveg NEM renderelődik újra —, ismétlődő mondat kapuja. Terv: **43 köteg, 710 × 20 = 14 200 take**. Csak az R1 futása után indul.
- **Staged:** az új bejegyzések KIZÁRÓLAG a `$STATE/repair/u1/candidates.json`-ba kerülnek; a `finals`, `verdicts`, `rejects`, `candidates.json` és a zárolt masterek érintetlenek. Az `active.json` a kört `active: false`-ként tartja nyilván, ezért a véglegesítés és a preview továbbra is a zárolt take-eket használja.
- **Dashboard:** a zárolt nézetben a zárolt take mellett látszanak a staged take-ek („🆕 U1 jelöltek”, szűrő: „Csak ahol van U1 jelölt”).
- **Csere csak az owner szavára:** zárolt klip cseréje = `unfinalize` + váltás, soha nem automatikus.
- **Kiejtési szótár:** `mapping/pron_dictionary.tsv` a mért take-ekből frissítve (3 276 sor `MEASURED_V3`, a nyomás/micsoda/segíts már SWAP); a szerzés idején érvényes szótár megőrizve: `mapping/pron_dictionary.r1_authoring.tsv` (`repair_check --dict`).
