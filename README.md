# tf2hu – Team Fortress 2 magyar szinkron

A Team Fortress 2 teljes angol hanganyagának **magyar szinkronja**: a karakterek hangja, hangulata és tempója megmarad, csak magyarul szólalnak meg.
**Verzió: 0.95 · Készítette: Teket Dávid.** A projekt egy teljes, újraépíthető pipeline: fordítás és érzelem-címkék → mesterséges beszédszintézis → karakterenkénti hangszín-konverzió → emberi review → telepíthető csomag.

> **Szabadon elforkolható és felhasználható.** A projekt kódja és magyar fordítása a **CC BY-NC-SA 4.0** licenc alatt áll ([LICENSE](LICENSE)): szabadon forkolhatod, felhasználhatod, módosíthatod és megoszthatod nem kereskedelmi célra, a készítő (Teket Dávid) megnevezésével, azonos feltételekkel továbbadva. A modellekre és a hangokra külön megjegyzések vonatkoznak ([Licenc és jogi megjegyzések](#licenc-és-jogi-megjegyzések)). Forkot, hibajelentést és közreműködést szívesen fogadunk.

> **Mit találsz itt?** A pipeline kódját, a magyar fordítást és a szabályokat. A játék hangjait, a modelleket és a legyártott hangokat **nem** (ezek a repón kívül, a `TF2HU_DATA` könyvtárban vannak, lásd [Licenc](#licenc-és-jogi-megjegyzések)).

**Tartalom:**
[Állapot](#állapot) ·
[Hogyan működik](#hogyan-működik) ·
[A szinkron telepítése](#a-szinkron-telepítése-játékosoknak) ·
[Saját build](#saját-build-fejlesztőknek) ·
[A pipeline részletei](#a-pipeline-részletei) ·
[Modellek és licenc](#modellek-és-licenc) ·
[Ismert korlátok](#ismert-korlátok) ·
[Dokumentáció](#dokumentáció)

---

## Állapot

![A végleges anyag összetétele és beszélőnkénti bontása](docs/img/status.svg)

*Zöld: magyar hang, kék: MvM (robot-sorok), sárga: angolul marad. A kép egy generált pillanatkép, frissítése: `python docs/render_status.py`.*

- A **normál beszéd** teljes egészében elkészült, minden klipet ember hallgatott meg és fogadott el vagy javíttatott. Nyitott elutasítás nincs.
- A **végleges** klipek le vannak zárolva (SHA-256 lenyomattal), ezekhez a rendszer többé nem nyúl.
- A játékban **próba-csomagként** már kipróbálható az elfogadott anyag; a teljes, telepíthető csomag (release) összeállítása folyamatban van.
- Ami még hátra van (szünetel): a saját szövegű MvM-sorok egy része és az ismétlődő mondatok cseréje.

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

A játék **eredeti fájljait a projekt soha nem módosítja**: a magyar hangok egy külön `tf/custom` overlay-ben vannak, amelyet bármikor törölhetsz.

---

## A szinkron telepítése (játékosoknak)

A kész csomag (**v0.95**) egy `tf2hu-magyar-szinkron-v0.95.7z` fájl, benne a `tf2hu_hungarian_vo` mappa és egy `TELEPITES.txt`. A repó GitHub *Releases* oldaláról lesz letölthető.
Röviden:

1. Lépj ki a Team Fortress 2-ből.
2. Csomagold ki a 7z fájlt (jelszó nincs; Windows: [7-Zip](https://www.7-zip.org), Linux: `7z`).
3. Másold a `tf2hu_hungarian_vo` mappát a játék `tf/custom/` mappájába (Steam → Team Fortress 2 → Tulajdonságok → Telepített fájlok → Tallózás).
4. Indítsd el a játékot. Ahol nincs magyar felvétel, az eredeti angol hang szól.
5. Eltávolítás: töröld a `tf/custom/tf2hu_hungarian_vo` mappát.

A teljes, lépésenkénti útmutató a csomagban lévő `TELEPITES.txt`.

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

**Futtatási szabályok:** egyszerre egy GPU-s lépés fut (24 GB-os kártya); a Drama 3 ~21 GB-ot használ, egyedül kell futnia. A háttérfeladatok `nice`-szal indulnak. A generálás nem indul magától: `./v3.sh start`-tal kell elindítani, a `./v3.sh pause` pedig bármikor biztonságosan leállít.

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

Ember hallgat meg minden klipet, mert a gépi kapu a rejtett torzulásokat nem fogja meg. Az elfogadott klip zárolódik, az elutasított új változatokat kap egy javító körben. A dashboard használata, a véglegesítés és a javító körök (R1, R2, U1): [docs/REVIEW.md](docs/REVIEW.md).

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

## Modellek és licenc

| Modell | Szerep |
|---|---|
| **Drama 3** (GGUF, a `audio.cpp` motorral) | magyar beszédszintézis |
| **RVC** | karakterenkénti hangszín-konverzió (26 modell) |
| **Whisper large-v3** (és magyar változata), **wav2vec2 XLSR-53 magyar** | a gépi kapu hallgatói |
| **BuzzASR**, **Canary-1b-v2** | további magyar ASR-vélemények |
| **ECAPA-TDNN** | beszélő-hasonlóság mérése |
| **voice-isolator** (Inworld, Apache-2.0) | hangleválasztás |
| **audeering emotion** | érzelemmérő (csak különbségként) |

Minden letöltés hash-pinelt (`python -m run.bootstrap --check`). A pontos verziók: [docs/ENVIRONMENT.md](docs/ENVIRONMENT.md).

### Licenc és jogi megjegyzések

- A repó **nem tartalmaz** játékból kinyert hangot, modellt vagy legyártott felvételt. A játék hanganyaga a Valve tulajdona; a magyar hangok a játék saját hangjaiból tanult modellekkel készülnek, ezért a kész csomag terjesztése külön mérlegelést igényel.
- A **Drama 3** (Fish Audio kutatási / community licenc) és az **audeering** érzelemmodell (CC-BY-NC-SA) nem kereskedelmi licencű: a pipeline **személyes használatra** készült.
- A **kód és a magyar fordítás licence: CC BY-NC-SA 4.0** ([LICENSE](LICENSE)). Ez illeszkedik a Drama 3 és az audeering modell nem kereskedelmi licencéhez. A modellekre és a legyártott hangokra a fentiek (Valve, Drama 3, audeering) érvényesek, azok nem a repó részei.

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
