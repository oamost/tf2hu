# Projekt-állapot

Hol tart a magyar szinkron, szakaszonként és beszélőnként. A táblázatokat a `docs/render_status.py` generálja a valós adatokból
(`python docs/render_status.py`, a projekt-venv Pythonjával; csak olvas), a README tetején látható ábra is ugyanebből készül.

## Szakaszok

| Szakasz | Mit jelent | Állapot |
|---|---|---|
| **Adat és szöveg** | az eredeti angol hangok kinyerése, fordítás, érzelem-címkék, kiejtési szótár, 26 RVC-hangmodell | kész |
| **1. fázis** | normál beszéd: 251 köteg, 7 636 klip, soronként 15 változat (take) | kész |
| **Review** | a projekt gazdája minden klipet meghallgatott; elfogadás vagy elutasítás | kész a jelenlegi anyagra: **0 nyitott elutasítás** |
| **Javító körök** | R1 (az elutasítottak újragyártása), R2 (a gazda konkrét kérései) | kész |
| **Preview a játékban** | az elfogadott klipek utófeldolgozva, külön overlay-ként telepítve | kész (7 598 klip) |
| **3. fázis (származtatott MvM)** | az MvM robot-sorok közül azok, amelyek szó szerint megegyeznek egy normál sorral: az elfogadott normál take-ből készülnek, új TTS nélkül | fut / a legfrissebb állapot lent |
| **2. fázis (saját szövegű MvM)** | az MvM-sorok, amelyeknek nincs normál párjuk: új TTS kell hozzájuk | **kész** |
| **U1 (egyediség)** | az ismétlődő mondatok és szó-tikek cseréje új szövegre (710 klip) | **szünetel** (36/43 köteg) |
| **Release csomag** | minden véglegesített magyar klip egy telepíthető 7z-ben, telepítési útmutatóval | a 3. fázis után készül |

## Számok

<!-- BEGIN GENERATED (docs/render_status.py) -->

*Generálva: 2026-12-17 10:55 (a `review.db` `finals` tábla alapján; kézzel ne szerkeszd).*

| Mutató | Klip |
|---|---:|
| Véglegesített sor összesen | **10 194** |
| ebből magyar hang (normál beszéd) | 7 321 |
| ebből magyar hang (MvM robot-sorok) | 1 113 |
| ebből angolul marad | 1 760 |

| Beszélő | Magyar | MvM | Angolul marad | Összesen |
|---|---:|---:|---:|---:|
| heavy | 637 | 459 | 228 | 1 324 |
| scout | 798 | 27 | 233 | 1 058 |
| demoman | 437 | 373 | 212 | 1 022 |
| engineer | 525 | 230 | 196 | 951 |
| soldier | 710 | 0 | 197 | 907 |
| sniper | 723 | 0 | 137 | 860 |
| administrator | 799 | 0 | 3 | 802 |
| merasmus | 706 | 0 | 61 | 767 |
| spy | 585 | 0 | 125 | 710 |
| medic | 417 | 21 | 153 | 591 |
| pauling | 343 | 0 | 0 | 343 |
| pyro | 42 | 3 | 186 | 231 |
| wheatley | 201 | 0 | 23 | 224 |
| bombinomicon | 134 | 0 | 0 | 134 |
| blutarch | 128 | 0 | 3 | 131 |
| redmond | 108 | 0 | 3 | 111 |
| mann_brothers | 28 | 0 | 0 | 28 |
| **Összesen** | **7 321** | **1 113** | **1 760** | **10 194** |

<!-- END GENERATED -->

**Oszlopok:** a *Magyar* és az *MvM* oszlop a véglegesített (zárolt) magyar hangklipeket számolja (normál beszéd, illetve MvM robot-sorok, a származtatottakat is), az *Angolul marad* a véglegesített sorokat, amelyeknél az eredeti angol hang szól
(nem-beszéd, sfx, robot-hangok és amit a gazda angolul hagyott). A **normál beszédből minden elkészült**, és a saját szövegű MvM-sorok (2. fázis) is kész vannak.
A klip-azonosító nélküli nem-beszéd sorok (722 db, főleg „angolul marad”) nem szerepelnek a beszélőnkénti számokban.

## Játékmódok lefedettsége

A lefedettség a szinkronizálható, magyar szövegű sorokhoz készült magyar hangfelvételek aránya; ahol nincs magyar, ott az angol eredeti szól.

<!-- BEGIN GENERATED:modes (docs/render_status.py) -->

*Generálva: 2026-12-17 10:55 (a review.db finals tábla alapján; kézzel ne szerkeszd).*

| Játékmód | Szinkronizálható sor | Magyar hang | Magyar lefedettség | Angolul marad | Hátravan | Állapot |
|---|---:|---:|---:|---:|---:|---|
| Casual mód | 4 081 | 3 743 | 91,7 % | 338 | 0 | kész |
| Competitive mód | 920 | 911 | 99,0 % | 9 | 0 | kész |
| Mann vs. Machine (MvM) | 3 600 | 1 113 | 30,9 % | 129 | 2 358 | folyamatban (derive) |
| Halloween mód | 1 171 | 1 104 | 94,3 % | 67 | 0 | kész |
| Tough Break esemény | 120 | 118 | 98,3 % | 2 | 0 | kész |
| Pauling / szerződések | 307 | 307 | 100,0 % | 0 | 0 | kész |
| Killstreak | 22 | 22 | 100,0 % | 0 | 0 | kész |
| Tauntok (minden mód) | 1 205 | 915 | 75,9 % | 290 | 0 | kész |
| Tárgyak / fegyverek | 219 | 201 | 91,8 % | 18 | 0 | kész |
| **Összesen** | **11 645** | **8 434** | **72,4 %** | **853** | **2 358** | |

<!-- END GENERATED:modes -->

## Miért maradt angolul egyes klip?

A klipenkénti lista: `docs/english-clips.tsv`.

<!-- BEGIN GENERATED:english (docs/render_status.py) -->

*Generálva: 2026-12-17 10:55 (a review.db finals tábla alapján; kézzel ne szerkeszd).*

| Ok | Klip |
|---|---:|
| Nem-beszéd hang (nevetés, kiáltás, mormogás, hanghatás) | 1 083 |
| A gazda a review-ban „angol maradjon” jelölést adott | 380 |
| A gazda kérésére angol marad (`mapping/keep_original.tsv`) | 357 |
| Minta alapján angolul hagyva (gépi javaslat, utólag átnézhető) | 116 |
| **Összesen** | **1 936** |

<!-- END GENERATED:english -->

*A lista a véglegesített angol sorok mellett a még nem véglegesített, de eleve angolul maradó nem-beszéd sorokat is tartalmazza.*

## Feladatok

| # | Feladat | Állapot |
|---|---|---|
| 1 | 1. fázis: normál beszéd | kész |
| 2 | Review a dashboardon | kész a jelenlegi anyagra |
| 3 | R1 és R2 javító kör | kész (1 194 + 118 klip) |
| 4 | Preview a játékban | kész |
| 5 | 3. fázis: származtatott MvM, majd release csomag | folyamatban |
| 6 | 2. fázis: saját szövegű MvM | kész |
| 7 | U1: egyediség (ismétlődő mondatok cseréje) | szünetel, a gazda szavára folytatódik |
| 8 | Teljes újraépítés nulláról (`rebuild.sh` frissítése a jelenlegi pipeline-ra) | todo |
| 9 | A `line_audit.tsv` jelöltjeinek átnézése (hivatalos angol szöveg és fordítás eltérései) | todo |

A korábban elkészült munka: [DONE.md](DONE.md).
