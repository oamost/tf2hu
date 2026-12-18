# tf2hu – Team Fortress 2 magyar szinkron

Youtube videó: https://www.youtube.com/watch?v=4kw0H4jiJ_U

A Team Fortress 2 teljes angol hanganyagának **magyar szinkronja**: a karakterek hangja, hangulata és tempója megmarad, csak magyarul szólalnak meg.
**Verzió: 0.95.** A projekt egy teljes, újraépíthető pipeline: fordítás és érzelem-címkék → mesterséges beszédszintézis → karakterenkénti hangszín-konverzió → emberi review → telepíthető csomag.

A kész csomag a [**GitHub Releases**](https://github.com/oamost/tf2hu/releases) oldalon és a [**NexusMods**](https://www.nexusmods.com/teamfortress2)-on tölthető le ([Letöltések](#letöltések)); ez a repó a pipeline kódját, a magyar fordítást és a szabályokat tartalmazza. A kód és a fordítás **CC BY-NC-SA 4.0** licencű, szabadon forkolható és felhasználható ([Készítők és licenc](#készítők-és-licenc)).

## Tartalomjegyzék

1. **[Állapot](#állapot)**
2. **[Játékmódok lefedettsége](#játékmódok-lefedettsége)** – Casual, Competitive, Mann vs. Machine, Halloween
3. **[Miért maradt angolul egyes klip?](#miért-maradt-angolul-egyes-klip)**
4. **[Hogyan működik](#hogyan-működik)**
5. **[A szinkron telepítése (játékosoknak)](#a-szinkron-telepítése-játékosoknak)**
6. **[Letöltések](#letöltések)**
7. **[Saját build (fejlesztőknek)](#saját-build-fejlesztőknek)**
8. **[A pipeline részletei](#a-pipeline-részletei)**
   - [Soronként 15 változat](#soronként-15-változat)
   - [A kapu és a kiejtés](#a-kapu-és-a-kiejtés)
   - [MvM (Mann vs. Machine) sorok](#mvm-mann-vs-machine-sorok)
   - [Review és javító körök](#review-és-javító-körök)
   - [Utófeldolgozás](#utófeldolgozás)
9. **[A repó felépítése](#a-repó-felépítése)**
10. **[Modellek és licenc](#modellek-és-licenc)**
    - [Licenc és jogi megjegyzések](#licenc-és-jogi-megjegyzések)
11. **[Ismert korlátok](#ismert-korlátok)**
12. **[Dokumentáció](#dokumentáció)**
13. **[A release készítése és paraméterei](#a-release-készítése-és-paraméterei)**
14. **[Készítők és licenc](#készítők-és-licenc)**

---

## Állapot

![A végleges anyag összetétele és beszélőnkénti bontása](docs/img/status.svg)

*Zöld: magyar hang, kék: MvM (robot-sorok), sárga: angolul marad. A kép egy generált pillanatkép, frissítése: `python docs/render_status.py`.*

| Terület | Állapot |
|---|---|
| **Normál beszéd** | kész: minden klipet ember hallgatott meg, **nyitott elutasítás nincs** |
| **Végleges klipek** | zárolva (SHA-256 lenyomattal), a rendszer többé nem nyúl hozzájuk |
| **Származtatott MvM** (a normál sorral egyező robot-sorok) | kész (2 410 sor, automatikusan jóváhagyva) |
| **Végleges csomag a játékban** | telepítve: `tf2hu_hungarian_vo`, 10 008 klip |
| **Release v0.95** | kész: telepíthető 7z + a betanított modelleket is tartalmazó teljes csomag ([GitHub Releases](https://github.com/oamost/tf2hu/releases), [NexusMods](https://www.nexusmods.com/teamfortress2)) |
| **Saját szövegű MvM** (2. fázis) | kész |
| **Jövőbeli frissítés jelölt** | az ismétlődő mondatok cseréje (U1) |

**A végleges anyag beszélőnként** (generált, a `docs/render_status.py` frissíti):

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

**Feladatok:**

| # | Feladat | Állapot |
|---|---|---|
| 1 | 1. fázis: normál beszéd (251 köteg, 7 636 klip) | kész |
| 2 | Review a dashboardon | kész a jelenlegi anyagra |
| 3 | R1 és R2 javító kör (1 194 + 118 klip) | kész |
| 4 | Végleges csomag a játékban | kész |
| 5 | 3. fázis: származtatott MvM és a release csomag (v0.95) | kész |
| 6 | 2. fázis: saját szövegű MvM (a hátralévő klipek) | kész |
| 7 | U1: egyediség (ismétlődő mondatok cseréje) | jövőbeli frissítés jelölt |
| 8 | Teljes újraépítés nulláról (`rebuild.sh` frissítése) | todo |
| 9 | A `line_audit.tsv` jelöltjeinek átnézése | todo |

A részletes számokat beszélőnként és a feladatlistát a [docs/STATUS.md](docs/STATUS.md) tartalmazza.

![A teljes pipeline az extrakciótól a telepítésig](docs/img/pipeline.png)

*Zöld: kész, kék: jövőbeli frissítés jelölt (U1). A forrás: [`docs/pipeline.mmd`](docs/pipeline.mmd) (Mermaid), a renderelő: `docs/render_pipeline.py`.*

![Az emberi review folyamata](docs/img/review.png)

*Kék: emberi lépés, zöld: végleges, sárga: javító kör. A forrás: [`docs/review.mmd`](docs/review.mmd) (Mermaid), a renderelő: `docs/render_pipeline.py`.*

---

## Játékmódok lefedettsége

A lefedettség csak azokat a sorokat számolja, amelyeknek magyarul kell megszólalniuk (szinkronizálható, magyar szövegű sorok): azt mutatja, hogy ezekből mennyihez van kész magyar hangfelvétel. A tudatosan angolul maradó sorok – a nem-beszéd sfx és zörejek, a gazda által angolul hagyott sorok, valamint a magyar pár vagy magyar felvétel nélküli MvM sorok – nem szerepelnek a százalékban; az *Angolul marad* oszlop és a [következő rész](#miért-maradt-angolul-egyes-klip) sorolja fel őket. Az *Állapot* oszlop minden módnál kész; ahol nincs magyar felvétel, ott az angol eredeti hang szól.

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

A cél a teljes magyar szinkron, de néhány klipnél szándékosan az eredeti angol hang marad. Ennek öt fő oka van:

- **Nem-beszéd hang** – nevetés, fájdalomkiáltás, mormogás, köhögés, zörejek: ezeket nem szintetizálja a rendszer, marad az eredeti (`mapping/nonspeech_rules.tsv`).
- **A gazda döntése a review-ban** – a hallgatáskor „angol maradjon” jelölést kapott klip: a magyar változat nem volt elég jó, marad az eredeti.
- **Minta alapján angolul hagyva** – ugyanilyen típusú sorok automatikus javaslattal maradtak angolul (`mapping/keep_original.tsv`); ezek utólag átnézhetők.
- **Nincs magyar párja** – származtatott MvM sor, amelyhez nincs elfogadott normál sor, amiből készülhetne.
- **Nincs magyar felvétele** – MvM robot-sor, amelyhez nem készült magyar felvétel; az eredeti angol hang szól.

A klipekenkénti lista (azonosító, beszélő, útvonal, ok): [`docs/english-clips.tsv`](docs/english-clips.tsv).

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

---

## Hogyan működik

Egy klip útja az angol eredetitől a magyar hangig:

1. **Kinyerés.** A játék 12 728 angol hangfájlja kerül a per-sor táblába (`state/lines.tsv`): ki beszél, mit, milyen hosszan.
2. **Szöveg.** Minden sorhoz magyar fordítás és érzelem-címkék tartoznak (`[angry]`, `[shouting]` stb.), plusz egy kiejtési szótár, ami megmondja, hogy a beszédszintetizátor melyik szót ejti rosszul, és mire érdemes cserélni.
3. **Beszédszintézis.** A **Drama 3** modell soronként 15 változatot (take) készít.
4. **Kapu.** Két független gépi hallgató (Whisper és egy szó szerinti CTC-modell) ellenőrzi, hogy a hang tényleg azt mondja-e, ami a szövegben áll.
5. **Hangszín.** Az **RVC** karakterenként saját modellel átalakítja a hangszínt (a 9 zsoldosnak ember és robot változata is van), majd a hangleválasztó megtisztítja a hangot.
6. **Mastering.** A hangerő és a hangszín az angol eredetihez igazodik, a hossz is.
7. **Review.** Ember hallgatja meg a take-eket a dashboardon, és elfogad vagy elutasít. Az elutasítottakra javító kör készít új változatokat.
8. **Véglegesítés.** Az elfogadott klip zárolódik, innentől változatlan.
9. **Utófeldolgozás és csomag.** Hangerő, basszus és enyhe visszhang (lásd lent), majd a klipek az eredeti formátumban (mp3 / wav) egy telepíthető csomagba kerülnek.

**Mi hol történik:**

| Szakasz | Mi történik | Hol él az eredmény |
|---|---|---|
| **Adat** | az angol hangok kinyerése, per-sor tábla, 26 RVC-modell tanítása | `input/`, `state/lines.tsv`, `rvc/models/` |
| **Szöveg** | fordítás, érzelem-címkék, kiejtési szótár (8 375 szó), 72 kézi szócsere | `translation/`, `mapping/` |
| **1. fázis** | normál beszéd: Drama 3 (15 take/sor) → kapu → RVC → hangleválasztás → mastering | `$DATA/v3/` |
| **Review** | ember hallgatja meg a take-eket, elfogad / elutasít; a véglegesek zárolódnak | `state/review/review.db` |
| **Javító körök** | R1 / R2: az elutasított klipek új változatai; U1: egyediség | `$DATA/v3r1`, `v3r2`, `v3u1` |
| **MvM** | 2. fázis: saját szövegű robot-sorok; 3. fázis: a normál sorral egyezők származtatva | `$DATA/v3/` |
| **Utófeldolgozás** | hangerő, basszus, echo a zárolt masterekből (2. generáció) | `$DATA/preview/boosted` |
| **Csomag** | eredeti formátumú fájlok, 7z + telepítési útmutató | `$DATA/pack`, `$DATA/release` |

A játék **eredeti fájljait a projekt soha nem módosítja**: a magyar hangok egy külön `tf/custom` overlay-ben vannak, amelyet bármikor törölhetsz.

---

## A szinkron telepítése (játékosoknak)

A kész csomag (**v0.95**) egy `tf2hu-magyar-szinkron-v0.95.7z` fájl, benne a `tf2hu_hungarian_vo` mappa és egy `TELEPITES.txt`. Letölthető a repó [GitHub *Releases*](https://github.com/oamost/tf2hu/releases) oldaláról és a [NexusMods](https://www.nexusmods.com/teamfortress2)-ról ([Letöltések](#letöltések)).
Röviden:

1. Lépj ki a Team Fortress 2-ből.
2. Csomagold ki a 7z fájlt (jelszó nincs; Windows: [7-Zip](https://www.7-zip.org), Linux: `7z`).
3. Másold a `tf2hu_hungarian_vo` mappát a játék `tf/custom/` mappájába (Steam → Team Fortress 2 → Tulajdonságok → Telepített fájlok → Tallózás); a végén: `tf/custom/tf2hu_hungarian_vo/sound/...`.
4. Indítsd el a játékot. Ahol nincs magyar felvétel, az eredeti angol hang szól.
5. Eltávolítás: töröld a `tf/custom/tf2hu_hungarian_vo` mappát.

A teljes, lépésenkénti útmutató a csomagban lévő `TELEPITES.txt`.

---

## Letöltések

A kiadások két helyen érhetők el: a [GitHub repó](https://github.com/oamost/tf2hu) [GitHub Releases](https://github.com/oamost/tf2hu/releases) oldalán és a [NexusMods](https://www.nexusmods.com/teamfortress2)-on.

| Fájl | Mit tartalmaz | Kinek |
|---|---|---|
| `tf2hu-magyar-szinkron-v0.95.7z` (~500 MB) | a telepíthető magyar szinkron (`tf2hu_hungarian_vo`) és a `TELEPITES.txt` | játékosoknak |
| `tf2hu-teljes-v0.95.7z.001, .002, …` (~6 GB, 1,9 GB-os kötetek) | a fenti csomag + a 26 betanított RVC-modell + `MODELLEK.txt` | fejlesztőknek, a saját build kihagyja az RVC-tanítást (25–30 óra GPU) |

Mindkét archívum jelszó nélküli 7z, mellettük SHA-256 ellenőrző összeg van. A fájlméret miatt a teljes csomag több kötetben van: minden `.7z.00x` fájlt ugyanabba a mappába kell letölteni, és elég az `.001`-et kicsomagolni.

A `LICENSE` szövege a [CC BY-NC-SA 4.0](https://creativecommons.org/licenses/by-nc-sa/4.0/) oldalon.

---

## Saját build (fejlesztőknek)

A teljes újraépítés nehéz: **Linux, NVIDIA GPU 24 GB VRAM-mal, ~300 GB lemez**, és több tíz óra GPU-idő (az RVC-tanítás önmagában 25–30 óra).
Ezért a legtöbb ember a kész csomagot használja, a repó pedig dokumentáció és kiindulópont.

**Előfeltételek:** `uv`, `git`, `ffmpeg` (rubberband-dal), `cmake`, `ninja`, `gcc`, CUDA 13.x, Team Fortress 2 (Steam). A fejlesztési gép: Arch Linux, RTX 3090 Ti, 46 GB RAM. A pontos verziók: [docs/ENVIRONMENT.md](docs/ENVIRONMENT.md).

```bash
git clone <ennek a repónak az URL-je> && cd tf2hu
./rebuild.sh --list        # a lépések és a becsült idők
./rebuild.sh --dry-run     # kiír mindent, nem futtat semmit
./rebuild.sh               # a lépések egymás után; minden lépés folytatható
```

Az adatok a `TF2HU_DATA` alatt vannak (alapértelmezés `/data/project/tf2hu`, más gépen: `TF2HU_DATA=/valahol ./rebuild.sh`). A repóba semmi generált nem kerül. Részletek: [docs/REBUILD.md](docs/REBUILD.md).

**A fejlesztési gép és a pinelt verziók** (frissítés-ellenőrzés: 2026-12-14; a projekt gazdája úgy döntött, hogy most nem frissítünk, mert a pinelt verziók a már elfogadott klipekkel konzisztensek):

| Elem | Verzió |
|---|---|
| OS, hardver | Arch Linux (kernel 7.3), RTX 3090 Ti 24 GB (sm_86), 16 CPU mag, 46 GB RAM |
| NVIDIA driver / CUDA | 620.85.02 / 13.5.37 |
| gcc / cmake / ninja | 16.2.1 / 4.5.0 / 1.13.2 |
| ffmpeg / Rubber Band / uv | 9.0.2 / 4.0.0 / 0.13.14 |
| .NET SDK (dashboard) | 10.0 |
| **audio.cpp** (a Drama 3 motorja) | v0.9.7, forrásból fordítva (`run/build_audiocpp.sh`); az újabb verziót szándékosan nem használjuk, mert megváltoztathatja a Drama 3 kimenetét |

| Python-környezet (`$DATA/thirdparty/`) | Python / torch | Mire |
|---|---|---|
| `venv` | 3.13 | projekt-eszközök, tesztek |
| `rvc_env` | 3.12, torch 2.7.1+cu118 | RVC tanítás és konverzió, Whisper |
| `gate_env` | 3.12, torch 2.9.1+cu128 | ECAPA-TDNN beszélő-hasonlóság |
| `isolator_env` | 3.12, torch cu128 | hangleválasztás (`inworld-voice-isolation`) |
| `canary_env` | 3.12, torch 2.9.1+cu128, NeMo 3.0 | Canary-1b-v2 (harmadik magyar ASR) |
| `pw_env` + `pw_browsers` | Playwright + Chromium | a dashboard böngészős tesztje és a folyamatábra PNG-je |

**Mért erőforrás-igények:**

| Lépés | VRAM |
|---|---|
| Drama 3 szintézis | ~19–21 GB (egyedül fut) |
| Whisper large-v3 | ~5,6 GB (batch 8) |
| RVC-tanítás | ~10–11 GB |
| RVC-konverzió | legfeljebb ~11 GB (a paraméter-sweep csúcsa ~13 GB) |

Két RVC-sáv nem fér el egyszerre (CUDA OOM), ezért `RVC_LANES=1`.

**Fontosabb parancsok:**

| Mire | Parancs |
|---|---|
| a generálás állapota | `./v3.sh status` |
| generálás indítása / szüneteltetése | `./v3.sh start` · `./v3.sh pause` · `./v3.sh resume` |
| származtatott MvM-sorok | `./v3.sh derive` |
| javító körök | `./repair.sh status --round r1\|r2\|u1` |
| a review dashboard | `./review.sh start` → <http://127.0.0.1:8765/> |
| véglegesítés | `python -m run.finalize_v3 --all` |
| csomag építése / telepítése a játékba | `python -m run.preview_finals --build --boost --echo` majd `--install` |
| tesztek | `python -m pytest -q tests` (872 teszt) |

A Python-parancsokat a repó gyökeréből, modulként futtasd (`python -m run.x`), a projekt-venv Pythonjával (`$TF2HU_DATA/thirdparty/venv/bin/python`). Több környezet van (RVC, hasonlóság-mérés, hangleválasztás), mert eltérő torch-verziót igényelnek: **ne keverd őket**.

**Futtatási szabályok:** egyszerre egy GPU-s lépés fut. A háttérfeladatok `nice`-szal indulnak. A generálás nem indul magától: `./v3.sh start`-tal kell elindítani, a `./v3.sh pause` pedig bármikor biztonságosan leállít.

A kódtérkép és az adatok helye: [docs/CODE-MAP.md](docs/CODE-MAP.md). A fejlesztés nagy részét AI-ügynökök végzik, az ő szabályaik az [AGENTS.md](AGENTS.md)-ben vannak.

---

## A pipeline részletei

### Soronként 15 változat

| Csoport | Mi |
|---|---|
| **A–J** (10 take) | a szöveg változatai: az eredeti, illetve a kiejtési szótár szerint kicserélt szavakkal; ahol nincs mit cserélni, ott csak a véletlen mag más |
| **K–O** (5 take) | az eredeti szöveg újabb öt felvétele |

A review-n az A–J változatokat hallgatja meg az ember. A javító körökben (R1) 22 változat készül klipenként.

### A kapu és a kiejtés

- Két független hallgató: **Whisper large-v3** és egy szó szerinti **CTC-modell**. A BuzzASR és a Canary véleményként használható.
- **Kiejtési szótár:** mind a 8 375 szóra van verdikt, hogy a Drama 3 jól ejti-e (`mapping/pron_dictionary.tsv`), 72 kézzel ellenőrzött szócsere (`mapping/pron_swaps.tsv`). Ha egy szó rendre rosszul szól, a rendszer megtanulja a cserét.
- **Érzelem-címkék** a mondat elején és ott is állnak, ahol az érzelem változik.
- Az érzelemmérő csak **különbségként** (magyar és angol között) használható, nem abszolút pontszámként.

### MvM (Mann vs. Machine) sorok

Az MvM robot-sorok három csoportba esnek:

- **normál sorral egyező szöveg:** nincs új szintézis, az elfogadott normál take megy robot-hangmodellen át (`./v3.sh derive`);
- **saját szövegű** sorok: ugyanaz a lánc, mint a normál beszédnél (2. fázis, kész);
- a derive csak akkor indulhat, ha **nincs nyitott elutasítás** (a kód ezt ki is kényszeríti).

### Review és javító körök

Ember hallgat meg minden klipet, mert a gépi kapu a rejtett torzulásokat nem fogja meg. Az elfogadott klip zárolódik, az elutasított új változatokat kap egy javító körben:

| Kör | Mire való | Take / klip | Állapot |
|---|---|---|---|
| **R1** | az elutasított klipek újragyártása | 22 take/klip | kész (61 köteg, 1 194 klip) |
| **R2** | a gazda konkrét kérései a javított klipeken | 22 take/klip | kész (24 köteg, 118 klip) |
| **U1** | egyediség: új szöveg az ismétlődő mondatokra | 20 take/klip | jövőbeli frissítés jelölt (36/43 köteg) |

 A dashboard használata, a véglegesítés és a javító körök (R1, R2, U1): [docs/REVIEW.md](docs/REVIEW.md).

### Utófeldolgozás

A zárolt (1. generációs) hangokból egyetlen, legfrissebb **2. generációs** készlet készül; az eredeti masterekhez nem nyúl, mindig azokból indul. A jelenlegi, végleges alapérték (a projekt gazdájának döntése; a származtatott MvM-sorokra is vonatkozik):

| Elem | Érték | Hatás |
|---|---|---|
| Hangerő | `volume=1.80` | ×1,80 lineáris erősítés |
| Basszus | `bass=g=9.4:f=110:w=0.7` | +9,4 dB low-shelf 110 Hz-nél |
| Visszhang | `aecho=0.85:0.9:75\|150:0.28\|0.14` | enyhe, csak az administrator, blutarch, bombinomicon, mann_brothers és redmond hangján |
| Limiter | `alimiter=limit=0.97` | a lánc végén, nem klippelhet |

Az értékek a `mapping/gen2_baseline.json` és a `mapping/gen2_effects.json` fájlokban vannak. A játékban lévő csomag (v0.95) már ezzel a beállítással készült. Építés: `python -m run.preview_finals --build --boost --echo`, telepítés: `--install` (a játék ne fusson).

---

## A repó felépítése

| Hely | Tartalom |
|---|---|
| `rebuild.sh`, `v3.sh`, `repair.sh`, `review.sh`, `gpu.sh` | belépési pontok: újraépítés, generálás, javító körök, dashboard, a GPU-sor vezérlése (`./gpu.sh status\|pause\|resume`) |
| `common/`, `mapping/` | közös útvonalak és kiejtés; az adatok és szabályok (per-sor tábla, kiejtési szótár, szócserék, a 2. generáció paraméterei) |
| `translation/` | a magyar fordítás beszélőnként, és a javító körök szövegei |
| `pipeline/`, `run/` | a hangfeldolgozó lépések és a futtatók (generálás, javító körök, véglegesítés, csomagolás) |
| `dashboard/`, `review.html` | a review dashboard (ASP.NET Core MVC + SQLite) |
| `tests/` | egységtesztek (hermetikusak) |
| `docs/` | dokumentáció |
| `$TF2HU_DATA` (a repón kívül) | `input/` (angol hangok), `rvc/` (modellek), `v3/`, `v3r1/`, `v3r2/`, `v3u1/` (generált hang), `preview/`, `pack/`, `release/`, `state/` (gépi állapot) |

A modulok szerepek szerint és az adatok pontos helye: [docs/CODE-MAP.md](docs/CODE-MAP.md).

---

## Modellek és licenc

| Modell | Verzió / pin | Szerep |
|---|---|---|
| [**Drama 3 GGUF V2**](https://huggingface.co/Jmica/Drama-3-GGUF) (Q4_K_S, 25,6 GB) | `Jmica/Drama-3-GGUF` @`060acc8`, az `audio.cpp` motorral | magyar beszédszintézis |
| [**RVC**](https://github.com/RVC-Project/Retrieval-based-Voice-Conversion-WebUI) | `Retrieval-based-Voice-Conversion-WebUI` @`81eed5e` (v2 48k, rmvpe, hubert) | karakterenkénti hangszín-konverzió, 26 modell |
| [**Whisper large-v3**](https://huggingface.co/openai/whisper-large-v3) és [magyar változata](https://huggingface.co/Trendency/whisper-large-v3-hu) | `openai/whisper-large-v3`, `Trendency/whisper-large-v3-hu` | a gépi kapu hallgatója; angol átirat; kiejtés-besorolás |
| [**wav2vec2 XLSR-53 magyar**](https://huggingface.co/jonatasgrosman/wav2vec2-large-xlsr-53-hungarian) | `jonatasgrosman/wav2vec2-large-xlsr-53-hungarian` | szó szerinti (nyelvi modell nélküli) CTC-hallgató |
| [**BuzzASR/hungarian**](https://huggingface.co/BuzzASR/hungarian), [**Canary-1b-v2**](https://huggingface.co/nvidia/canary-1b-v2) | @`4c7e9c3`, `nvidia/canary-1b-v2` @`d455706` | további magyar ASR-vélemények |
| [**ECAPA-TDNN**](https://huggingface.co/speechbrain/spkrec-ecapa-voxceleb) | `speechbrain/spkrec-ecapa-voxceleb` @`0f99f2d` | beszélő-hasonlóság mérése |
| [**voice-isolator**](https://huggingface.co/inworld/voice-isolator) | `inworld/voice-isolator` @`9b0285b` (Apache-2.0) | hangleválasztás |
| [**audeering emotion**](https://huggingface.co/audeering/wav2vec2-large-robust-12-ft-emotion-msp-dim) | `audeering-emotion/` | érzelemmérő (csak különbségként) |

Minden letöltés hash-pinelt (`python -m run.bootstrap --check`). A pontos verziók: [docs/ENVIRONMENT.md](docs/ENVIRONMENT.md).

### Licenc és jogi megjegyzések

- A git-fa **nem tartalmaz** a játékból kinyert hangot, modellt vagy legyártott felvételt: ezek a kiadásokban ([GitHub Releases](https://github.com/oamost/tf2hu/releases), [NexusMods](https://www.nexusmods.com/teamfortress2)) érhetők el. A játék hanganyaga a Valve tulajdona; a magyar hangok a játék saját hangjaiból tanult modellekkel készülnek, ezért a csomag **nem kereskedelmi, személyes célra** használható, és terjesztésekor ezt a megjegyzést mellékelni kell.
- A **Drama 3** (Fish Audio kutatási / community licenc) és az **audeering** érzelemmodell (CC-BY-NC-SA) nem kereskedelmi licencű: a pipeline **személyes használatra** készült.
- A **kód és a magyar fordítás licence: CC BY-NC-SA 4.0** ([LICENSE](LICENSE)). Ez illeszkedik a Drama 3 és az audeering modell nem kereskedelmi licencéhez. A kiadásokban szereplő modellekre és hangokra a fentiek (Valve, Drama 3, audeering) is érvényesek.

---

## Ismert korlátok

- **Hossz:** a magyar mondatok gyakran hosszabbak az angolnál; a mastering legfeljebb +20 %-kal gyorsít, ami hallhatóan sietősebb hangot ad.
- **RVC-minőség:** a Pyro, a Mann Brothers és a Bombinomicon kevés tanítóadatból készült, ezért gyengébbek.
- **A gépi kapu gyenge:** a rejtett torzulásokat nem fogja meg, a végső ítélet emberi.
- **Prozódia:** az eredeti előadás dallamának és ritmusának átvitele a magyarra még nincs megoldva. Lehetséges irányok: időtérképes tempóillesztés az egyenletes gyorsítás helyett, hangerő-burkoló átvitele, szó szintű javítás egy egész klip eldobása helyett.

---

## Dokumentáció

| Dokumentum | Tartalom |
|---|---|
| [LICENSE](LICENSE) | a licenc szövege (CC BY-NC-SA 4.0) |
| [docs/STATUS.md](docs/STATUS.md) | az állapot beszélőnként, a feladatlista |
| [docs/PIPELINE-V3.md](docs/PIPELINE-V3.md) | a pipeline lépésről lépésre, közérthetően |
| [docs/REVIEW.md](docs/REVIEW.md) | review dashboard, véglegesítés, javító körök |
| [docs/CODE-MAP.md](docs/CODE-MAP.md) | könyvtárak, modulok, az adatok helye |
| [docs/REBUILD.md](docs/REBUILD.md) | újraépítés a nulláról |
| [docs/ENVIRONMENT.md](docs/ENVIRONMENT.md) | verziók, modellek, fájlhelyek |
| [docs/DECISIONS.md](docs/DECISIONS.md) | a projekt gazdájának döntései és mérési tanulságok |
| [docs/REPAIR-R1.md](docs/REPAIR-R1.md), [docs/REPAIR-R1-AUTHORING.md](docs/REPAIR-R1-AUTHORING.md) | az R1 javító kör és a szerzői szabályok |
| [docs/UNIQUENESS-PLAN.md](docs/UNIQUENESS-PLAN.md) | az ismétlődő mondatok és szó-tikek cseréjének terve |
| [docs/RESEARCH-2026-12.md](docs/RESEARCH-2026-12.md), [docs/AUDIT-2026-12-08.md](docs/AUDIT-2026-12-08.md) | mérések (modellek, mérők) és audit |
| [docs/DONE.md](docs/DONE.md) | az elkészült munka (történeti lista) |
| `agent/STATE.md` | az ügynökök pillanatnyi munkaállapota |

---

## A release készítése és paraméterei

A release nem újragenerálás: a **zárolt, 1. generációs masterekből** készül, determinisztikusan, négy lépésben:

1. **Véglegesítés** (`python -m run.finalize_v3 --all`): a review-ban elfogadott klipek és a gazda „angol maradjon” döntései bekerülnek a `finals` táblába, SHA-256 lenyomattal zárolva (a származtatott MvM-sorok automatikus jóváhagyással, `automatikus` címkével). A zárolt fájlokhoz a későbbi lépések nem nyúlnak.
2. **Utófeldolgozás** (`python -m run.preview_finals --build --boost --echo --jobs 3 --out $DATA/pack`): minden zárolt magyar klip újrarenderelődik a legfrissebb 2. generációs paraméterekkel, az eredeti formátumában (mp3 / wav). A forrás mindig az 1. generációs master, az újabb beállítás felülírja az előzőt.
3. **Csomagolás** (`7z`, jelszó nélkül): `tf2hu-magyar-szinkron-v0.95.7z` = `tf2hu_hungarian_vo/sound/...` + `TELEPITES.txt` + `VERZIO.txt`; mellé SHA-256 ellenőrző összeg.
4. **Teljes csomag** (`7z` kötetek, 1,9 GB-onként): a fenti szinkron + a 26 betanított RVC-modell `rvc_models/` alatt + `MODELLEK.txt` + `.sha256`.

A verziószám és a készítő neve a `mapping/release.json`-ból jön (0.95, Teket Dávid), ez kerül a 7z nevébe és a `TELEPITES.txt`-be is.

**A 2. generációs utófeldolgozás paraméterei és miértjük** (`mapping/gen2_baseline.json`, `mapping/gen2_effects.json`; a gazda füles döntése, minden véglegesített magyar klipre, a származtatott MvM-sorokra is):

| Paraméter | Érték (FFmpeg) | Miért ez |
|---|---|---|
| Hangerő | `volume=1.80` | a TTS hang halkabb és laposabb az eredeti játék-hangnál; ×1,80 lineáris erősítéssel kerül a játék hangkörnyezetébe (1,40 → 1,75 → 1,80, hallgatásra hangolva) |
| Basszus | `bass=g=9.4:f=110:w=0.7` | +9,4 dB mélypolc 110 Hz-nél: pótolja a szintetikus hangból hiányzó testet/mélységet, hogy a karakterek úgy szóljanak, mint az eredetiben |
| Visszhang | `aecho=0.85:0.9:75\|150:0.28\|0.14` | csak az administrator, blutarch, bombinomicon, mann_brothers és redmond hangján: az ő eredeti angol klipjeik is visszhangosak; a többi beszélő szárazon marad |
| Limiter | `alimiter=limit=0.97:level=disabled` | a lánc végén megakadályozza a vágást/klippelést az erősítés és a basszus után, anélkül hogy visszavenné a hangerőt |

A paraméterek csak a **kiszállított** klipekre kerülnek rá, a zárolt masterek változatlanok maradnak; minden további kísérlet innen indul és a masterekből renderelődik. A részletes döntéstörténet: [docs/DECISIONS.md](docs/DECISIONS.md).

---

## Készítők és licenc

<sub><span style="color: gray">**Készítette: Teket Dávid** (2026). A projekt kódja és magyar fordítása a **CC BY-NC-SA 4.0** licenc alatt áll ([LICENSE](LICENSE)): szabadon forkolhatod, felhasználhatod, módosíthatod és megoszthatod nem kereskedelmi célra, a készítő megnevezésével, azonos feltételekkel továbbadva. Forkot, hibajelentést és közreműködést szívesen fogadunk. A hangokra és a modellekre külön jogi megjegyzések vonatkoznak: [Licenc és jogi megjegyzések](#licenc-és-jogi-megjegyzések).</span></sub>

<sub><span style="color: gray">**Köszönet:** a nyílt modellekért a Fish Audio (Drama 3), a Retrieval-based Voice Conversion WebUI, az OpenAI Whisper, a SpeechBrain, az Inworld (voice-isolator) és az audeering csapatának, valamint a nyílt forrású eszközök közösségének.</span></sub>

<sub><span style="color: gray">A Team Fortress 2 és az eredeti hanganyag a Valve Corporation tulajdona. Ez egy nem hivatalos, rajongói projekt; a Valve nem támogatja és nem hagyta jóvá.</span></sub>
