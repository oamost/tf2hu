# R1 szerzői v1 audit (2026-12-15)

Read-only vizsgálat a `translation/repair_r1/*.tsv` 1 194 szerzői sorának **v1** szövegén (17 beszélő), a `run.accepted_audit.norm`
normalizálásával (csak szavak: tag, írásjel, kis/nagybetű nélkül). Az elfogadott véglegeseket a `run.accepted_audit.accepted_texts()`
adta (`review.db` `finals` + `verdicts` + `candidates.json`, 6 410 klip). Minden futás `nice -n 19`, csak szöveg, audio nélkül.
Segédszkript: `/tmp/r1_v1_audit.py` (nem része a repónak). Beszélő = az id prefixe (MB -> mann_brothers).

**Összesítés: (1) 0 ismétlődő v1-csoport, (2) 1 ütközés elfogadott véglegessel, (3) 124 tic-találat 11 szóból.**

## 1. Egy beszélőn belül ismétlődő v1 — 0 találat

1 194 sorból egyetlen (beszélő, normalizált v1) kulcs sem fordul elő kétszer; a szerzők a megjegyzésekben láthatóan tudatosan
kerülték a duplikátumokat (pl. ADMIN-0233 / ADMIN-0346: „v1 differs from …”). Két független parse is ugyanezt adta.

## 2. V1, amely szó szerint egy már elfogadott véglegessel egyezik (azonos beszélő) — 1 találat

| beszélő | szerzői id | egyező végleges id | v1 |
|---|---|---|---|
| engineer | ENGIN-0272 | ENGIN-0271 (take J: `[angry][emphasis] Jobb felé.`) | Jobb felé! |

Az ENGIN-0272 nyitott elutasítás (`újra kell generálni`), a v1 viszont szó szerint megismétli az ENGIN-0271-re már elfogadott
„Jobb felé.” mondatot, tehát ugyanaz a szöveg kétszer kerülne a készletbe. Javítás: a sor új v1-et kap (a többi 9 változat közül
egyik sem egyezik a véglegessel).

## 3. Cross-speaker tic-szavak a v1-ben — 124 találat, 11 szóból, 14 beszélőben

Szótövekkel számolva (tökfej*, átkoz*, haver*, fenébe, pokolba*, féreg*, hüly*, gyáv*, szép*, fiú*, doktor*), ezért a képzett alakok
(doktorod, doktoráltam, pokolban, szépség, hülyeség, fiú, gyávák …) is benne vannak.

| szó | találat | beszélő | előforduló alakok | azonosítók beszélőnként |
|---|---|---|---|---|
| fiúk | 36 | 6 | fiú, fiúk | engineer (10): ENGIN-0025, ENGIN-0040, ENGIN-0041, ENGIN-0050, ENGIN-0111, ENGIN-0216, ENGIN-0218, ENGIN-0294, ENGIN-0298, ENGIN-0358; soldier (10): SOLDI-0047, SOLDI-0057, SOLDI-0068, SOLDI-0073, SOLDI-0075, SOLDI-0686, SOLDI-0934, SOLDI-0977, SOLDI-1021, SOLDI-1255; demoman (8): DEMOM-0077, DEMOM-0084, DEMOM-0091, DEMOM-0097, DEMOM-0101, DEMOM-0112, DEMOM-0204, DEMOM-0240; scout (6): SCOUT-1058, SCOUT-1188, SCOUT-1266, SCOUT-1289, SCOUT-1297, SCOUT-1483; bombinomicon (1): BOMBI-0012; redmond (1): REDMO-0106 |
| doktor | 24 | 8 | doktor, doktorod, doktoráltam | engineer (7): ENGIN-0013, ENGIN-0112, ENGIN-0113, ENGIN-0195, ENGIN-0310, ENGIN-0314, ENGIN-0462; heavy (4): HEAVY-0083, HEAVY-0296, HEAVY-0300, HEAVY-0542; spy (4): SPY-0343, SPY-0433, SPY-0436, SPY-0701; scout (3): SCOUT-0962, SCOUT-0963, SCOUT-0964; demoman (2): DEMOM-0239, DEMOM-0374; medic (2): MEDIC-0334, MEDIC-0346; pauling (1): PAULI-0334; soldier (1): SOLDI-0928 |
| pokolba | 17 | 9 | pokolba, pokolban | blutarch (4): BLUTA-0001, BLUTA-0014, BLUTA-0047, BLUTA-0055; demoman (3): DEMOM-0085, DEMOM-0220, DEMOM-0273; mann_brothers (3): MB-0007, MB-0023, MB-0024; redmond (2): REDMO-0091, REDMO-0107; bombinomicon (1): BOMBI-0021; engineer (1): ENGIN-0394; merasmus (1): MERAS-0760; soldier (1): SOLDI-1021; spy (1): SPY-0650 |
| haver | 13 | 5 | haver, haverok | scout (6): SCOUT-0051, SCOUT-0068, SCOUT-0973, SCOUT-1338, SCOUT-1601, SCOUT-1669; demoman (3): DEMOM-0191, DEMOM-0276, DEMOM-0280; merasmus (2): MERAS-0178, MERAS-0179; soldier (1): SOLDI-0755; wheatley (1): WHEAT-0066 |
| szép | 12 | 9 | szép, szépség | mann_brothers (2): MB-0027, MB-0028; merasmus (2): MERAS-0046, MERAS-0203; spy (2): SPY-0472, SPY-0565; bombinomicon (1): BOMBI-0010; engineer (1): ENGIN-0262; heavy (1): HEAVY-0434; medic (1): MEDIC-0201; pauling (1): PAULI-0312; pyro (1): PYRO-0172 |
| átkozott | 5 | 3 | átkozott, átkozottul | demoman (3): DEMOM-0067, DEMOM-0085, DEMOM-0325; medic (1): MEDIC-0042; scout (1): SCOUT-1487 |
| féreg | 5 | 1 | féreg | soldier (5): SOLDI-1187, SOLDI-1221, SOLDI-1275, SOLDI-1323, SOLDI-1340 |
| hülye | 4 | 4 | hülye, hülyeség | merasmus (1): MERAS-0524; scout (1): SCOUT-1719; spy (1): SPY-0756; wheatley (1): WHEAT-0224 |
| tökfej | 3 | 3 | tökfej, tökfejek | bombinomicon (1): BOMBI-0010; scout (1): SCOUT-1028; soldier (1): SOLDI-1186 |
| fenébe | 3 | 3 | fenébe | engineer (1): ENGIN-0359; merasmus (1): MERAS-0564; soldier (1): SOLDI-0075 |
| gyáva | 2 | 2 | gyáva, gyávák | merasmus (1): MERAS-0458; soldier (1): SOLDI-0822 |

