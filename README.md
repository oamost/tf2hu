# tf2hu – Team Fortress 2 magyar szinkron

**Cél:** a TF2 teljes angol hanganyagának jó minőségű, autentikus magyar szinkronja, amely megőrzi az eredeti karakterek lelkét, hangulatát és dinamikáját
(prozódia, időzítés, humor, hangszín).

**Hogyan készül?** Magyar fordítás + érzelem-címkék → **Drama 3** beszédszintézis (soronként több változat) → **RVC** hangszín-konverzió (karakterenként saját modell) →
hangleválasztás → mastering → az **owner a dashboardon meghallgatja és elfogadja / elutasítja** → az elfogadott klipek véglegesítve (zárolva) → utófeldolgozás (hangerő, basszus, visszhang) → telepítés a játékba.

---

## Hol tartunk? (2026-12-17)

| # | Állapot |
|---|---|
| 1 | **Nyitott elutasítás: 0.** Mind a 20 egykori nyitott elutasítás javítva (R1/R2 javító kör) és az owner által elfogadva. |
| 2 | **Végleges (zárolt) sorok: 9 358** = 7 598 elfogadott magyar klip + 1 760 „angolul marad” sor (SHA-256-tal zárolva, a rendszer nem módosítja őket). |
| 3 | **A játékban a 2. generációs preview szól:** 7 598 magyar klip a `tf/custom/tf2hu_preview_vo/` alatt (hash `ccb497eb8cb1ab16`, telepítve 2026-12-17 08:50); minden más sor angolul szól. |
| 4 | **Az új 2. generációs baseline (owner döntés, 2026-12-17):** a legutóbbi preview paraméterei jobbnak bizonyultak, ezért ezek az alapértékek: hangerő ×1,75, basszus +9,2 dB @ 110 Hz, limiter 0,97, enyhe visszhang az 5 beszélőn (részletek: [4. szakasz](#4-utófeldolgozás-és-preview-build)). |
| 5 | **Kész:** 1. fázis (251/251 köteg), R1 javító kör (61/61 köteg, 1 194 klip), R2 javító kör (24/24 köteg, 118 klip), az összes szöveg és kiejtési szótár, review dashboard, preview build + telepítés. |
| 6 | **Szünetel (az owner szavára indul újra):** U1 egyediség-render (36/43 köteg, 633/710 klip), a v3 2. fázis (saját szövegű MvM: 14/35 köteg, 602 klip hátra). |
| 7 | **Hátra, csak az owner explicit utasítására:** 3. fázis = származtatott MvM (`./v3.sh derive`, 2 592 sor, becsült futásidő ~2 óra; a feltétele, a 0 nyitott elutasítás, most teljesül), végleges kódolás + telepítés `tf/custom/tf2hu_hungarian_vo/` alá. |
| 8 | **Szabály:** a pipeline, a GPU-s munkák és a dashboard csak az owner utasítására indulnak; a zárolt klipekhez semmi nem nyúl. |

**Tartalom:**
[1. Folyamatábra](#1-folyamatábra) ·
[2. Státusz mátrix](#2-státusz-mátrix) ·
[3. A pipeline részletesen](#3-a-pipeline-részletesen) ·
[4. Utófeldolgozás és preview build](#4-utófeldolgozás-és-preview-build) ·
[5. Review és dashboard](#5-review-és-dashboard) ·
[6. Javító körök (R1 / R2 / U1)](#6-javító-körök-r1--r2--u1) ·
[7. Parancsok](#7-parancsok) ·
[8. Adatelrendezés és kód-térkép](#8-adatelrendezés-és-kód-térkép) ·
[9. Toolchain és modellek](#9-toolchain-és-modellek) ·
[10. Feladatok](#10-feladatok) ·
[11. Ismert gyenge pontok](#11-ismert-gyenge-pontok) ·
[12. Dokumentáció](#12-dokumentáció)

---

## 1. Folyamatábra

**Állapot (pillanatkép a review adatbázisból):** a végleges anyag összetétele és beszélőnkénti bontása. Zöld = magyar take, kék = MvM (robot-sorok), sárga = angolul marad.

![A végleges anyag összetétele és beszélőnkénti bontása](docs/img/status.svg)

*A GitHub a README-ben nem tud élő adatot mutatni, ezért ez egy generált pillanatkép (SVG). Frissítése: `python docs/render_status.py` (a projekt-venv Pythonjával; a `review.db` finals táblájából olvas, csak olvasva), majd commit. A véglegesítések és a release build után újrageneráljuk.*

**A teljes pipeline:**

![A teljes pipeline az extrakciótól a telepítésig](docs/img/pipeline.png)

*Jelmagyarázat: zöld = kész, sárga = szünetel / folyamatban, szürke = hátra (owner utasítására). A kép forrása: [`docs/pipeline.mmd`](docs/pipeline.mmd) (Mermaid); újrarenderelése: `PLAYWRIGHT_BROWSERS_PATH=$TF2HU_DATA/thirdparty/pw_browsers $TF2HU_DATA/thirdparty/pw_env/bin/python docs/render_pipeline.py` (a Mermaid szkriptet a CDN-ről tölti).*

**Mi történik hol, szakaszonként:**

| Szakasz | Mi történik | Hol él az eredmény | Állapot |
|---|---|---|---|
| **0 · Adat** | az eredeti angol VO kinyerése a játékból; per-sor tábla; 26 RVC-modell (karakterenként ember + robot) tanítása | `input/`, `state/lines.tsv`, `rvc/models/` | kész |
| **0 · Szöveg** | fordítás, érzelem-címkék, kiejtési szótár (8 375 szó), 72 kézi szócsere | `translation/*.tsv`, `mapping/` | kész |
| **1 · 1. fázis** | normál beszéd: Drama 3, soronként 15 take, Whisper + CTC kapu, RVC, izolátor, mastering | `$DATA/v3/` | kész (251/251 köteg) |
| **1 · 2. fázis** | a saját szövegű MvM robot-sorok (944 klip) ugyanazzal a lánccal | `$DATA/v3/` | **szünetel** (14/35) |
| **2 · Review** | az owner a dashboardon meghallgatja a take-eket, elfogad / elutasít; az LLM véglegesít | `state/review/review.db` | 0 nyitott elutasítás, 9 358 végleges |
| **3 · Javító körök** | R1 (az elutasítottak 22 új take-je), R2 (az owner konkrét kérései), U1 (egyediség: új szöveg az ismétlődő mondatokra) | `$DATA/v3r1`, `v3r2`, `v3u1` | R1, R2 kész; U1 szünetel (36/43) |
| **4 · Preview** | a zárolt masterekből utófeldolgozott (hangerő, basszus, echo) csomag a játékban | `$DATA/preview/`, `tf/custom/tf2hu_preview_vo/` | telepítve (7 598 klip) |
| **5 · 3. fázis** | származtatott MvM: az elfogadott normál take-ből robot-RVC → izolátor → mastering (2 592 sor, nincs új TTS) | `$DATA/v3/` | hátra (owner szavára) |
| **5 · Végleges telepítés** | minden klip az eredeti formátumban, overlay a `tf/custom/tf2hu_hungarian_vo/` alá | – | hátra (owner jóváhagyással) |

A repó csak a szerzői kódot, a fordítási korpuszt (`translation/*.tsv`) és a szabályokat tartalmazza. Minden letöltött, kinyert, tanított vagy generált adat a repón
kívül van (`common/paths.py`, `TF2HU_DATA`, alapértelmezés `/data/project/tf2hu`, a dokumentumban `$DATA`).

---

## 2. Státusz mátrix

*Újraszámolva: 2026-12-17, csak olvasó lekérdezéssel (`state/lines.tsv`, `state/v3/plan.json`, `state/review/candidates.json`, `state/review/review.db`); kézzel nem módosítva.*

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

**Oszlopok:**
**Angolul marad** = `rule=copy` sor (az eredeti angol szól) ·
**Gyártott klip** = masteringelt klip a `candidates.json`-ban (az R1/R2/U1 körök ugyanazt az azonosítót írják felül, nem adnak plusz klipet) ·
**Zárolt** = a gyártott klipből véglegesített (`finals`, SHA-256) ·
**Elutasítva** = nyitott owner-elutasítás (a 380 „angol maradjon” verdikt nem ide számít: az „angolul marad” véglegesek között van) ·
**Nem hallgatott** = kész, de még nincs verdikt ·
**Hátralévő TTS** = a tervben lévő, de még **soha nem legyártott** klip: a 2. fázis (saját szövegű MvM) 21 meg nem kezdett kötege a scout, sniper, soldier és spy soraiból (602 klip). Ez nem review-teendő, hanem generálás: amíg a fázis szünetel, ezek a sorok angolul szólnak ·
**Származtatott** = 3. fázisú MvM sor (nincs a tervben, nem kell hozzá TTS).
A klip-azonosító nélküli nem beszéd sorok (722 db, főleg `copy`) miatt a beszélőnkénti oszlopok néhány sorral eltérhetnek az összegtől.

**Lemez (2026-12-17):** a `/data` 142 GB szabad (75 % használt); a `/project` partíción ~336 GB szabad.

---

## 3. A pipeline részletesen

Lépésről lépésre, közérthetően: [docs/PIPELINE-V3.md](docs/PIPELINE-V3.md). Itt a lényeg.

### 3.1 Három fázis

1. **1. fázis: normál beszéd** (251 köteg, 7 636 klip, kész). Fix ábécé-sorrend (administrator … wheatley), köteg-alapú Drama 3, soronként 15 take.
2. **2. fázis: saját szövegű MvM robot-sorok** (35 köteg, 944 klip, `<beszélő>-mvm-NNN`, szünetel, 14/35 kész). Ugyanaz a lánc.
3. **3. fázis: származtatott MvM** (2 592 sor, `<beszélő>-mvmdup-NNN`, hátra). Az MvM sorok 73 %-a szó szerint megegyezik egy normál sorral: ezekhez nem kell új TTS, az owner által elfogadott normál take megy robot-RVC → izolátor → mastering láncon. Nincs Drama 3, nincs kapu.
   Indítás: `./v3.sh derive`, **csak az owner szavára, és csak 0 nyitott elutasításnál** (a kód ezt ki is kényszeríti: `REFUSED`, `run/v3_derive_db.py: open_rejects`). A feltétel most teljesül, a parancsot nem adtuk ki.
   Becsült futásidő: ~1,5–3 óra (az RVC + izolátor kb. 1 s/klip, plusz kötegenkénti modellbetöltés; a normál kötegek mért ideje alapján).

Nincs pilot és nincs külön tesztfutás: minden élesben megy. Terv: `docs/superpowers/specs/2026-12-08-pipeline-v3-clean-slate-design.md`.

### 3.2 Soronként 15 take

| Take-csoport | Mi |
|---|---|
| **A–J** (10 terv-take) | a sor szövegváltozatai: az eredeti szöveg és a szócsere-jelöltek kombinációi, legkevesebb cserével kezdve; ahol nincs cserélhető szó, ott mind a tíz szövege azonos, csak a seed más |
| **K–O** (5 take) | az eredeti szöveg öt take-je szócsere és alternatív címke nélkül, új seedekkel |
| **D, I / E, J** | az első / a második alternatív érzelem-címke készletet viszi (`mapping/emotion_alts.tsv`, ugyanazok a szavak) |

A dashboard az **A–J** take-eket játssza (owner kérés, 2026-12-12); a javított (R1) klipeknél mind a 22 take látszik.

### 3.3 Kapu és kiválasztás

- **Két hallgató:** Whisper large-v3 és egy szó szerinti CTC-modell (`run/v3_gate.py`, `run/ctc_literal.py`); a BuzzASR és a Canary véleményként használható.
- **Csere-tanulás** (`run/v3_swaps.py`, `mapping/pron_swaps.tsv`): ha egy szó rendre rosszul szól, a rendszer a cserét tanulja meg (csak az A–J take-eknél).
- **RVC-minőségkapu: KI** (owner döntés; `RVC_GATE=1` kapcsolja vissza). Az RVC-sweep marad; hibás rácspontból paraméter nem íródik.
- **Rangsor:** `run/v3_rank.py`; a végső ítélet az owneré (dashboard).
- **Új mérő** csak akkor kerül be, ha a saját klipjeinken mérve egyértelműen jobb ([docs/RESEARCH-2026-12.md](docs/RESEARCH-2026-12.md)).

### 3.4 Hangerő a mastering végén

Minden dubolt klip integrált hangerejének (ebur128 LUFS) az angol eredetivel kell egyeznie: tiszta gain, ±24 dB clamp, `alimiter`, −1 dBTP plafon; beszélőnként rögzített hangszín-EQ.
A keep-original (angol) klipek byte-azonosak. A Horseman, Monoculus, robot-sfx és az owner által angolnak hagyott klipek változatlanul települnek.

### 3.5 Szöveg és kiejtés

- **Fordítás + érzelem-címkék:** `translation/*.tsv`; a címke a mondat elején és ott is áll, ahol az érzelem változik (Drama 3, `tts_lexicon`, `tts_verify`, `run.emotion_tags` mind támogatja).
- **Kiejtési szótár:** mind a 8 375 szóra verdikt (`mapping/pron_dictionary.tsv`, 3 276 mért sor), 72 kézzel, mondatban ellenőrzött szócsere (`mapping/pron_swaps.tsv`), 9 486 hangulat-alternatíva. Új take-ek után: `python -m run.pron_refresh --apply`.
- **Javító szövegek:** `translation/repair_r1/` (1 194 klip), `repair_r2/` (100 klip), `repair_u1/` (710 klip); ellenőrzés: `python -m run.repair_check` (ld. 6. szakasz).
- **Ismétlődések (owner szabály, 2026-12-15):** egy beszélőn belül minden elfogadott mondat legyen egyedi, és a beszélők közti szó-tikek (tökfej, átkozott, haver…) ritkuljanak. Mérés: `python -m run.accepted_audit` (368 ismétlődő csoport, 466 többlet klip); kiválasztás: `python -m run.repair_u_select` (710 klip). Terv: [docs/UNIQUENESS-PLAN.md](docs/UNIQUENESS-PLAN.md).
- **A TF2 helye:** a kód a Steam `libraryfolders.vdf`-ből találja meg (`paths.game_root()`; `TF2HU_GAME`, `TF2HU_STEAM_VDF` felülírja). A játék fájljai csak olvashatók; kizárólag a `tf/custom` overlay-ek íródnak.

### 3.6 Hibavédelem és erőforrás-szabályok

- Minden lépés jelzőfájlokkal folytatható. Ha a motor nem ad hangot, vagy 3 köteg egymás után hibás, a futás megáll (`state/v3/ALERT`); kevés lemezhelynél is megáll; a kész hangot soha nem törli.
- **Nincs automatikus indulás.** `./v3.sh start` / `resume` csak az owner szavára; `./v3.sh pause` azonnal és biztonságosan leállít mindent (GPU-munkával együtt). Foglalt GPU-nál (fut a játék vagy a helyi Qwen) a `start` visszautasít.
- **A GPU-t az agent soha nem használja magától** (sem tesztre, sem A/B-re, sem buildre). Egyszerre egy GPU-s lépés fut (egy 24 GB-os kártya).
- Mért VRAM: Drama 3 ~19–21 GB (egyedül fut), Whisper ~5,6 GB, RVC-tanítás ~10–11 GB, RVC-konverzió ≤ ~11 GB, RVC-sweep csúcs ~13 GB. **Két RVC-sáv nem fér el** (CUDA OOM): `RVC_LANES=1`.
- A háttérfutások `nice -n 15`-tel indulnak, az asztal reagálóképessége számít; ugyanazt a klipet soha nem dolgozza két folyamat.

---

## 4. Utófeldolgozás és preview build

### 4.1 Generációk

- **1. generáció:** az owner által elfogadott, nyers masterek (a zárolt `finals` fájlok). Ezekhez soha nem nyúlunk, minden utófeldolgozás belőlük indul.
- **2. generáció:** a zárolt masterekből készített **egyetlen, legfrissebb** utófeldolgozott készlet (`$DATA/preview/boosted`); minden futás felülírja az előzőt. A dashboard végleges nézetében generáció-választó mutatja, melyiket játssza.

### 4.2 Az új baseline (owner, 2026-12-17)

A 2026-12-17-i preview build paraméterei a játékban jobbnak bizonyultak, ezért **ezek az új 2. generációs baseline-értékek** (`mapping/gen2_baseline.json`, `mapping/gen2_effects.json`):

| Elem | Érték | Hatás |
|---|---|---|
| Hangerő | `volume=1.75` | ×1,75 lineáris (+4,9 dB); a korábbi baseline ×1,40 volt |
| Basszus | `bass=g=9.2:f=110:w=0.7` | low-shelf +9,2 dB @ 110 Hz; a korábbi +8,0 dB volt |
| Visszhang | `aecho=0.85:0.9:75\|150:0.28\|0.14` | enyhe echo, csak az **administrator, blutarch, bombinomicon, mann_brothers, redmond** klipjein; a hangerő/basszus után, a limiter előtt |
| Limiter | `alimiter=limit=0.97:level=disabled` | a lánc végén, nem tud klippelni |

A teljes szűrőlánc (echo-s beszélőknél): `volume=1.75,bass=g=9.2:f=110:w=0.7,aecho=0.85:0.9:75|150:0.28|0.14,alimiter=limit=0.97:level=disabled`.
A korábbi baseline (×1,40 / +8 dB, 2026-12-15) a `gen2_baseline.json` `previous` mezőjében maradt; a `mapping/gen2_next_build.json` megszűnt (beolvadt a baseline-ba).
Minden további kísérlet ebből indul és mindig az 1. generációs masterekből renderelődik.

### 4.3 A preview csomag

- **Jelenleg a játékban:** 7 598 elfogadott magyar klip (7 557 mp3 + 41 wav), 2. generáció, hash `ccb497eb8cb1ab16`, `tf/custom/tf2hu_preview_vo/` (build 2026-12-17 08:49, telepítve 08:50; 7 598/7 598 fájl, 0 kihagyott). A többi sor angolul szól.
- **Build:** `python -m run.preview_finals --build --boost --echo --jobs 3` (a paraméterek a baseline-ból jönnek; `--gain`, `--bass-db` felülírja kísérletnél), majd `--install` (a játék ne fusson), `--status`, `--remove`. A zárolt lenyomatok érvényesek maradnak, mert az effekt külön kimeneti könyvtárba készül.
- A build csak az owner kifejezett utasítására fut. A `build.json` rögzíti a generációt, a szűrőt, az echo-s beszélőket és a fájlszámot (a dashboard folyamat-oldala ezt mutatja).
- **Végleges telepítés** (minden végleges klip, eredeti formátumban, `tf/custom/tf2hu_hungarian_vo/`): hátra, owner jóváhagyással.

---

## 5. Review és dashboard

### 5.1 Értékelő dashboard (ASP.NET Core MVC + SQLite)

```bash
./review.sh start|stop|restart|status|build    # a ./v3.sh start magától is elindítja; egyébként csak az owner kérésére
```

- Cím: `http://127.0.0.1:8765/` (csak loopback). A build a `$DATA/dotnet-artifacts` alá kerül (.NET 10 SDK kell). Tárolás: `state/review/review.db` (verdiktek, véglegesek, elutasítások, javítási kérések).
- Beszélőnként a kész klipek és az **A–J take-ek**, mindegyiknél a gépi átirat, az átment-jel (✓), a szócserés takeknél a tényleges szöveg és a mérőszámok (Whisper, időzítés, RVC-hasonlóság, érzelem-, szókockázat-jelzők). Szűrők, élő állapot fül; billentyűparancs nincs (owner kérés).
- **Nézetek:** normál lista, „Végleges (locked)”, „Elutasitott (open)”, „📄 Átiratok” (`/api/transcripts`), folyamat-oldal (`/api/process`: javító körök, szerzés, review, 1./2. generáció, auditok, terv `agent/plan_items.tsv`). A véglegesnél generáció-választó (1. gen = nyers masterek, 2. gen = utófeldolgozott, ld. 4. szakasz).
- Elfogadás / elutasítás + megjegyzés + okcímkék azonnal mentődnek, a döntés később átírható. A páros lejátszó (angol → magyar) a kiválasztott beszélőre szűkít.

### 5.2 Állapotok

| Jel | Jelentés |
|---|---|
| ⚪ szürke | nem hallgatott (kész, nincs verdikt) |
| 🔵 kék | elfogadott, véglegesítésre vár |
| 🟡 sárga | javítva, újrahallgatandó (vagy javítási kérés elküldve) |
| 🔴 piros | elutasított |
| 🔒 zöld | végleges (zárolt) |
| 🔧 | javító körben új take-ekkel lecserélt klip (22 take, újrahallgatandó) |

### 5.3 Véglegesítés és elutasítások

- **Véglegesíteni csak az LLM tud**, egy review-hullám lezárása után, az owner jelentésére: `python -m run.finalize_v3 --all` rögzíti a `finals` táblát SHA-256 lenyomattal (`--check` ellenőrzi). A szerver a véglegesre küldött módosítást 409-cel utasítja el; feloldás csak az owner kifejezett kérésére (`unfinalize`).
- Az elutasítottakat `python -m run.reject_v3 --all` sorolja az „Elutasitott (open)” nézetbe (`rejects` tábla). A véglegesítés törli a rejects-sort, a végleges mindig erősebb. Az „angol maradjon” verdikt a klipet az eredeti angolon hagyja (`mapping/keep_original.tsv`, `rule=copy`), ez nem nyitott elutasítás.
- **Javítási kérés:** az „Elutasitott (open)” nézetben a klipre szabad szöveggel megadható, mi a baj és milyen új variációk kellenek (az eredeti A–J variációkra betűjellel lehet hivatkozni); a klip sárga lesz, a kérést az LLM dolgozza fel (`fix_requests`; API: `GET/POST/DELETE /api/fixreq`).
- A v3 javítása javítóköteg (`state/v3/fixes.json`, `./v3.sh fixplan add-fixes`): `fix-mann_brothers-000` (28 kétszereplős klip, szegmensenkénti renderelés, `run/v3_two_voice_fix.py`) és `fix-bombinomicon-000..002` (72 klip). A regenerált klip régi verdiktjét törli (a `verdict_log` megőrzi), zárolt klipekhez nem nyúl.

---

## 6. Javító körök (R1 / R2 / U1)

A nyitott elutasításokat és az egyediségi cseréket a v3-tól független javító lánc kezeli: `run/repair_*.py`, vezérlés `./repair.sh` (`--round r1|r2|u1`). Körönként külön gyökér és állapot
(`$DATA/v3r1`, `v3r2`, `v3u1`; `$STATE/repair/<kör>`); a `$STATE/repair/active.json` mondja meg, melyik klip takeje hol van. Végleges klipet a lánc nem módosít; az eredmény a `candidates.json`-ba kerül, a régi bejegyzés a `rollback.json`-ba (`./repair.sh rollback` visszaállít).

| Kör | Mire való | Take / klip | Állapot |
|---|---|---|---|
| **R1** | az owner elutasított klipjeinek újragyártása ([docs/REPAIR-R1.md](docs/REPAIR-R1.md)) | 22 take: A–J új szövegváltozat (1. címke-készlet), K–T ugyanaz a 2. készlettel, U–V a régi szöveg két újrarendezése; ismétlődő mondat kapuja (`dup`) | **KÉSZ**: 61/61 köteg, 1 194/1 194 klip, 827 dup take félretéve; 4 klipnek nincs átment take (MB-0023, MB-0024, MERAS-0760, SCOUT-1554) |
| **R2** | az owner konkrét kérései a javított klipeken (`translation/repair_r2/`, 100 klip, 16 fájl) | 22 take, ugyanaz a lánc | **KÉSZ**: 24/24 köteg, 118/118 klip; az utolsó két klip: ENGIN-0275 `változat:E`, SPY-0480 `változat:A` |
| **U1** | egyediség: új szöveg a 710 ismétlődő / szó-tikes elfogadott klipre (`translation/repair_u1/`, 38 fájl); staged, a véglegesek érintetlenek | 20 take/klip, 43 köteg / 14 200 take | **SZÜNETEL** (owner kérés, 2026-12-17 00:42): 36/43 köteg, 633/710 klip; folytatás `./repair.sh start --round u1` az owner szavára |

**Szerzői szöveg ellenőrzése:** `python -m run.repair_check --all` (R1); R2-re a saját dossziéval és a szószűrővel:
`python -m run.repair_check --dossier $STATE/repair/r2/dossier --max-rate 8 --allow "$(paste -sd'|' $STATE/repair/r2/allowed_words.txt)" translation/repair_r2/*.tsv` (100 sor, 0 hiba; `allowed_words.txt` 116 szó, `max_rate.txt` 8 szótag/s).
**Zárolt klip cseréje** (pl. az U1 eredménye) csak az owner szavára, `unfinalize` + váltás útján történik.
A MB-0007 kétszereplős klip szegmensenkénti renderelése: `run/repair_two_voice.py`; az elavult kötegek újratervezése: `run/repair_plan.py` (`stale_clips()`, `rebatch()`).

---

## 7. Parancsok

```bash
# Generálás (CSAK az owner utasítására)
./v3.sh status                                         # fut-e, szakasz, kész kötegek, megállás oka
./v3.sh start [--stop-qwen] | resume | pause           # indítás / folytatás / azonnali, biztonságos leállítás
./v3.sh derive                                         # 3. fázis: származtatott MvM (csak 0 nyitott elutasításnál, owner szavára)
./v3.sh fixplan show | add-fixes                       # a fagyott kötegterv / javítókötegek hozzáadása
./repair.sh status [--round r1|r2|u1]                  # javító kör állapota
./repair.sh start --round u1|r2 [--partial]            # javító kör indítása (owner szavára)
./repair.sh pause | resume | plan | rollback [--ids ID ...]

# Review, véglegesítés
./review.sh start|stop|restart|status|build            # dashboard
python -m run.finalize_v3 --all [--dry-run|--check]    # a review-hullám véglegesítése
python -m run.reject_v3 --all [--dry-run|--check]      # az elutasítások besorolása

# Preview és utófeldolgozás
python -m run.preview_finals --build --boost --echo --jobs 3      # 2. generáció a baseline-paraméterekkel
python -m run.preview_finals --install [--dry-run] | --status | --remove   # a játékba: tf/custom/tf2hu_preview_vo/ (a játék ne fusson)

# Ellenőrzés, karbantartás
python -m mapping.lines --check                        # state/lines.tsv és translation/*.tsv egyezése
python -m run.repair_check --all                       # R1 szerzői szöveg ellenőrzése
python -m run.pron_refresh --apply                     # kiejtési szótár újraalkalmazása
python -m run.accepted_audit                           # ismétlődő mondatok, szó-tikek mérése
python -m run.bootstrap --check                        # függőségek hash-ellenőrzése
python -m pytest -q tests                              # 872 egységteszt (a projekt-venv Pythonjával)
```

Python: a projekt-venv (`thirdparty/venv/bin/python`); a Whisper/RVC/torch-os lépések `rvc_env`, a hasonlóság `gate_env`, az isolator `isolator_env`, a Canary `canary_env`. Modulként, a repó gyökeréből futtatunk (`python -m run.x`).

**A repó gyökere** csak belépési pontokat tartalmaz: `README.md`, `AGENTS.md`, `rebuild.sh` (újraépítés), `v3.sh` (generálás), `repair.sh` (javító körök), `review.sh` + `review.html` (dashboard), `gpu.sh` (a leváltott review-v2 GPU-sor vezérlése).
A kód a `common/`, `mapping/`, `pipeline/`, `run/`, `dashboard/`, `tests/`, a fordítás a `translation/`, a dokumentáció a `docs/`, az ügynöki állapot az `agent/` alatt van.

---

## 8. Adatelrendezés és kód-térkép

### 8.1 Adat (`TF2HU_DATA`, alapértelmezés `/data/project/tf2hu`)

| Könyvtár | Tartalom |
|---|---|
| `thirdparty/` | környezetek (`venv`, `rvc_env`, `gate_env`, `isolator_env`, `canary_env`, `pw_env` + `pw_browsers`), modellek, az audio.cpp build, cache-ek |
| `input/` | az eredeti angol VO, bájtra azonos a VPK-val (12 728 fájl) |
| `rvc/dataset/`, `rvc/models/` | beszélőnkénti tanítóadat (a 9 zsoldosnál `_human` / `_robot`) és a 26 kész RVC-modell |
| `v3/` | **a generálás hangja**: `raw/`, `converted/`, `final/`, `mastered/<A–O>/<beszélő>/`, `batches/<köteg>/` (lépésjelzők, `tts.json`, `gate.json`, `entries.json`), `eq/` |
| `v3r1/`, `v3r2/`, `v3u1/` | a javító körök hangja, ugyanazzal a felépítéssel (R1 kész, R2 kész, U1 staged) |
| `preview/` | `boosted/` = a 2. generáció egyetlen készlete (7 598 WAV, `manifest.json`); `finals/` = a telepítendő csomag (7 598 fájl + `build.json`) |
| `state/` | gépi állapot: `lines.tsv` (per-sor tábla), `v3/` (`autopilot.json`, `plan.json`, `fixes.json`, `ALERT`), `repair/{r1,r2,u1}/` (`plan.json`, `autopilot.json`, `dossier/`, `rollback.json`, R2: `allowed_words.txt`, `max_rate.txt`; U1: `candidates.json`, `PAUSE`), `repair/active.json`, `review/` (`review.db`, `candidates.json`), `audit/`, `english.tsv` (Whisper), `tf2_phonemes_en.tsv` (hivatalos angol) |
| `dotnet-artifacts/` | a dashboard build-kimenete (a repóba nem kerül) |
| `converted_v1/` | a régi (review-v1) konverzió; a többi régi hangkönyvtár (`tts/`, `converted/`, `final/`, `mastered/`, `out/`) a 2026-12-08-i tiszta lap óta üres |

Mentés a repón kívül nincs (a 2026-12-02-i másolatot törölték). Az RVC tanítási logok és köztes checkpointok törölve: újratanításhoz az `rvc/dataset`-ből kell újraindítani.
Disk: `df -h /data` letöltés előtt; az új verzió a régit **törli** (nem archiváljuk).

### 8.2 Kód-térkép

| Terület | Modulok |
|---|---|
| Alap | `common/{paths,tts_lexicon,hu_phon}.py` (minden útvonal, kiejtés), `run/bootstrap.py` (hash-pinelt letöltések), `run/audiocpp_pins.py`, `run/{rvc,gate,isolator}_env.py`, `run/build_audiocpp.sh`, `rebuild.sh`, `requirements/*.txt` |
| Extrakció, adat | `mapping/{extract_audio,roster,lines,asr_english,rvc_dataset}.py`, `mapping/{nonspeech_rules,tts_lexicon,speech_overrides,keep_original,tf2_glossary_hu,emotion_alts,pron_dictionary,pron_swaps}.tsv`, `translation/*.tsv` |
| RVC-tanítás | `run/{rvc_step,rvc_train,rvc_split_datasets,robot_params,pitch_plan,pitch_tune}.py`, `run/rvc_all.sh` |
| TTS | `pipeline/{drama3_adapter,drama3_binding,drama3_tags,sentence_tags,synthesis_request,take_lineage,two_voice}.py`, `run/{tts_batch,tts_verify,tts_missing,tts_inputs}.py` |
| **Pipeline v3** | `run/v3_main.py` (`./v3.sh`), `v3_autopilot` (szakaszgép), `v3_plan` (kötegek, változatok, csere), `v3_fixplan`, `v3_chain` (jelzők, folytatás), `v3_steps`, `v3_tts` (15 take), `v3_gate` + `ctc_literal` (két hallgató), `v3_swaps`, `v3_rank`, `v3_two_voice_fix`, `v3_actions`, `v3_derive` + `v3_derive_db` (3. fázis), `finalize_v3`, `reject_v3` |
| **Javító körök** | `run/repair_main.py` (`./repair.sh`), `repair_plan`, `repair_batches`, `repair_roots`, `repair_rollback`, `repair_tts`, `repair_steps`, `repair_dupcheck`, `repair_check`, `repair_dossier`, `repair_two_voice`, `repair_u_select`, `accepted_audit`, `repair_whisper`, `repair_wordstats` |
| Utófeldolgozás | `run/boost_finals.py` (2. generáció), `run/preview_finals.py` (csomag + telepítés), `run/install_dub.py`, `pipeline/{mastering,master_gate,encode_final}.py` |
| Hangfeldolgozás | `pipeline/{rvc_convert,rvc_batch,rvc_sweep,rvc_seed,rvc_gate,speaker_sim,voice_isolator}.py` |
| Ellenőrzők, mérők | `run/{emotion_tags,emotion_meter,emotion_cues,word_flags,voice_metrics,pron_check,pron_refresh,pron_dictionary,pron_v3_*,tf2_glossary,tf2_phonemes,tf2_line_audit,d3_lexicon,asr_alt,asr_canary,tts_status}.py` |
| Dashboard | `dashboard/` (ASP.NET Core MVC + SQLite), `review.html`, `review.sh` |
| Leváltott (review v2) | `run/gpu_queue.{py,sh}` (`./gpu.sh`), `run/apply_review.{py,sh}`, `run/reconvert_candidates.py`, `run/review_ready.py`, `run/review_en.py`, `run/preview_master.py` |
| Docs-eszköz | `docs/render_pipeline.py` (a folyamatábra renderelése) |

---

## 9. Toolchain és modellek

*Frissesség-ellenőrzés: 2026-12-14, csak lekérdezés. **Owner döntés: most nem frissítünk**, a pinelt verziók a már elfogadott klipekkel konzisztensek.*

| Elem | Verzió | Megjegyzés |
|---|---|---|
| OS, hardver | Arch Linux (kernel 7.3), RTX 3090 Ti 24 GB (sm_86), 16 CPU mag, 46 GB RAM | – |
| NVIDIA driver / CUDA | 620.85.02 / 13.5.37 | naprakész |
| gcc / cmake / ninja | 16.2.1 / 4.5.0 / 1.13.2 | naprakész |
| ffmpeg / Rubber Band / uv | 9.0.2 / 4.0.0 / 0.13.14 | uv: 0.13.15 elérhető |
| .NET SDK (dashboard) | 10.0.114 | 10.0.16 elérhető |
| **audio.cpp** (Drama 3 motorja) | v0.9.7 (`b913f2e`), forrásból (`run/build_audiocpp.sh`) | v0.9.8 megjelent; **nem frissítünk**, a Drama 3 kimenetét változtathatja |

| Python-környezet (`thirdparty/`) | Python / torch | Mire |
|---|---|---|
| `venv` | 3.13 | projekt-eszközök, tesztek |
| `rvc_env` | 3.12, torch 2.7.1+cu118 | RVC tanítás/inferencia, Whisper (szándékosan pinelt) |
| `gate_env` | 3.12, torch 2.9.1+cu128 | ECAPA-TDNN beszélő-hasonlóság |
| `isolator_env` | 3.12, torch cu128 | `inworld-voice-isolation` |
| `canary_env` | 3.12, torch 2.9.1+cu128, NeMo 3.0 | Canary-1b-v2 (harmadik magyar ASR) |
| `pw_env` + `pw_browsers` | Playwright + Chromium | a dashboard böngészős tesztje és a folyamatábra PNG-je |

**A környezetek külön torch-verziókat használnak, soha nem keverjük őket.** Pinek: `requirements/*.txt`; részletek: [docs/ENVIRONMENT.md](docs/ENVIRONMENT.md).

| Modell | Verzió / pin | Szerep |
|---|---|---|
| **Drama 3 GGUF V2** (Q4_K_S, 25,6 GB) | `Jmica/Drama-3-GGUF` @`060acc8` | magyar TTS |
| **RVC** | `Retrieval-based-Voice-Conversion-WebUI` @`81eed5e` (v2 48k, rmvpe, hubert) | hangszín-konverzió, 26 modell |
| **Whisper large-v3** / **-hu** | `openai/whisper-large-v3` / `Trendency/whisper-large-v3-hu` | generikus kapu, angol átirat / kiejtés-besorolás |
| **BuzzASR/hungarian**, **Canary-1b-v2** | @`4c7e9c3`, @`d455706` | második és harmadik magyar ASR-vélemény |
| **wav2vec2 XLSR-53 magyar** | `jonatasgrosman/...-hungarian` | szó szerinti CTC-hallgató |
| **ECAPA-TDNN** | `speechbrain/spkrec-ecapa-voxceleb` @`0f99f2d` | beszélő-hasonlóság |
| **voice-isolator** | `inworld/voice-isolator` @`9b0285b` (Apache-2.0) | hangleválasztás |
| **audeering emotion** | `audeering-emotion/` | érzelemmérő, csak HU–EN **különbségként** |

Minden letöltés hash-pinelt (`run/bootstrap.py`, `python -m run.bootstrap --check`).
**Licenc:** a Drama 3 (Fish Audio kutatási/community licenc) és az audeering érzelemmodell (CC-BY-NC-SA) nem kereskedelmi: **személyes használat**; a modellek és a belőlük készült anyag terjesztése külön mérlegelést igényel.

---

## 10. Feladatok

Státusz: **kész** / **folyamatban** / **szünetel** / **todo**. A régebbi kész sorok: [docs/DONE.md](docs/DONE.md).

| # | Mit | Státusz |
|---|---|---|
| V3.1 | 1. fázis: normál beszéd, fix ábécé-sorrend, soronként 15 take | **kész** (251/251 köteg) |
| V3.2 | 2. fázis: a saját szövegű MvM robot-sorok (35 köteg, 944 klip) | **szünetel** (14/35 köteg, 342/944 klip; folytatás: `./v3.sh resume`, owner szavára) |
| V3.3 | Owner meghallgatás a dashboardon | **kész a jelenlegi anyagra**: 9 358 végleges (7 598 magyar + 1 760 angol), 0 nyitott elutasítás |
| V3.4 | R1 javító kör (22 take/klip, külön gyökér, visszagörgethető) | **kész** (61/61 köteg, 1 194 klip) |
| R2 | R2 kör: az owner konkrét kérései (100 szerzőzött klip) | **kész** (24/24 köteg, 118 klip; mind a 20 egykori nyitott elutasítás elfogadva) |
| V3.5 | 3. fázis: származtatott MvM (`./v3.sh derive`, 2 592 sor, ~2 óra) | **todo** (feltétele, a 0 nyitott elutasítás, teljesül; csak az owner szavára indul) |
| V3.6 | Végleges kódolás az eredeti formátumra + overlay `tf/custom/tf2hu_hungarian_vo` alá | **todo** (telepítés előtt owner jóváhagyás kell) |
| V3.7 | 2. generációs utófeldolgozás | **kész**: az új baseline (×1,75, +9,2 dB @ 110 Hz, limiter 0,97, echo az 5 beszélőn) jóváhagyva, 2026-12-17; a végleges build minden végleges klipre a V3.6 előtt, owner jóváhagyással |
| V3.8 | Preview a játékban (elfogadott magyar klipek, a többi angol) | **kész**: 7 598 klip telepítve (2026-12-17 08:50, hash `ccb497eb8cb1ab16`) |
| V3.9 | Egyediség: ismétlődő mondatok és szó-tikek csökkentése ([docs/UNIQUENESS-PLAN.md](docs/UNIQUENESS-PLAN.md)) | **szünetel**: a szöveg kész (710/710 klip), a render 36/43 köteg; a zárolt klipek cseréje csak az owner szavára |
| R.2 | A teljes újraépítés nulláról; a `rebuild.sh` frissítése a v3-ra | todo |
| T.1 | A `line_audit.tsv` jelöltjei (hivatalos angol vs. fordítás), SPY-0261 `rvc_only` | todo |

---

## 11. Ismert gyenge pontok

- **Hosszeloszlás:** a magyar TTS-klipek jelentős része hosszabb az eredetinél; a mastering gyorsítása ≤ +20 %, ami hallhatóan sietősebb hangot ad.
- **RVC-minőség** beszélőnként eltér: a Pyro, a Mann Brothers és a Bombinomicon kevés adatból tanult; a tanítóklipeken a hangleválasztás nem segít (a játék eredeti hangjai tiszták).
- **A Whisper-kapu gyenge**, a rejtett torzulásokat nem fogja meg; a végső ítélet emberi. Az érzelemmérő csak **különbségként** (HU–EN) használható.
- **Az eredeti előadás prozódiájának** átvitele a magyarra még nincs megoldva. Irányok: időtérképes (Rubber Band `--timemap`) tempó az egyenletes gyorsítás helyett; hangerő-burkoló átvitele; az eredeti f0 relatív alakja az RVC-nek (kísérlet, nagy kockázat); szó-szintű javítás egy egész klip eldobása helyett.

---

## 12. Dokumentáció

| Dokumentum | Tartalom |
|---|---|
| [docs/PIPELINE-V3.md](docs/PIPELINE-V3.md) | a jelenlegi pipeline lépésről lépésre, közérthetően |
| [docs/DECISIONS.md](docs/DECISIONS.md) | owner döntések és mérési tanulságok |
| [docs/ENVIRONMENT.md](docs/ENVIRONMENT.md) | verziók, modellek, fájlhelyek, az audio.cpp build |
| [docs/REBUILD.md](docs/REBUILD.md) | újraépítés a nulláról |
| [docs/REPAIR-R1.md](docs/REPAIR-R1.md), [docs/REPAIR-R1-AUTHORING.md](docs/REPAIR-R1-AUTHORING.md) | az R1 javító kör: take-ek, kötegek, visszagörgetés; a szerzői szabályok |
| [docs/UNIQUENESS-PLAN.md](docs/UNIQUENESS-PLAN.md) | egyediség: ismétlődő mondatok és szó-tikek terve (U1) |
| [docs/RESEARCH-2026-12.md](docs/RESEARCH-2026-12.md), [docs/AUDIT-2026-12-08.md](docs/AUDIT-2026-12-08.md) | mérési tanulságok (modellek, mérők); a 2026-12-08-i audit |
| [docs/DONE.md](docs/DONE.md) | kész feladatok (történeti lista) |
| `docs/pron_v3/`, `docs/superpowers/` | kiejtési szó-listák; tervek és specifikációk |
| `docs/pipeline.mmd`, `docs/img/pipeline.png`, `docs/render_pipeline.py` | a folyamatábra forrása, képe és a renderelő szkript |
| `agent/STATE.md` | pillanatnyi munkaállapot |
