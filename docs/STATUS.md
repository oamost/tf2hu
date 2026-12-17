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
| **2. fázis (saját szövegű MvM)** | az MvM-sorok, amelyeknek nincs normál párjuk: új TTS kell hozzájuk | **szünetel** (14/35 köteg) |
| **U1 (egyediség)** | az ismétlődő mondatok és szó-tikek cseréje új szövegre (710 klip) | **szünetel** (36/43 köteg) |
| **Release csomag** | minden véglegesített magyar klip egy telepíthető 7z-ben, telepítési útmutatóval | a 3. fázis után készül |

## Számok

<!-- BEGIN GENERATED (docs/render_status.py) -->

*Generálva: 2026-12-17 10:16 (a `review.db` `finals` tábla és a `state/v3/plan.json` alapján; kézzel ne szerkeszd).*

| Mutató | Klip |
|---|---:|
| Véglegesített sor összesen | **10 194** |
| ebből magyar hang (normál beszéd) | 7 321 |
| ebből magyar hang (MvM robot-sorok) | 1 113 |
| ebből angolul marad | 1 760 |
| Saját szövegű MvM-sor (2. fázis), amelyet még nem gyártottunk le | 602 |

| Beszélő | Magyar | MvM | Angolul marad | Összesen | Saját szövegű MvM, még nem legyártott |
|---|---:|---:|---:|---:|---:|
| heavy | 637 | 459 | 228 | 1 324 | 0 |
| scout | 798 | 27 | 233 | 1 058 | 268 |
| demoman | 437 | 373 | 212 | 1 022 | 0 |
| engineer | 525 | 230 | 196 | 951 | 0 |
| soldier | 710 | 0 | 197 | 907 | 112 |
| sniper | 723 | 0 | 137 | 860 | 115 |
| administrator | 799 | 0 | 3 | 802 | 0 |
| merasmus | 706 | 0 | 61 | 767 | 0 |
| spy | 585 | 0 | 125 | 710 | 107 |
| medic | 417 | 21 | 153 | 591 | 0 |
| pauling | 343 | 0 | 0 | 343 | 0 |
| pyro | 42 | 3 | 186 | 231 | 0 |
| wheatley | 201 | 0 | 23 | 224 | 0 |
| bombinomicon | 134 | 0 | 0 | 134 | 0 |
| blutarch | 128 | 0 | 3 | 131 | 0 |
| redmond | 108 | 0 | 3 | 111 | 0 |
| mann_brothers | 28 | 0 | 0 | 28 | 0 |
| **Összesen** | **7 321** | **1 113** | **1 760** | **10 194** | **602** |

<!-- END GENERATED -->

**Oszlopok:** a *Magyar* és az *MvM* oszlop a véglegesített (zárolt) magyar hangklipeket számolja (normál beszéd, illetve MvM robot-sorok, a származtatottakat is), az *Angolul marad* a véglegesített sorokat, amelyeknél az eredeti angol hang szól
(nem-beszéd, sfx, robot-hangok és amit a gazda angolul hagyott). A **normál beszédből minden elkészült**: az utolsó oszlop kizárólag a **saját szövegű MvM-sorokat** számolja, amelyeket a szünetelő 2. fázis még nem gyártott le
(scout, sniper, soldier, spy); ezek a játékban angolul szólnak, amíg a fázis nem fut le. A klip-azonosító nélküli nem-beszéd sorok (722 db, főleg „angolul marad”) nem szerepelnek a beszélőnkénti számokban.

## Feladatok

| # | Feladat | Állapot |
|---|---|---|
| 1 | 1. fázis: normál beszéd | kész |
| 2 | Review a dashboardon | kész a jelenlegi anyagra |
| 3 | R1 és R2 javító kör | kész (1 194 + 118 klip) |
| 4 | Preview a játékban | kész |
| 5 | 3. fázis: származtatott MvM, majd release csomag | folyamatban |
| 6 | 2. fázis: saját szövegű MvM (602 klip) | szünetel, a gazda szavára folytatódik |
| 7 | U1: egyediség (ismétlődő mondatok cseréje) | szünetel, a gazda szavára folytatódik |
| 8 | Teljes újraépítés nulláról (`rebuild.sh` frissítése a jelenlegi pipeline-ra) | todo |
| 9 | A `line_audit.tsv` jelöltjeinek átnézése (hivatalos angol szöveg és fordítás eltérései) | todo |

A korábban elkészült munka: [DONE.md](DONE.md).
