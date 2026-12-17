# tf2hu – Team Fortress 2 magyar szinkron

A Team Fortress 2 teljes angol hanganyagának **magyar szinkronja**: a karakterek hangja, hangulata és tempója megmarad, csak magyarul szólalnak meg.
**Verzió: 0.95.** A projekt egy teljes, újraépíthető pipeline: fordítás és érzelem-címkék → mesterséges beszédszintézis → karakterenkénti hangszín-konverzió → emberi review → telepíthető csomag.

A kész csomag a **GitHub Releases** oldalon és a **NexusMods**-on tölthető le ([Letöltések](#letöltések)); ez a repó a pipeline kódját, a magyar fordítást és a szabályokat tartalmazza. A kód és a fordítás **CC BY-NC-SA 4.0** licencű, szabadon forkolható és felhasználható ([Készítők és licenc](#készítők-és-licenc)).

## Tartalomjegyzék

1. **[Állapot](#állapot)** – hol tart a projekt; beszélőnkénti számok, feladatok
2. **[Hogyan működik](#hogyan-működik)** – a folyamatábra és a lépések
3. **[A szinkron telepítése (játékosoknak)](#a-szinkron-telepítése-játékosoknak)** – pár lépés, semmi veszélyes
4. **[Letöltések](#letöltések)** – a kész csomagok (GitHub Releases, NexusMods)
5. **[Saját build (fejlesztőknek)](#saját-build-fejlesztőknek)** – környezet, parancsok, verziók
6. **[A pipeline részletei](#a-pipeline-részletei)**
   - [Soronként 15 változat](#soronként-15-változat)
   - [A kapu és a kiejtés](#a-kapu-és-a-kiejtés)
   - [MvM (Mann vs. Machine) sorok](#mvm-mann-vs-machine-sorok)
   - [Review és javító körök](#review-és-javító-körök)
   - [Utófeldolgozás](#utófeldolgozás)
7. **[A repó felépítése](#a-repó-felépítése)** – melyik mappa mit tartalmaz
8. **[Modellek és licenc](#modellek-és-licenc)**
   - [Licenc és jogi megjegyzések](#licenc-és-jogi-megjegyzések)
9. **[Ismert korlátok](#ismert-korlátok)** – mit nem tud (még) a szinkron
10. **[Dokumentáció](#dokumentáció)** – a többi dokumentum
11. **[Készítők és licenc](#készítők-és-licenc)** – ki készítette, milyen feltételekkel

---

## Állapot

![A végleges anyag összetétele és beszélőnkénti bontása](docs/img/status.svg)

*Zöld: magyar hang, kék: MvM (robot-sorok), sárga: angolul marad. A kép egy generált pillanatkép, frissítése: `python docs/render_status.py`.*

| Terület | Állapot |
|---|---|
| **Normál beszéd** | kész: minden klipet ember hallgatott meg, **nyitott elutasítás nincs** |
| **Végleges klipek** | zárolva (SHA-256 lenyomattal), a rendszer többé nem nyúl hozzájuk |
| **Származtatott MvM** (a normál sorral egyező robot-sorok) | a release build előtt készül el és hagyódik jóvá automatikusan |
| **Próba-csomag a játékban** | kész, a játékban kipróbálható (`tf2hu_preview_vo`) |
| **Release v0.95** | összeállítása folyamatban: telepíthető 7z + a betanított modelleket is tartalmazó teljes csomag |
| **Szünetel** | a saját szövegű MvM-sorok egy része (2. fázis) és az ismétlődő mondatok cseréje (U1) |

**A végleges anyag beszélőnként** (generált, a `docs/render_status.py` frissíti):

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

**Feladatok:**

| # | Feladat | Állapot |
|---|---|---|
| 1 | 1. fázis: normál beszéd (251 köteg, 7 636 klip) | kész |
| 2 | Review a dashboardon | kész a jelenlegi anyagra |
| 3 | R1 és R2 javító kör (1 194 + 118 klip) | kész |
| 4 | Próba-csomag a játékban | kész |
| 5 | 3. fázis: származtatott MvM, majd release csomag (v0.95) | folyamatban |
| 6 | 2. fázis: saját szövegű MvM (a hátralévő klipek) | szünetel, a gazda szavára folytatódik |
| 7 | U1: egyediség (ismétlődő mondatok cseréje) | szünetel, a gazda szavára folytatódik |
| 8 | Teljes újraépítés nulláról (`rebuild.sh` frissítése) | todo |
| 9 | A `line_audit.tsv` jelöltjeinek átnézése | todo |

A részletes számokat beszélőnként és a feladatlistát a [docs/STATUS.md](docs/STATUS.md) tartalmazza.

---

## Hogyan működik

![A teljes pipeline az extrakciótól a telepítésig](docs/img/pipeline.png)

*Zöld: kész, sárga: szünetel vagy folyamatban, szürke: hátra. A forrás: [`docs/pipeline.mmd`](docs/pipeline.mmd) (Mermaid), a renderelő: `docs/render_pipeline.py`.*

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

A kész csomag (**v0.95**) egy `tf2hu-magyar-szinkron-v0.95.7z` fájl, benne a `tf2hu_hungarian_vo` mappa és egy `TELEPITES.txt`. Letölthető a repó GitHub *Releases* oldaláról és a NexusMods-ról ([Letöltések](#letöltések)).
Röviden:

1. Lépj ki a Team Fortress 2-ből.
2. Csomagold ki a 7z fájlt (jelszó nincs; Windows: [7-Zip](https://www.7-zip.org), Linux: `7z`).
3. Másold a `tf2hu_hungarian_vo` mappát a játék `tf/custom/` mappájába (Steam → Team Fortress 2 → Tulajdonságok → Telepített fájlok → Tallózás).
4. Indítsd el a játékot. Ahol nincs magyar felvétel, az eredeti angol hang szól.
5. Eltávolítás: töröld a `tf/custom/tf2hu_hungarian_vo` mappát.

A teljes, lépésenkénti útmutató a csomagban lévő `TELEPITES.txt`.

---

## Letöltések

A kiadások két helyen érhetők el: a repó **GitHub Releases** oldalán és a **NexusMods**-on.

| Fájl | Mit tartalmaz | Kinek |
|---|---|---|
| `tf2hu-magyar-szinkron-v0.95.7z` (~500 MB) | a telepíthető magyar szinkron (`tf2hu_hungarian_vo`) és a `TELEPITES.txt` | játékosoknak |
| `tf2hu-teljes-v0.95.7z.001, .002, …` (~6 GB, 1,9 GB-os kötetek) | a fenti csomag + a 26 betanított RVC-modell + `MODELLEK.txt` | fejlesztőknek, a saját build kihagyja az RVC-tanítást (25–30 óra GPU) |

Mindkét archívum jelszó nélküli 7z, mellettük SHA-256 ellenőrző összeg van. A fájlméret miatt a teljes csomag több kötetben van: minden `.7z.00x` fájlt ugyanabba a mappába kell letölteni, és elég az `.001`-et kicsomagolni.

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
| próba-csomag a játékba | `python -m run.preview_finals --build --boost --echo` majd `--install` |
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
- **saját szövegű** sorok: ugyanaz a lánc, mint a normál beszédnél (2. fázis);
- a derive csak akkor indulhat, ha **nincs nyitott elutasítás** (a kód ezt ki is kényszeríti).

### Review és javító körök

Ember hallgat meg minden klipet, mert a gépi kapu a rejtett torzulásokat nem fogja meg. Az elfogadott klip zárolódik, az elutasított új változatokat kap egy javító körben:

| Kör | Mire való | Take / klip | Állapot |
|---|---|---|---|
| **R1** | az elutasított klipek újragyártása | 22 take/klip | kész (61 köteg, 1 194 klip) |
| **R2** | a gazda konkrét kérései a javított klipeken | 22 take/klip | kész (24 köteg, 118 klip) |
| **U1** | egyediség: új szöveg az ismétlődő mondatokra | 20 take/klip | szünetel (36/43 köteg) |

 A dashboard használata, a véglegesítés és a javító körök (R1, R2, U1): [docs/REVIEW.md](docs/REVIEW.md).

### Utófeldolgozás

A zárolt (1. generációs) hangokból egyetlen, legfrissebb **2. generációs** készlet készül; az eredeti masterekhez nem nyúl, mindig azokból indul. A jelenlegi, végleges alapérték (a projekt gazdájának döntése; a származtatott MvM-sorokra is vonatkozik):

| Elem | Érték | Hatás |
|---|---|---|
| Hangerő | `volume=1.80` | ×1,80 lineáris erősítés |
| Basszus | `bass=g=9.4:f=110:w=0.7` | +9,4 dB low-shelf 110 Hz-nél |
| Visszhang | `aecho=0.85:0.9:75\|150:0.28\|0.14` | enyhe, csak az administrator, blutarch, bombinomicon, mann_brothers és redmond hangján |
| Limiter | `alimiter=limit=0.97` | a lánc végén, nem klippelhet |

Az értékek a `mapping/gen2_baseline.json` és a `mapping/gen2_effects.json` fájlokban vannak. (A játékban most lévő próba-csomag még az előző, 1,75 / +9,2 dB beállítással készült; a release már az újjal.) Építés: `python -m run.preview_finals --build --boost --echo`, telepítés: `--install` (a játék ne fusson).

---

## A repó felépítése

| Hely | Tartalom |
|---|---|
| `rebuild.sh`, `v3.sh`, `repair.sh`, `review.sh` | belépési pontok: újraépítés, generálás, javító körök, dashboard |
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
| **Drama 3 GGUF V2** (Q4_K_S, 25,6 GB) | `Jmica/Drama-3-GGUF` @`060acc8`, az `audio.cpp` motorral | magyar beszédszintézis |
| **RVC** | `Retrieval-based-Voice-Conversion-WebUI` @`81eed5e` (v2 48k, rmvpe, hubert) | karakterenkénti hangszín-konverzió, 26 modell |
| **Whisper large-v3** és magyar változata | `openai/whisper-large-v3`, `Trendency/whisper-large-v3-hu` | a gépi kapu hallgatója; angol átirat; kiejtés-besorolás |
| **wav2vec2 XLSR-53 magyar** | `jonatasgrosman/wav2vec2-large-xlsr-53-hungarian` | szó szerinti (nyelvi modell nélküli) CTC-hallgató |
| **BuzzASR/hungarian**, **Canary-1b-v2** | @`4c7e9c3`, `nvidia/canary-1b-v2` @`d455706` | további magyar ASR-vélemények |
| **ECAPA-TDNN** | `speechbrain/spkrec-ecapa-voxceleb` @`0f99f2d` | beszélő-hasonlóság mérése |
| **voice-isolator** | `inworld/voice-isolator` @`9b0285b` (Apache-2.0) | hangleválasztás |
| **audeering emotion** | `audeering-emotion/` | érzelemmérő (csak különbségként) |

Minden letöltés hash-pinelt (`python -m run.bootstrap --check`). A pontos verziók: [docs/ENVIRONMENT.md](docs/ENVIRONMENT.md).

### Licenc és jogi megjegyzések

- A git-fa **nem tartalmaz** a játékból kinyert hangot, modellt vagy legyártott felvételt: ezek a kiadásokban (GitHub Releases, NexusMods) érhetők el. A játék hanganyaga a Valve tulajdona; a magyar hangok a játék saját hangjaiból tanult modellekkel készülnek, ezért a csomag **nem kereskedelmi, személyes célra** használható, és terjesztésekor ezt a megjegyzést mellékelni kell.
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

## Készítők és licenc

**Készítette: Teket Dávid** (2026). A projekt kódja és magyar fordítása a **CC BY-NC-SA 4.0** licenc alatt áll ([LICENSE](LICENSE)): szabadon forkolhatod, felhasználhatod, módosíthatod és megoszthatod nem kereskedelmi célra, a készítő megnevezésével, azonos feltételekkel továbbadva. Forkot, hibajelentést és közreműködést szívesen fogadunk. A hangokra és a modellekre külön jogi megjegyzések vonatkoznak: [Licenc és jogi megjegyzések](#licenc-és-jogi-megjegyzések).

**Köszönet:** a nyílt modellekért a Fish Audio (Drama 3), a Retrieval-based Voice Conversion WebUI, az OpenAI Whisper, a SpeechBrain, az Inworld (voice-isolator) és az audeering csapatának, valamint a nyílt forrású eszközök közösségének.

A Team Fortress 2 és az eredeti hanganyag a Valve Corporation tulajdona. Ez egy nem hivatalos, rajongói projekt; a Valve nem támogatja és nem hagyta jóvá.
