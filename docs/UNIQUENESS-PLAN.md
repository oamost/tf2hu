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

### Terv (U-menet)
1. **Owner döntése előtte:** a zárolt (véglegesített) klipekhez nem nyúlunk. A felesleges klip átírásához az owner kifejezett szavára le kell oldani a zárolását (`unfinalize`, soha nem automatikusan). Javaslat: az owner a csoportból kiválasztja, melyik marad; alapértelmezés: a legkisebb azonosító marad.
2. **Szöveg:** ugyanaz a szerzői folyamat, mint az R1-nél (`docs/REPAIR-R1-AUTHORING.md`): soronként 10 különböző változat × 2 hangulat-készlet, a kemény ellenőrzők (`repair_check`) kiegészítve: a v1 és minden változat egyedi a beszélő MINDEN elfogadott és javított sora között (a `taken` ellenőrzés már nézi a végleges sorokat).
3. **Gyártás:** a már kész javító lánc új körként (`r3`, külön gyökér `$DATA/v3r3`, 22 take/klip, duplikált mondat elleni védelem, rollback). Becsült méret: 466 klip ≈ 10 000 take ≈ 6 óra GPU.
4. **Review:** az új take-ek szürkén jelennek meg (🔧), az owner elfogadja/elutasítja; a régi végleges csak az elfogadás pillanatában cserélődik (a `finals` hash-ek frissülnek, a 2. gen utófeldolgozás újra lefut).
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

Megjegyzés: a „gépágyús”, „doktor”, „mérnök”, „felderítő” stb. a játék szerepnevei, ezek természetesen ismétlődnek, nem tik.

### Terv (V-menet)
1. **Szabály (már él a szerzésben):** a legutóbbi R1 kötegektől (demoman.03, medic.02, sniper.00–) a szerzők utasítást kapnak: a tik-szavak nem lehetnek v1, és legfeljebb 2 változatban szerepelhetnek. Ez az új szövegeket már védi.
2. **Szójegyzék karakterenként:** a tik-szavak „tulajdonost” kapnak (például „tökfej” = csak sniper, „átkozott” = soldier, „féreg” = soldier, „gyáva” = heavy, „pokolba” = blutarch/redmond); más beszélő sorában a szó cserére jelölt.
3. **Mennyiségi keret:** szavanként legfeljebb 12 sor az egész szereplőgárdában és legfeljebb 5 beszélőnként, kivéve a „tulajdonost”. A `run.accepted_audit` ezt számolja és jelenti.
4. **Végrehajtás:** a jelölt sorok az U-menettel együtt kerülnek átírásra (ugyanaz a szerzői és gyártó lánc), hogy egy klipet csak egyszer kelljen újragyártani és újra meghallgatni.
5. **Záró ellenőrzés:** `overused_words.tsv` újra; a keret feletti szavak száma legyen 0.

## 3. Sorrend és ütemezés
R1 javítás lefut → az owner átnézi az új take-eket (R2: szöveges kérések) → **U+V menet** (egyedi szövegek, szó-tikek; owner jóváhagyja a zárolás-feloldást) → MvM fázis (v3) befejezése → 3. fázis (derive, csak 0 elutasított mellett) → visszhang utófeldolgozás → új preview → végső QA.
