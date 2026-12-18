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
| **Végleges csomag a játékban** | az elfogadott klipek utófeldolgozva, `tf2hu_hungarian_vo` néven telepítve | kész (10 008 klip) |
| **3. fázis (származtatott MvM)** | az MvM robot-sorok közül azok, amelyek szó szerint megegyeznek egy normál sorral: az elfogadott normál take-ből készülnek, új TTS nélkül | kész (2 410 sor) |
| **2. fázis (saját szövegű MvM)** | az MvM-sorok, amelyeknek nincs normál párjuk: új TTS kell hozzájuk | **kész** |
| **U1 (egyediség)** | az ismétlődő mondatok és szó-tikek cseréje új szövegre (710 klip) | **jövőbeli frissítés jelölt** (36/43 köteg) |
| **Release csomag** | minden véglegesített magyar klip egy telepíthető 7z-ben, telepítési útmutatóval | kész (v0.95: GitHub Releases, NexusMods) |

## Számok

<!-- BEGIN GENERATED (docs/render_status.py) -->

*Generálva: 2026-12-18 08:28 (a `review.db` `finals` tábla alapján; kézzel ne szerkeszd).*

| Mutató | Klip |
|---|---:|
| Véglegesített sor összesen | **11 768** |
| ebből magyar hang (normál beszéd) | 7 321 |
| ebből magyar hang (MvM robot-sorok) | 2 687 |
| ebből angolul marad | 1 760 |

| Beszélő | Magyar | MvM | Angolul marad | Összesen |
|---|---:|---:|---:|---:|
| heavy | 637 | 620 | 228 | 1 485 |
| scout | 798 | 410 | 233 | 1 441 |
| soldier | 710 | 421 | 197 | 1 328 |
| sniper | 723 | 326 | 137 | 1 186 |
| demoman | 437 | 373 | 212 | 1 022 |
| engineer | 525 | 230 | 196 | 951 |
| spy | 585 | 126 | 125 | 836 |
| administrator | 799 | 0 | 3 | 802 |
| merasmus | 706 | 0 | 61 | 767 |
| medic | 417 | 132 | 153 | 702 |
| pauling | 343 | 0 | 0 | 343 |
| pyro | 42 | 49 | 186 | 277 |
| wheatley | 201 | 0 | 23 | 224 |
| bombinomicon | 134 | 0 | 0 | 134 |
| blutarch | 128 | 0 | 3 | 131 |
| redmond | 108 | 0 | 3 | 111 |
| mann_brothers | 28 | 0 | 0 | 28 |
| **Összesen** | **7 321** | **2 687** | **1 760** | **11 768** |

<!-- END GENERATED -->

**Oszlopok:** a *Magyar* és az *MvM* oszlop a véglegesített (zárolt) magyar hangklipeket számolja (normál beszéd, illetve MvM robot-sorok, a származtatottakat is), az *Angolul marad* a véglegesített sorokat, amelyeknél az eredeti angol hang szól
(nem-beszéd, sfx, robot-hangok és amit a gazda angolul hagyott). A **normál beszédből minden elkészült**, és a saját szövegű MvM-sorok (2. fázis) is kész vannak.
A klip-azonosító nélküli nem-beszéd sorok (722 db, főleg „angolul marad”) nem szerepelnek a beszélőnkénti számokban.

## Játékmódok lefedettsége

A lefedettség csak azokat a sorokat számolja, amelyeknek magyarul kell megszólalniuk (szinkronizálható, magyar szövegű sorok): azt mutatja, hogy ezekből mennyihez van kész magyar hangfelvétel. A tudatosan angolul maradó sorok (nem-beszéd sfx és zörejek, a gazda által angolul hagyott sorok, magyar pár vagy magyar felvétel nélküli MvM sorok) nem részei a százaléknak: az *Angolul marad* oszlop és a következő rész sorolja fel őket; ahol nincs magyar, ott az angol eredeti szól.

<!-- BEGIN GENERATED:modes (docs/render_status.py) -->

*Generálva: 2026-12-18 08:28 (a review.db finals tábla alapján; kézzel ne szerkeszd).*

| Játékmód | Szinkronizálható sor | Magyar hang | Magyar lefedettség | Angolul marad | Állapot |
|---|---:|---:|---:|---:|---|
| Casual mód | 3 743 | 3 743 | 100,0 % | 140 | kész |
| Competitive mód | 911 | 911 | 100,0 % | 2 | kész |
| Mann vs. Machine (MvM) | 2 687 | 2 687 | 100,0 % | 849 | kész |
| Halloween mód | 1 104 | 1 104 | 100,0 % | 67 | kész |
| Tough Break esemény | 118 | 118 | 100,0 % | 0 | kész |
| Pauling / szerződések | 307 | 307 | 100,0 % | 0 | kész |
| Killstreak | 22 | 22 | 100,0 % | 0 | kész |
| Tauntok (minden mód) | 915 | 915 | 100,0 % | 90 | kész |
| Tárgyak / fegyverek | 201 | 201 | 100,0 % | 16 | kész |
| **Összesen** | **10 008** | **10 008** | **100,0 %** | **1 164** | |

<!-- END GENERATED:modes -->

## Miért maradt angolul egyes klip?

A klipenkénti lista: `docs/english-clips.tsv`.

<!-- BEGIN GENERATED:english (docs/render_status.py) -->

*Generálva: 2026-12-18 08:28 (a review.db finals tábla alapján; kézzel ne szerkeszd).*

| Ok | Klip |
|---|---:|
| Nem-beszéd hang (nevetés, kiáltás, mormogás, hanghatás) | 1 083 |
| A gazda a review-ban „angol maradjon” jelölést adott | 380 |
| A gazda kérésére angol marad (`mapping/keep_original.tsv`) | 357 |
| Minta alapján angolul hagyva (gépi javaslat, utólag átnézhető) | 116 |
| Nincs magyar párja (származtatott MvM sor) | 182 |
| Nincs magyar felvétele (MvM sor) | 602 |
| **Összesen** | **2 720** |

<!-- END GENERATED:english -->

*A lista a véglegesített angol sorokat és a nem véglegesített, angolul maradó sorokat is tartalmazza (nem-beszéd, valamint magyar pár vagy magyar felvétel nélküli MvM sorok).*

## Feladatok

| # | Feladat | Állapot |
|---|---|---|
| 1 | 1. fázis: normál beszéd | kész |
| 2 | Review a dashboardon | kész a jelenlegi anyagra |
| 3 | R1 és R2 javító kör | kész (1 194 + 118 klip) |
| 4 | Végleges csomag a játékban | kész |
| 5 | 3. fázis: származtatott MvM és a release csomag | kész |
| 6 | 2. fázis: saját szövegű MvM | kész |
| 7 | U1: egyediség (ismétlődő mondatok cseréje) | jövőbeli frissítés jelölt |
| 8 | Teljes újraépítés nulláról (`rebuild.sh` frissítése a jelenlegi pipeline-ra) | todo |
| 9 | A `line_audit.tsv` jelöltjeinek átnézése (hivatalos angol szöveg és fordítás eltérései) | todo |

A korábban elkészült munka: [DONE.md](DONE.md).