Értékelés: a `tökfej`/`fenébe`/`gyáva`/`hülye`/`átkozott` alacsony számú, de a `fiúk` (36 találat, 6 beszélő, ezen belül a **demoman 8 és a
soldier 10** sorból) és a `doktor` (24, 8 beszélő; az engineer 7, a heavy 4 és a spy 4) már egy szerző kezét mutatja: ezeknél a
`docs/UNIQUENESS-PLAN.md` szellemében csökkenteni kell (főleg a nem soldier/scout sorokban, ahol nem jellemhű). A `féreg` csak a
soldiernél van meg 5×, az nem cross-speaker tic, de beszélőn belül ismétlődő fordulat.

## 4. Sok v1-sorban és sok beszélőnél visszatérő szavak (>= 15 sor, >= 3 beszélő, hossz >= 5, funkciószavak nélkül) — 6 szó

| szó | sorok | beszélők | példa azonosítók |
|---|---|---|---|
| bomba | 29 | 8 | ADMIN-0114, DEMOM-0304, DEMOM-0923, ENGIN-0322, ENGIN-0323, ENGIN-0373, HEAVY-0334, MERAS-0179 |
| merasmus | 27 | 3 | MERAS-0012, MERAS-0048, MERAS-0098, MERAS-0155, MERAS-0159, MERAS-0167, DEMOM-0316, DEMOM-0318 |
| doktor | 22 | 8 | DEMOM-0239, DEMOM-0374, ENGIN-0112, ENGIN-0113, ENGIN-0195, ENGIN-0310, ENGIN-0314, ENGIN-0462 |
| kocsi | 18 | 5 | DEMOM-0085, DEMOM-0088, DEMOM-0091, DEMOM-0101, HEAVY-0141, HEAVY-0167, MERAS-0613, SNIPE-0627 |
| gyere | 15 | 6 | DEMOM-0204, DEMOM-0898, DEMOM-0900, DEMOM-0906, ENGIN-0846, MERAS-0179, MERAS-0759, SCOUT-1289 |
| lövész | 15 | 3 | BOMBI-0043, PAULI-0239, PAULI-0263, PAULI-0264, PAULI-0267, PAULI-0268, PAULI-0269, PAULI-0270 |

A `merasmus` tulajdonnév (a karakter neve a saját és a róla szóló sorokban), a `lövész` a sniper osztály magyar neve: egyik sem stílustic.
A `bomba` a játék tárgya, elfogadható. Figyelmet érdemel a `kocsi` (5 beszélő, 18 sor, főleg demoman/heavy/merasmus pályanevekben) és a
`gyere` felszólítás (6 beszélő) — ezek a review-nál jelölhetők, de nem sürgősek.

## Következtetés

A szerzői v1-ek a legfontosabb kapun (beszélőn belüli ismétlődés) tisztán átmennek (0), a végleges-készlettel egyetlen ütközés van
(ENGIN-0272, javítandó), a tic-szavak közül a `fiúk` és a `doktor` a két igazi cross-speaker tic (36 + 24 találat), a többi szó
2–17 találat között van és beszélőnként jellemhű. A 4. pont 6 szava közül 2 tulajdonnév/osztálynév, a maradék 4 elfogadható.
