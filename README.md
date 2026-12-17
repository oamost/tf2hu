# tf2hu – Team Fortress 2 magyar szinkron

**Cél:** a TF2 teljes angol hanganyagának jó minőségű, autentikus magyar szinkronja, amely megőrzi az eredeti karakterek lelkét, hangulatát és dinamikáját
(prozódia, időzítés, humor, hangszín).

> **Állapot dióhéjban (2026-12-17)**
>
> - **Az R2 render: 21/22 köteg, 115/116 klip kész** (2026-12-17 ~08:29; `./repair.sh status --round r2`): a hurok fut (armed `--partial` loop, gyökér `$DATA/v3r2`), épp az utolsó régi köteg (`r1-medic-001`, MEDIC-0085) renderel; utána magától beszúrja a 2 elavult klip (ENGIN-0275, SPY-0480) friss kötegét (stale rebatch `3fd087f`) és rendereli. HEAVY-0468 kötege (`r1-heavy-001`) elkészült -> elutasítása törölve. Utána az owner átnézi az új javításokat a dashboardon.
> - **Az U1 staged render SZÜNETEL** (owner kérés, 2026-12-17 00:42; `./repair.sh status --round u1`): 36/43 köteg kész (633/710 klip), gyökér `$DATA/v3u1`; a loop és a watcher leállítva, folytatás az R2 után; a jelöltek csak a `$STATE/repair/u1/candidates.json`-ba kerülnek, a véglegesek érintetlenek.
> - **Az R1 javító kör KÉSZ:** 61/61 köteg, 1 194/1 194 klip lecserélve, 0 hibás köteg; 827 ismétlődő take félretéve, 4 klipnek nincs átment take (MB-0023, MB-0024, MERAS-0760, SCOUT-1554). Az owner 83 klipet elfogadott (+83), 6-ot elutasított megjegyzéssel (lásd R2).
> - **Az R2 szerzés KÉSZ:** a 16 egykori nyitott elutasítás mind szerzőzve (100 szerzőzött klip, 100 sor, 16 fájl a `translation/repair_r2/`-ben; `repair_check --dossier $STATE/repair/r2/dossier --max-rate 8 --allow "$A" translation/repair_r2/*.tsv`: 100 rows, 0 errors, 435 warnings; `allowed_words.txt` 116 szó, `max_rate.txt` 8); 2. hullám: SOLDI-1086, SCOUT-1079/1087/1186, SNIPE-1189/1079; 3. hullám: SNIPE-0877/0878; 4. hullám (`cab2b68` + `4dd430a`): HEAVY-0468, MEDIC-0085, MERAS-0449..0453, MERAS-0646; 5. hullám (`80c24b0`): ENGIN-0275 „Hé,”-vel (utólag felülírva); 6. hullám (`590db60`): ENGIN-0275 újra (10 változat „Hé,” + „segíts”/„segítés”; owner: legyen inkább „segits” vagy „segités”, mert a „segitséget” nem birja kiejteni) és SPY-0480 (10 változat 1 szótagos előszóval + „segítsen”; owner: legyen „segitsen”, elé random szó: hé, kérem stb); a 2 nyitott elutasítás dosszié-sora frissítve (`dur` 0.922 / 0.530; a többi sor változatlan), `allowed_words.txt` 116 (+ „segítés”), `max_rate.txt` 7 -> 8 (SPY-0480 0.53 s, „szó + segítsen” 4 szótag = 7.55/s > 7; a limit-szabály max(limit, max_rate)) (a 3 „angol maradjon” — DEMOM-0239, DEMOM-0278, HEAVY-0334 — keep_original, nincs szerzőzés). Az MB-0007 két-hangos klip szegmensenkénti renderelése (`run/repair_two_voice.py`) kész (`a03fa07`, 872 teszt). A v3 pipeline szünetel (2. fázis **14/35**; folytatás csak az owner szavára: `./v3.sh resume`).
> - **Kész:** az 1. fázis (251/251 köteg), az R1 kör, az U1 szerzői szöveg (710/710 klip) és az R2 szöveg (100/100 klip). **Folyamatban:** az R2 renderelés (21/22 köteg, 115/116 klip kész; az utolsó régi köteg renderel, utána a 2 friss újrakötegelés: ENGIN-0275, SPY-0480), az U1 renderelés szünetel; utána az owner meghallgatása.
> - Összesen **9 354 végleges** sor (7 594 elfogadott magyar + 1 760 „angolul marad”), **3 nyitott elutasítás** (ENGIN-0275, MEDIC-0085, SPY-0480; mind szerzőzve; a javított kötegek készültekor magától fogy). A preview csomag **7 421 klip** (hash `1c40f39eda28b165`, telepítve); a 173 új elfogadott magyar klip nincs benne, a következő build csak az owner explicit szavára készül, a 4.7-ben megadott paraméterekkel.
> - A 2. generációs alap (×1,40 hangerő, +8 dB basszus @110 Hz, limiter 0,97) és a **visszhang baseline** (5 beszélő) is jóváhagyva (owner, 2026-12-16; ld. 4.7).
> - **Hátra:** U1/R2 lezárása és review, a 2. fázis folytatása, 3. fázis (származtatott MvM), az ismétlődések cseréje ([docs/UNIQUENESS-PLAN.md](docs/UNIQUENESS-PLAN.md)), kódolás és telepítés (ez előtt owner jóváhagyás kell).

**Tartalom:**
[1. Folyamatábra](#1-folyamatábra) ·
[2. Státusz mátrix](#2-státusz-mátrix) ·
[3. Toolchain](#3-toolchain) ·
[4. Pipeline stratégia](#4-pipeline-stratégia) ·
[5. Modellek](#5-modellek) ·
[6. Szöveg és kiejtés](#6-szöveg-és-kiejtés) ·
[7. Review és dashboard](#7-review-és-dashboard) ·
[8. Parancsok](#8-parancsok) ·
[9. Adatelrendezés](#9-adatelrendezés) ·
[10. Kód-térkép](#10-kód-térkép) ·
[11. Feladatok](#11-feladatok) ·
[12. Ismert gyenge pontok](#12-ismert-gyenge-pontok-és-fejlesztési-irányok) ·
[13. Dokumentáció](#13-dokumentáció)

---

## 1. Folyamatábra

![A teljes pipeline az extrakciótól a telepítésig](docs/img/pipeline.png)

*Jelmagyarázat: zöld = kész, sárga = fut, szürke = hátra. A kép forrása: [`docs/pipeline.mmd`](docs/pipeline.mmd) (Mermaid); újrarenderelése Playwrighttal PNG-be, ld. [`docs/ENVIRONMENT.md`](docs/ENVIRONMENT.md).*

A folyamat szavakban, szakaszonként:

| Szakasz | Mi történik | Állapot |
|---|---|---|
| **I. Extrakció** | az eredeti angol VO kinyerése a játékból, per-sor tábla (`state/lines.tsv`) | kész |
| **II. RVC-tanítás** | 26 modell (ember + robot hangszín beszélőnként) | kész |
| **Szöveg** | fordítás, érzelem-tagek, kiejtési szótár, szócserék | kész |
| **1–2. fázis: TTS** | Drama 3, soronként 15 take, majd kapu (Whisper + CTC, csere-tanulás) | 1. fázis kész, 2. fázis 14/35 (**szünetel**) |
| **IV–VI. Hangfeldolgozás** | RVC-konverzió → hangizolátor → mastering → rangsor | a kötegekkel együtt fut |
| **Review** | az owner a dashboardon választ, az LLM véglegesít | folyamatban |
| **Javítás (R1/R2 kör) + U1** | R1: 22 take klippenként (új szövegváltozatok + újrarendezett elutasított szöveg), külön gyökér, visszagörgethető; R2: az owner nyitott elutasításai ugyanazzal a lánccal; U1: 20 új take a 710 egyediség-jelölt klipre, staged | **R1 kész** (1 194/1 194 klip, 0 hibás köteg); **R2 render: 21/22 köteg, 115/116 klip kész** (az utolsó régi köteg, `r1-medic-001` renderel; utána a 2 friss újrakötegelés: ENGIN-0275, SPY-0480; 100 szerzőzött klip); **U1 szünetel** (36/43 köteg) |
| **3. fázis: származtatott MvM** | elfogadott normál take → robot-RVC → izolátor → mastering az MvM klipre | hátra (csak ha minden elutasított ki van javítva) |
| **Kódolás és telepítés** | eredeti formátum, overlay `tf/custom` alá | hátra, **owner jóváhagyással** |

A repó csak a szerzői kódot, a fordítási korpuszt (`translation/*.tsv`) és a szabályokat tartalmazza. Minden letöltött, kinyert, tanított vagy generált adat a repón
kívül van (`common/paths.py`, `TF2HU_DATA`, alapértelmezés `/data/project/tf2hu`).

---

## 2. Státusz mátrix

### Összkép

| Mutató | Érték |
|---|---|
| A `state/lines.tsv` sorai | **12 728** (ebből 1 526 `rule=copy`: angolul marad; 11 202 magyar sor) |
| A fagyott terv (`state/v3/plan.json`) | **8 580 klip**: 251 normál köteg (7 636 klip) + 35 saját szövegű MvM köteg (944 klip), soronként 15 take, összesen **128 700 take** |
| Származtatott MvM (3. fázis, nincs a tervben) | **2 592 sor**: új Drama 3 vagy kapu nélkül, elfogadott normál take-ből robot-RVC-vel és masteringgel |
| Elkészült klip (masteringgel) | **7 978** (2026-12-15 06:36-i mérés, az R1 24 javított klipjével; az R1 és az U1 óta nem újraszámolva) |
| Ebből zárolt (végleges, SHA-256) | **6 778** (2026-12-15 06:36-i mérés; azóta +83 elfogadott R1-take zárolva) |
| Nyitott owner-elutasítás | **3** (ENGIN-0275, MEDIC-0085, SPY-0480; mind szerzőzve; a javított kötegek készültekor magától fogy, kiindulás 1 194) |
| Kész, de még nem hallgatott (szürke) | **30** (2026-12-15 06:36-i mérés: 24 az R1-ben újragyártott, 6 pyro MvM) |
| Véglegesített sorok összesen | **9 354** (7 594 elfogadott magyar + 1 760 soha nem gyártott „angolul marad” sor) |
| Nem beszéd sorok klip-azonosító nélkül | ~30 |

**2026-12-17:** a véglegesített és elutasítás számai a legfrissebbek (R1 lezárva, R2 kérések); a gyártott/zárolt/nem hallgatott sorok a 2026-12-15 06:36-i mérésből valók (az R1 első kötege után). A mátrix a lekérdezés pillanatát mutatja (`review.db`, `candidates.json`, `lines.tsv`, `plan.json`); hátralévő TTS = a v3 2. fázis (MvM) még nem gyártott klipjei (szünetel), az R1/R2/U1 körökről lásd a 7.5 szakaszt.

### Beszélőnként (2026-12-15 06:36, az R1 első kötege után; a véglegesek és az elutasítások azóta: lásd az Összkép táblát)

| Beszélő | Sor | Angolul marad | Gyártott klip | Zárolt | Elutasítva | Nem hallgatott | Hátralévő TTS | Származtatott |
|---|---|---|---|---|---|---|---|---|
| administrator | 803 | 0 | 802 | 729 | 49 | 24 | 0 | 0 |
| blutarch | 132 | 0 | 131 | 122 | 9 | 0 | 0 | 0 |
| bombinomicon | 134 | 0 | 134 | 106 | 28 | 0 | 0 | 0 |
| bot_worker | 9 | 9 | 0 | 0 | 0 | 0 | 0 | 0 |
| demoman | 1064 | 195 | 554 | 465 | 89 | 0 | 0 | 315 |
| engineer | 961 | 182 | 602 | 481 | 121 | 0 | 0 | 177 |
| heavy | 1500 | 179 | 761 | 703 | 58 | 0 | 0 | 560 |
| hhh | 43 | 43 | 0 | 0 | 0 | 0 | 0 | 0 |
| mann_brothers | 28 | 0 | 28 | 21 | 7 | 0 | 0 | 0 |
| medic | 716 | 125 | 469 | 404 | 65 | 0 | 0 | 122 |
| merasmus | 788 | 0 | 767 | 629 | 138 | 0 | 0 | 0 |
| monoculus | 20 | 20 | 0 | 0 | 0 | 0 | 0 | 0 |
| pauling | 343 | 0 | 343 | 306 | 37 | 0 | 0 | 0 |
| pyro | 322 | 135 | 103 | 89 | 8 | 6 | 0 | 84 |
| redmond | 111 | 0 | 111 | 103 | 8 | 0 | 0 | 0 |
| scout | 1768 | 174 | 885 | 762 | 123 | 0 | 268 | 441 |
| sfx | 44 | 44 | 0 | 0 | 0 | 0 | 0 | 0 |
| sniper | 1313 | 103 | 757 | 577 | 180 | 0 | 115 | 338 |
| soldier | 1452 | 193 | 719 | 596 | 123 | 0 | 112 | 428 |
| spy | 946 | 117 | 595 | 503 | 92 | 0 | 107 | 127 |
| wheatley | 231 | 7 | 217 | 182 | 35 | 0 | 0 | 0 |
| **ÖSSZESEN** | **12728** | **1526** | **7978** | **6778** | **1170** | **30** | **602** | **2592** |

**Oszlopok:**
**Angolul marad** = `rule=copy` sor (az eredeti angol szól) ·
**Gyártott klip** = masteringelt klip a `candidates.json`-ban ·
**Zárolt** = a gyártott klipből véglegesített (`finals`, SHA-256; a soha nem gyártott angolul maradó sorok nincsenek benne) ·
**Elutasítva** = nyitott owner-elutasítás ·
**Nem hallgatott** = szürke, kész, de nincs verdikt ·
**Hátralévő TTS** = a fagyott tervben lévő, még nem gyártott klip ·
**Származtatott** = 3. fázisú MvM sor (nincs a tervben).
A klip-azonosító nélküli nem beszéd sorok miatt a beszélőnkénti oszlopok néhány sorral eltérhetnek.

A tábla forrása: `state/lines.tsv`, `state/v3/plan.json`, `state/review/candidates.json`, `state/review/review.db`; mindig újraszámolva, kézzel nem módosítva.

**Lemez (2026-12-15):** a `/data` 201 GB szabad (35 % szabad; az R1 körhöz kb. 40 GB kell), a `/project` partíción 336 GB szabad.

---

## 3. Toolchain

*Frissesség-ellenőrzés: 2026-12-14, csak lekérdezés. **Owner döntés: most nem frissítünk**, mert a különbség az upstreamhez képest csekély; a pinelt verziók a már elfogadott klipekkel konzisztensek.*

### 3.1 Gép és rendszer

| Elem | Verzió | Upstream-állapot |
|---|---|---|
| OS, hardver | Arch Linux (kernel 7.3), RTX 3090 Ti 24 GB (sm_86), 16 CPU mag, 46 GB RAM | – |
| NVIDIA driver | 620.85.02 | naprakész |
| CUDA toolkit | 13.5.37 | naprakész |
| gcc / cmake / ninja | 16.2.1 / 4.5.0 / 1.13.2 | naprakész |
| ffmpeg / Rubber Band | 9.0.2 / 4.0.0 | naprakész |
| uv | 0.13.14 | 0.13.15 elérhető (apró) |
| .NET SDK (dashboard) | 10.0.114 (`dotnet-sdk-10.0`) | 10.0.16 elérhető (apró) |
| `Microsoft.Data.Sqlite.Core` + `SQLitePCLRaw.bundle_sqlite3` | 10.0.0 / 2.1.11 | a rendszer `libsqlite3`-át használja (a csomagolt `e_sqlite3` 2.1.11-nek biztonsági figyelmeztetése van) |

### 3.2 Python-környezetek (`<TF2HU_DATA>/thirdparty/`)

| Környezet | Python / torch | Mire | Építő | Upstream-állapot |
|---|---|---|---|---|
| `venv` | 3.13 | projekt-eszközök, tesztek (srctools, numpy, pytest) | `rebuild.sh init` | naprakész |
| `rvc_env` | 3.12, torch 2.7.1+cu118 | RVC tanítás/inferencia, Whisper large-v3 (transformers) | `python -m run.rvc_env` | az RVC kód miatt szándékosan pinelt (régi gradio, fastapi, httpx) |
| `gate_env` | 3.12, torch 2.9.1+cu128 | ECAPA-TDNN beszélő-hasonlóság (CPU) | `python -m run.gate_env` | csak apró elmaradások (CUDA-könyvtárak 12.8 → 12.9, httpx, huggingface-hub) |
| `isolator_env` | 3.12, torch cu128 | `inworld-voice-isolation` | `python -m run.isolator_env` | ugyanaz, mint a `gate_env` |
| `canary_env` | 3.12, torch 2.9.1+cu128, NeMo 3.0 | Canary-1b-v2, harmadik magyar ASR-vélemény (`run/asr_canary.py`) | kézzel (`uv pip install`, ld. a fájl fejléce) | apró elmaradások |
| `pw_env` + `pw_browsers` (opcionális) | Playwright + Chromium (`PLAYWRIGHT_BROWSERS_PATH`) | a dashboard böngészős tesztjéhez és a folyamatábra PNG-jéhez | kézzel | – |

**Figyelem:** a környezetek külön torch-verziókat használnak, **soha nem keverjük őket**. Pinek: `requirements/*.txt`; az `rvc_env` sha256-lock a modulban.

### 3.3 audio.cpp (a Drama 3 motorja)

| Mi | Érték |
|---|---|
| Verzió | **v0.9.7** (`b913f2e`), forrásból fordítva (`run/build_audiocpp.sh`) |
| Upstream | v0.9.8 megjelent (2026-12-08), 65 további commit a `main`-ben; **nem frissítünk**, mert a Drama 3 kimenetét változtathatja |
| Hova kerül | `audio.cpp-drama3/app/` (`audiocpp_cli`, `audiocpp_server`), CUDA futásidejű libek az `audio.cpp-bin/runtime/` alatt |
| CMake | Ninja, Release, `AUDIOCPP_MODEL_SET=full`, CUDA + CUDA-gráfok + OpenMP, Vulkan kikapcsolva, `CMAKE_CUDA_ARCHITECTURES=86` |

A pontos build: [`docs/ENVIRONMENT.md`](docs/ENVIRONMENT.md).

---

## 4. Pipeline stratégia

### 4.1 Három fázis

1. **Fázis: normál beszéd.** Fix ábécé-sorrend (administrator … wheatley, mint a dashboard), köteg-alapú Drama 3, soronként 15 take.
2. **Fázis: saját szövegű MvM robot-sorok** (944 klip, 35 köteg, `<beszélő>-mvm-NNN`), ugyanaz a lánc.
3. **Fázis: származtatott MvM** (2 592 sor, `<beszélő>-mvmdup-NNN`): az owner által elfogadott normál take-ből robot-RVC → izolátor → mastering; nincs új Drama 3, nincs kapu. Indítás: `./v3.sh derive`, csak az owner szavára, **és csak akkor, ha minden elutasított klip ki van javítva (0 nyitott elutasítás); hamarabb semmiképpen** (owner, 2026-12-14). Ezt a kód is kikényszeríti: amíg van javítatlan elutasítás, a `derive` `REFUSED` üzenettel visszautasít, kerülő út nincs (`run/v3_derive_db.py: open_rejects`).

Nincs pilot és nincs külön tesztfutás: minden élesben megy. Részletes, számozott lépések: [docs/PIPELINE-V3.md](docs/PIPELINE-V3.md); terv: `docs/superpowers/specs/2026-12-08-pipeline-v3-clean-slate-design.md`.

### 4.2 Soronként 15 take

| Take-csoport | Mi |
|---|---|
| **A–J** (10 terv-take) | a sor szövegváltozatai: az eredeti szöveg és a szócsere-jelöltek kombinációi, legkevesebb cserével kezdve; két változatnál 5/5, háromnál 4/3/3 a felosztás; ahol nincs cserélhető szó, ott mind a tíz szövege azonos, csak a seed más |
| **K–O** (5 take) | az eredeti szöveg öt take-je szócsere és alternatív tag nélkül, új seedekkel |
| **D és I** / **E és J** | az első / a második alternatív érzelem-tag készletet viszi (`mapping/emotion_alts.tsv`, ugyanazok a szavak) |

A dashboard a v3 **A–J** take-jeit játssza le (owner kérés, 2026-12-12), a generálás a K–O take-eket is elkészíti; az R1 körben javított klipeknél mind a 22 take (A–V) látszik.

### 4.3 Kapu és kiválasztás

- **Két hallgató:** Whisper large-v3 és egy szó szerinti CTC-modell (`run/v3_gate.py`, `run/ctc_literal.py`); a második és harmadik magyar ASR (`BuzzASR`, `Canary`) véleményként használható.
- **Csere-tanulás** (`run/v3_swaps.py`, `mapping/pron_swaps.tsv`): ha egy szó rendre rosszul szól, a rendszer a cserét tanulja meg, csak az A–J take-eknél.
- **RVC-minőségkapu: KI** (owner döntés; `RVC_GATE=1` kapcsolja vissza), az RVC-sweep marad; hibás rácspontból paraméter nem íródik.
- **Rangsor:** `run/v3_rank.py`; a végső ítélet az owneré (dashboard).
- **Új mérő** csak akkor kerül be, ha a saját klipjeinken mérve egyértelműen jobb (mérési tanulságok: [docs/RESEARCH-2026-12.md](docs/RESEARCH-2026-12.md)).

### 4.4 Hangerő (szabály a végső buildre)

Minden dubolt klip integrált hangerejének (ebur128 LUFS) az angol eredetivel kell egyeznie: tiszta gain, ±24 dB clamp, `alimiter`, −1 dBTP true-peak plafon; a mastering beszélőnként rögzített hangszín-EQ-val dolgozik. A keep-original (angol) klipek byte-azonosak.
A Horseman, Monoculus, robot-sfx és az owner által angolnak hagyott klipek változatlanul települnek; a lecserélt VO a hivatalos szervereken is működik (`tf/custom`).

### 4.5 Hibavédelem

Minden lépés jelzőfájlokkal folytatható. Ha a motor nem ad hangot, vagy 3 köteg egymás után hibás, a futás megáll és kiírja az okát (`state/v3/ALERT`); kevés lemezhelynél megáll; a már kész hangot soha nem törli.
A „tiszta lap” (régi hang törlése) egyszer, 2026-12-08-án lefutott (`state/v3/reset.done`), és visszautasít, ha már van kész v3-as köteg.

### 4.6 Indítás és szüneteltetés

- **Nincs automatikus indulás.** A generálás csak a `./v3.sh start` parancsra indul, amit az agent **kizárólag az owner utasítására** ad ki (`--stop-qwen`, ha a helyi Qwen-t is le kell állítani).
- `./v3.sh pause` azonnal leállít mindent a GPU-munkával együtt; a következő `start` / `resume` onnan folytatja. Élesítés (`state/v3/ARMED`) nélkül a háttérfolyamat azonnal kilép.
- Foglalt GPU (pl. fut a játék) vagy futó Qwen esetén a `start` nem vár, hanem visszautasít és kiírja az okát. Figyelő-automatizmus nincs: az állapotot a `./v3.sh status` mutatja.
- **A GPU-t az agent soha nem használja magától** (sem tesztre, sem A/B-re, sem buildre).

### 4.7 Utófeldolgozás: 1. és 2. generáció (owner, 2026-12-14/15)

- **1. generáció (baseline):** az owner által elfogadott, nyers masterek (a zárolt `finals` fájlok). Ezekhez soha nem nyúlunk, minden utófeldolgozás belőlük indul.
- **2. generáció:** a zárolt masterekből készített **egyetlen, legfrissebb** utófeldolgozott másolat (`$DATA/preview/boosted`); minden futás felülírja az előzőt, tehát mindig pontosan egy 2. generációs készlet van. A dashboard végleges nézetében generáció-választó dönti el, melyiket játssza, és klippenként megjelenik a „Utófeldolgozás (2. gen)” sor.
- **Jóváhagyott alap (owner, 2026-12-15):** hangerő **×1,40**, basszus **+8 dB @ 110 Hz**, limiter **0,97** (`mapping/gen2_baseline.json`). A jövőbeli kísérletek ebből indulnak, és mindig az 1. generációs masterekből renderelődnek.
- **Visszhang (owner által jóváhagyott echo baseline, 2026-12-16):** az administrator, bombinomicon, redmond, blutarch és mann_brothers klipjeire enyhe visszhang (`mapping/gen2_effects.json`: `aecho=0.85:0.9:75|150:0.28|0.14`), a jóváhagyott hangerő/basszus alap után és a limiter előtt. A jövőbeli visszhang-kísérletek ebből indulnak, és mindig az 1. generációs masterekből renderelődnek. Bekapcsolás: `python -m run.preview_finals --build --boost --echo`.
- **Preview-csomag:** `python -m run.preview_finals --build|--install|--remove`; a jelenlegi csomag 7 421 elfogadott magyar végleges klip (a fenti 5 beszélő echo-val), telepítve a `tf/custom/tf2hu_preview_vo/` alá (2026-12-17 06:44); a többi sor angolul szól. A zárolt lenyomatok érvényesek maradnak, mert az effekt külön kimeneti könyvtárba készül.
- **A következő preview build paraméterei (owner, 2026-12-17; `mapping/gen2_next_build.json`):** a jóváhagyott 2. generációs baseline-hoz képest **+25 % hangerő** (`volume=1.75`, a baseline 1.40 helyett) és **+15 % basszus** (`bass=g=9.2:f=110:w=0.7`, a baseline 8.0 dB helyett; a +15 % a dB-értékre értendő), a megszokott 5 beszélőn (administrator, bombinomicon, redmond, blutarch, mann_brothers) a jóváhagyott enyhe echo (`aecho=0.85:0.9:75|150:0.28|0.14`), a lánc végén `alimiter=limit=0.97:level=disabled` (nem tud klippelni). **Nem baseline-váltás:** a `mapping/gen2_baseline.json` (1.40 / 8.0 dB) és a `mapping/gen2_effects.json` érintetlen marad; a build a zárolt 1. generációs masterekből indul, kimenet `$DATA/preview/boosted` majd a csomag `$DATA/preview/finals`. Parancs: `python -m run.preview_finals --build --boost --echo --gain 1.75 --bass-db 9.2 --jobs 3` (majd `--install`; a játék ne fusson). **Csak az owner explicit utasítására** indul; a jelenlegi 1. generációs csomag addig 7 421 klip.

### 4.8 Erőforrás-szabályok (kötelezők minden GPU/CPU-s feladatra)

1. **Egy GPU-s lépés egyszerre** (egy 24 GB-os kártya, ~23,5 GB használható).
2. **Mért VRAM-igények:** Drama 3 `cpu_expert_layers=14` (a BF16 embed/fej profil alapértéke, `pipeline/drama3_adapter.py`) ~19–21 GB, **egyedül** fut; Whisper large-v3 ~5,6 GB batch 8-cal (3 shard); RVC-tanítás ~10–11 GB/folyamat; RVC-konverzió ≤ ~11 GB; **RVC-sweep csúcs ~13 GB**. **Két RVC-sáv nem fér el** (CUDA OOM, mérve 2026-11-27): `RVC_LANES=1`.
3. **CPU:** 16 mag; a háttérfutások `nice -n 15`-tel indulnak, és a terhelés nem megy a magok száma fölé: az asztal reagálóképessége számít.
4. Ugyanazt a beszélőt/klipet soha nem dolgozhatja két folyamat (a v3 hurok zárral védett); a hosszú futás saját folyamatcsoportban fut (`setsid`), így a `pause` minden GPU-munkáját egyszerre állítja le.
5. A futtatók folytathatók: megszakítás után újraindítva a kész munkát kihagyják; a retake által félretett klipekhez: `python -m run.restore_missing --all`.

---

## 5. Modellek

| Modell | Verzió / pin | Szerep | Upstream-állapot |
|---|---|---|---|
| **Drama 3 GGUF V2** (Q4_K_S, 25,6 GB) | `Jmica/Drama-3-GGUF` @`060acc8` (a fishaudio 2026-10-29-i checkpointja) | magyar TTS (a V1 törölve 2026-12-08) | naprakész |
| **RVC** | `Retrieval-based-Voice-Conversion-WebUI` @`81eed5e` + előtanított v2 48k G/D, rmvpe, hubert | hangszín-konverzió, 26 modell | a `main` csúcsa |
| **Whisper large-v3** | `openai/whisper-large-v3` | generikus kapu, angol átirat | változatlan (2024) |
| **Whisper large-v3 magyar** | `Trendency/whisper-large-v3-hu` | kiejtés-besorolás | változatlan (2025) |
| **BuzzASR/hungarian** | @`4c7e9c3` | második magyar ASR (`run/asr_alt.py`) | naprakész |
| **Canary-1b-v2** | `nvidia/canary-1b-v2` @`d455706` | harmadik magyar ASR (`run/asr_canary.py`) | naprakész |
| **wav2vec2 XLSR-53 magyar** | `jonatasgrosman/wav2vec2-large-xlsr-53-hungarian` | szó szerinti hallgató, nyelvi modell nélkül (`run/ctc_literal.py`) | – |
| **ECAPA-TDNN** | `speechbrain/spkrec-ecapa-voxceleb` @`0f99f2d` | beszélő-hasonlóság | naprakész |
| **voice-isolator** | `inworld/voice-isolator` @`9b0285b` (Apache-2.0) | hangleválasztás | naprakész |
| **audeering emotion** | `audeering-emotion/` | érzelemmérő (`run/emotion_meter.py`), csak HU–EN **különbségként** | – |

Minden letöltés hash-pinelt (`run/bootstrap.py` `DECLARED_ARTIFACTS`; a forrásból épülők kivételével). Ellenőrzés: `python -m run.bootstrap --check`.

**Licenc:** a Drama 3 (Fish Audio kutatási/community licenc) és az audeering érzelemmodell (CC-BY-NC-SA) nem kereskedelmi: **személyes használat**; a modellek és a belőlük készült anyag terjesztése külön mérlegelést igényel.

---

## 6. Szöveg és kiejtés

- **Szöveg kész:** fordítás (`translation/*.tsv`) + érzelem-tagek, kiejtési szótár mind a 8 375 szóra (`mapping/pron_dictionary.tsv`), 72 kézzel, mondatban ellenőrzött szócsere (`mapping/pron_swaps.tsv`).
- **R1 javító szöveg kész:** `translation/repair_r1/*.tsv`, 1 194/1 194 klip, soronként 10 szóváltozat két érzelem-tag készlettel; ellenőrzés: `python -m run.repair_check --all` (1 194 sor, 0 hiba). A 27 Textless sor szöveg-újraellenőrzése: `agent/reports/r1-textless-recheck.md` (SCOUT-0103 javítva). Az R2 szerzői szövege (`translation/repair_r2/`) kész (100/100 klip, 100 sor).
- **Kiejtési szótár frissítve (2026-12-16):** 3 276 `MEASURED_V3` sor; az új R1/U1 take-ek után újra kell alkalmazni: `python -m run.pron_refresh --apply`.
- **Ismétlődések (owner szabály, 2026-12-15):** egy beszélőn belül minden elfogadott mondat egyedi legyen, és a beszélők közti szó-tikek (tökfej, átkozott, haver…) ritkuljanak. Mérés: `python -m run.accepted_audit` (368 ismétlődő csoport, 466 többlet klip); az U1 kiválasztás `python -m run.repair_u_select` (710 klip = 468 duplikátum + 256 szó-tik). **A szerzési szöveg kész:** `translation/repair_u1/*.tsv` (38 fájl, 710/710 klip, `repair_check` 0 hiba). Terv és végrehajtási sorrend: [docs/UNIQUENESS-PLAN.md](docs/UNIQUENESS-PLAN.md); a renderelés staged körként **szünetel** (owner kérés 2026-12-17 00:42; 36/43 köteg kész, 633/710 klip; folytatás `./repair.sh start --round u1`; 43 köteg / 14 200 take, gyökér `$DATA/v3u1`, jelöltek a `$STATE/repair/u1/candidates.json`-ba, a véglegesek érintetlenek), zárolt klipet csak az owner szavára nyitunk.
- **Érzelem-tagek:** a mondat elején és ott is, ahol az érzelem változik; támogatott minden lépésben (Drama 3, `tts_lexicon`, `tts_verify`, `run.emotion_tags`).
- **A TF2 helye:** a kód a Steam `libraryfolders.vdf`-ből találja meg (`paths.game_root()`; `TF2HU_GAME`, `TF2HU_STEAM_VDF` felülírja). A játék fájljai csak olvashatók; kizárólag a végső `tf/custom/tf2hu_hungarian_vo` overlay telepíthető.

---

## 7. Review és dashboard

### 7.1 Értékelő dashboard (ASP.NET Core MVC + SQLite)

```bash
./review.sh start|stop|restart|status|build    # a ./v3.sh start magától elindítja (az owner kérése: generálás közben bármikor review-zhasson)
```

- Cím: `http://127.0.0.1:8765/` (csak loopback). A build a `$TF2HU_DATA/dotnet-artifacts` alá kerül (.NET 10 SDK kell).
- Beszélőnként a kész klipek és az **A–J take-ek** (a K–O take-eket 2026-12-12 óta nem játssza le a felület), mindegyiknél a gépi átirat, az átment-jel (✓), a szócserés takeknél a tényleges szöveg és a mérőszámok (Whisper, időzítés, RVC-hasonlóság, vékonyság, érzelem-, szókockázat-jelzők).
- Szűrők, **élő állapot** fül (GPU-sor); billentyűparancs nincs (owner kérés).
- **Új nézetek (2026-12-15):** „📄 Átiratok” nézet (`/api/transcripts`: a sorok szövege, a szerzői fájlok tartalma) és **folyamat-oldal** (`/api/process`: R1 javítás, szerzés, v3, review, 1./2. generáció, auditok, terv `agent/plan_items.tsv`).
- **Javított klipek:** 🔧 jelvény és 22 take; a végleges nézet generáció-választóval (1. gen = nyers elfogadott masterek, 2. gen = az egyetlen utófeldolgozott készlet, ld. 4.7), klippenként „Utófeldolgozás (2. gen)” sor.
- Elfogadás / elutasítás + megjegyzés + okcímkék a `state/review/review.db` SQLite-ba kerülnek; minden módosítás azonnal mentődik, a döntés később átírható.
- Az oldalsáv beszélőnként: fejléc (klipszám, megítélt %), apró bontássor (rendben / hibás / végleges), folyamatsáv, a **„hallgatásra”** számláló, robot-sor (MvM) számláló.

### 7.2 Állapotok

| Jel | Jelentés |
|---|---|
| ⚪ szürke | nem hallgatott (kész, nincs verdikt) |
| 🔵 kék | elfogadott, véglegesítésre vár |
| 🟡 sárga | javítva, újrahallgatandó |
| 🔴 piros | elutasított |
| 🔒 zöld | végleges (zárolt) |
| 🔧 | az R1 körben új take-ekkel lecserélt klip (22 take, újrahallgatandó) |

### 7.3 Véglegesítés és elutasítások

- **Véglegesíteni csak az LLM tud**, egy review-hullám lezárása után, az owner jelentésére: `python -m run.finalize_v3 --all` rögzíti a `finals` táblát SHA-256 lenyomattal (`--check` ellenőrzi); a szerver a véglegesítettre küldött módosítást 409-cel utasítja el. A véglegesített klipek a **„Végleges (locked)”** nézetbe kerülnek.
- Az elutasított klipek külön, csak olvasható nézetbe gyűlnek: `python -m run.reject_v3 --all` rögzíti a `rejects` táblát (SHA-256 lenyomattal, `--check` ellenőrzi); a besorolt klipek kikerülnek a normál listából az **„Elutasitott (open)”** nézetbe. A véglegesítés törli a rejects-sorukat, a végleges mindig erősebb.
- Mindkét csak olvasható nézet alján **kördiagram** mutatja az összetételt (végleges: magyar take / angol marad, illetve beszélőnként; elutasított: beszélőnként). A bal oldalsávban, a keresőmező alatt kompakt **páros lejátszó** szól angol → magyar sorrendben (▶ Pár, EN, HU, ⏭, ↻ auto: automatikus folytatás), a kiválasztott beszélőre szűkítve (a véglegeseknél az „angol maradjon” klipek kimaradnak). A Space leállítja.
- **Javítási kérés (az „Elutasitott (open)” nézetben):** a kiválasztott elutasított klip kártyája **a lap tetejére van rögzítve** (görgetéskor is látszik), egyetlen szövegmezővel: **mi a baj, és milyen új take-ek (variációk) kellenek**. Alatta fel van sorolva a klip **eredeti A–J variációja** (a Drama 3 bemenet, a gépi hallás, a kapu jele, és mindegyikhez ▶ lejátszó; az elutasított take pirossal), így hivatkozhatsz a betűjelekre.
  Az **Elküldés** után a klip **sárga** lesz (🟡 kérve), és a pipeline a jövőben újra feldolgozza az itt megadott bemenettel; az LLM kezeli a bemeneteket és a pipeline indítását (ez még nem történik meg magától).
  A lista szűrhető (minden / még nincs kérés / kérve), a **Visszavonás** újra pirossá teszi, az elküldéskor opcionálisan a következő kéretlen klipre ugrik. Az **eredeti hangfájl útvonala** (a játék telepítésében: a `tf/tf2_sound_vo_english_dir.vpk` és benne a `sound/vo/...` útvonal) mindenhol látszik: a kártya szövegei között, a páros lejátszónál és a lista soránál (egérrel rámutatva); a VPK helyét a `review.sh` adja át (`TF2HU_GAME_VPK`, `/api/meta`). A kördiagramok a két csak olvasható nézet **alján** vannak (nagy donut, rendezett sávok, a kiválasztott beszélő kiemelve), a klipkártya pedig a **lap tetejére van rögzítve**. A **végleges** és az **elutasított** nézet is szűrhető **beszélőnként** (a szám a beszélő klipjeinek darabszáma); a szűrő a számlálót és a páros lejátszó körét is követi.
  Tárolás: `state/review/review.db`, `fix_requests` (`clip_id`, `speaker`, `reason` = a teljes szöveg, `variants` = üres, `status` = `requested`|`done`, időbélyegek) + `fix_request_log` (előzmények); API: `GET/POST/DELETE /api/fixreq`.
  Ha a klip véglegessé válik vagy a verdiktje megváltozik, a kérés törlődik; ha a klip újragenerálódott (a régi verdikt törlődött), a `run.reject_v3 --all` `done`-ra állítja.
- A régi `run.apply_review finalize` a review-v2 könyvtárait hashelte, a v3-hoz nem használható.

### 7.4 Az elutasítások javítása

A v3-ban a javítás **javítóköteg**: a `state/v3/fixes.json` írja le, a `./v3.sh fixplan add-fixes` adja hozzá a fagyott tervhez, és a köteg a normál láncon fut végig (Drama 3 → kapu → RVC → izolátor → mastering).
Elkészült javítókötegek: `fix-mann_brothers-000` (28 kétszereplős klip, szegmensenkénti renderelés, `run/v3_two_voice_fix.py`) és `fix-bombinomicon-000..002` (32+32+8 = 72 klip, merasmusból átsorolva).
A köteg, amely klipeket regenerál, azok **régi verdiktjeit törli** (`run/v3_steps.py: step_ready`), így a dashboardon újra szürkék lesznek, és újra meg kell hallgatni őket; a `verdict_log` megőrzi az előzményt, a zárolt klipekhez a folyamat nem nyúl.

### 7.5 R1 javító kör (kész), U1 renderelés (szünetel), R2 kör (21/22 köteg kész, fut)

A nyitott elutasításokat a v3-tól független javító lánc javítja: `run/repair_{plan,roots,rollback,tts,steps,main,dupcheck}.py`, vezérlés: `./repair.sh` (`start [--partial|--after-v3]`, `pause`, `resume`, `status`, `plan`, `rollback`, mindegyik `--round r1|r2|u1`). Külön gyökér és állapot körönként (`$DATA/v3r1`, `$STATE/repair/r1`; R2: `$DATA/v3r2`, `$STATE/repair/r2/dossier`; U1: `$DATA/v3u1`, `$STATE/repair/u1`); a `$STATE/repair/active.json` mondja meg, melyik klip takeje hol van (a `finalize_v3.resolve` ezen át oldja fel).

- **22 take klippenként:** A–J új szövegváltozatok az 1. érzelem-tag készlettel, K–T ugyanaz a 2. tagkészlettel, U–V a régi elutasított szöveg két újrarendezése.
- **Ismétlődő mondat kapuja:** az ismétlődő take `dup` verdiktet kap, nem konvertálódik és a dashboardon nem jelenik meg.
- **Köteg után:** a klip új bejegyzése a `candidates.json`-ba kerül, a régi bejegyzés + elutasítás + verdikt sor a `rollback.json`-ba mentődik és törlődik (a klip szürke lesz, kikerül az elutasítottak közül); végleges kliphez nem nyúl. `./repair.sh rollback` visszaállítja a mentett állapotot.
- **R1 KÉSZ (2026-12-16):** 61/61 köteg, 1 194/1 194 klip lecserélve, 0 hibás köteg (`stage: done`), 827 take ismétlődő mondat miatt félretéve; 4 klipnek nincs átment take (`MB-0023`, `MB-0024`, `MERAS-0760`, `SCOUT-1554`). Az owner 83 klipet elfogadott (`finalize_v3 --all`: finals 8 241, `--check`: 0 változás), 6-ot elutasított megjegyzéssel.
- **R2 kör (21/22 köteg, 115/116 klip kész; fut):** `./repair.sh start --round r2 --partial` (owner szava, gyökér `$DATA/v3r2`, dosszié `$STATE/repair/r2/dossier`) — a 16 egykori nyitott elutasítás mind szerzőzve (`translation/repair_r2/`, 100 szerzőzött klip, 100 sor). A fagyott terv (`state/repair/r2/plan.json`) 22 köteg / 116 klip; 08:29-kor 21 köteg / 115 klip kész, az utolsó régi köteg (`r1-medic-001`, MEDIC-0085) renderel; az armed `--partial` hurok utána magától beszúrja a 2 elavult klip (ENGIN-0275, SPY-0480) friss kötegét és rendereli. **6. hullám (`590db60`):** ENGIN-0275 újraszerzőzve (`engineer.00.tsv`: 10 változat „Hé,” + „segíts”/„segítés” — Hé, segíts! / Hé, segíts már! / Hé, segíts hát! / Hé, segíts, na! / Hé, segíts most! / Hé, segíts, jó! / Hé, segíts, ott! / Hé, segíts, ám! / Hé, segíts, ember! / Hé, segítés kell!; tagek változatlanok) és SPY-0480 (`spy.00.tsv`: 10 változat 1 szótagos előszóval + „segítsen” — Hé, segítsen! / Na, segítsen! / Hát, segítsen! / Jó, segítsen! / Most, segítsen! / Ott, segítsen! / Ám, segítsen! / Hopp, segítsen! / Nézd, segítsen! / Ej, segítsen!; tagek változatlanok); a 2 nyitott elutasítás dosszié-sora frissítve (`dur` 0.922 / 0.530, `missed` újraszámolva; a többi sor változatlan — a `candidates.json`-ból való újraépítés az elfogadott sorokat elrontaná); `allowed_words.txt` 116 (+ „segítés”), `max_rate.txt` 7 -> 8 (SPY-0480 0.53 s, „szó + segítsen” 4 szótag = 7.55/s > 7; a limit-szabály max(limit, max_rate)); `repair_check --dossier $STATE/repair/r2/dossier --max-rate 8 --allow "$A" translation/repair_r2/*.tsv`: 100 rows, 0 errors, 435 warnings. A stale-rebatch javítás (`3fd087f`: `run/repair_plan.py` `stale_clips()`/`rebatch()`, `run/repair_main.py` `pending()`/`prepare()`, `tests/test_repair_stale.py`; teljes `tests`: 872 passed). Utána owner review a dashboardon.
- **U1 staged render (SZÜNETEL, owner kérés 2026-12-17 00:42):** `./repair.sh start --round u1` — 36/43 köteg kész (633/710 klip), 43 köteg / 710 klip / 14 200 take (20/klip), gyökér `$DATA/v3u1`; a jelöltek csak a `$STATE/repair/u1/candidates.json`-ba kerülnek, a véglegesekhez nem nyúl. A staged kör `text_ready`-je a saját dossziéjával és az élő szótárral ellenőriz. Folytatás: `./repair.sh start --round u1` az owner szavára.

---

## 8. Parancsok

```bash
./v3.sh status                                                   # fut-e, élesítve-e, szakasz, kész kötegek, megállás oka, dashboard
./v3.sh start [--stop-qwen]                                      # CSAK az owner utasítására: indítás / folytatás (a dashboardot is elindítja)
./v3.sh pause                                                    # azonnali, biztonságos leállítás (a dashboard fut tovább; a köteg a következő startnál folytatódik)
./v3.sh resume                                                   # folytatás szünet után
./v3.sh variants                                                 # a szócserés sorok listája (state/v3/swapped_lines.tsv)
./v3.sh fixplan show                                             # a fagyott kötegterv (state/v3/plan.json)
./v3.sh fixplan add-fixes                                        # javítókötegek hozzáadása a tervhez (state/v3/fixes.json)
./v3.sh derive                                                   # a 3. fázis származtatott MvM klipjei
./repair.sh status [--round r1|r2|u1]                            # javítás: fut-e, szakasz, szerzői klip/köteg, kész kötegek (alapértelmezés r1)
./repair.sh start [--partial|--after-v3] [--stop-qwen]           # CSAK az owner utasítására: --partial a commitolt szerzői fájlokon indul és követi az újakat; --after-v3 a v3 hurok végére vár
./repair.sh start --round u1                                     # CSAK az owner utasítására: az U1 jelöltek staged renderelése (20 take/klip, $DATA/v3u1); a zárolt take-ek érintetlenek
./repair.sh start --round r2                                     # CSAK az owner utasítására: az R2 kör (3 nyitott elutasítás, 100 szerzőzött klip, 22 take/klip, $DATA/v3r2, translation/repair_r2/)
./repair.sh pause | resume | plan | rollback [--ids ID ...]       # leállítás / folytatás / a kötegterv / a mentett állapot visszaállítása
python -m run.finalize_v3 --all [--dry-run|--check]              # a review-hullám véglegesítése
python -m run.reject_v3 --all [--dry-run|--check]                # az elutasítások besorolása az „Elutasitott (open)” nézetbe
python -m mapping.lines --check                                  # a state/lines.tsv és a translation/*.tsv egyezése (üres tábla: python -m mapping.lines)
python -m run.repair_check --all                                 # az R1 szerzői szöveg ellenőrzése (translation/repair_r1)
python -m run.pron_refresh --apply                               # a frissített kiejtési szótár újraalkalmazása az új R1/U1 take-ekre
python -m run.accepted_audit                                     # ismétlődő elfogadott mondatok és szó-tikek mérése ($STATE/audit)
python -m run.bootstrap --check                                  # függőségek hash-ellenőrzése
python -m run.preview_finals --build                             # preview-csomag: CSAK a véglegesített (elfogadott) klipek, az eredeti formátumban ($DATA/preview/finals)
python -m run.preview_finals --build --boost [--echo]            # 2. generáció: a zárolt masterekből ($DATA/preview/boosted; --echo: az 5 visszhangos beszélő)
python -m run.preview_finals --install [--dry-run] | --status | --remove   # a csomag a játékba: tf/custom/tf2hu_preview_vo/ (a játék ne fusson)
python -m pytest -q tests                                        # 872 egységteszt (a projekt-venv Pythonjával)
```

Python: a projekt-venv (`thirdparty/venv/bin/python`); a Whisper/RVC/torch-os lépések `thirdparty/rvc_env/bin/python`; a hasonlóság `gate_env`; az isolator `isolator_env`; a Canary `canary_env`.
Modulként, a repó gyökeréből futtatunk (`python -m run.x`); a közös útvonalmodul: `from common import paths`.

**A repó gyökere** csak belépési pontokat tartalmaz: `README.md`, `AGENTS.md`, `rebuild.sh` (újraépítés), `review.sh` + `review.html` (értékelő dashboard), `v3.sh` (a generálás), `repair.sh` (javító körök: R1/R2/U1).
A kód a `common/`, `mapping/`, `pipeline/`, `run/`, `dashboard/`, `tests/` alatt, a függőséglisták a `requirements/` alatt vannak.

---

## 9. Adatelrendezés

`TF2HU_DATA`, alapértelmezés `/data/project/tf2hu`:

| Könyvtár | Tartalom |
|---|---|
| `thirdparty/` | környezetek (`venv`, `rvc_env`, `gate_env`, `isolator_env`, `canary_env`; opcionálisan `pw_env` + `pw_browsers`), modellek (`audeering-emotion/`, `drama3-gguf/`, `voice-isolator/` …), az audio.cpp build, cache-ek, `tmp/` |
| `input/` | az eredeti angol VO, bájtra azonos a VPK-val (12 728 fájl) |
| `rvc/dataset/`, `rvc/models/` | beszélőnkénti tanítóadat (a 9 zsoldosnál `<név>_human` / `<név>_robot` szétválasztva); a kész modellek (`model.pth`, `index.faiss`, `provenance.txt`) |
| `v3/` | **a generálás hangja**: `raw/<A–O>/`, `converted/<A–O>/`, `final/<A–O>/`, `mastered/<A–O>/` (`<beszélő>/<klip>.wav`), `batches/<köteg>/` (lépésjelzők, `tts.json`, `gate.json`, `entries.json`), `eq/` (beszélőnkénti mastering-EQ) |
| `v3r1/`, `v3r2/`, `v3u1/` | a javító körök hangja, ugyanazzal a felépítéssel (`raw/`, `converted/`, `final/`, `mastered/`, `batches/`): R1 `$DATA/v3r1` (kész), R2 `$DATA/v3r2`, U1 staged `$DATA/v3u1` (a `$STATE/repair/active.json` rendeli a klipekhez, a v3 take-jeihez nem nyúl) |
| `preview/` | `finals/` = az 1. generációs preview-csomag; `boosted/` = a 2. generáció egyetlen készlete (ld. 4.7) |
| `tts/`, `converted/`, `final/`, `mastered/`, `out/preview/` | a review-v2 hangkönyvtárai: a 2026-12-08-i tiszta lap kiürítette őket (üresek); a régi `out/preview` verziók is törölve |
| `state/` | gépi állapot: `v3/` (`autopilot.json`, `ARMED`, `ALERT`, `plan.json` a fagyott kötegterv, `fixes.json` a javítókötegek, `swap_stats.json`, `backup/`), `repair/r1/` (R1: `autopilot.json`, `plan.json`, `rollback.json`, `PARTIAL`, `ARMED`, `backup/`, `dossier/`), `repair/r2/` (R2: `requests.tsv`, `dossier/`), `repair/u1/` (U1: `candidates.json`, `plan.json`), `repair/active.json` (melyik klip takeje hol van), `lines.tsv` (per-sor tábla), `english.tsv` (Whisper), `tf2_phonemes_en.tsv` (hivatalos angol), `review/` (SQLite `review.db`, `candidates.json`, `emotion/`, `emotion_meter.tsv`, `line_audit.tsv`, `fix_work/`), `audit/` (egyediség-riport), `gpu_queue/` (a leváltott review-v2 sor jelzői), `log.txt` |
| `dotnet-artifacts/` | a dashboard build-kimenete (a repóba nem kerül) |

Mentés nincs: a 2026-12-02-i másolatot (`/project/tf2hu-backup`) az owner kérésére töröltük (2026-12-08). **Törölve:** az RVC tanítási logok és köztes checkpointok (a tanítás nem folytatható, újratanításhoz az `rvc/dataset`-ből kell újraépíteni), a régi közös zsoldosmodellek, az RVC epoch-snapshotok, a régi `out/preview` verziók, a `tts_staging`, a `fix_work/cands` és a `tts/*/_takes`; a `converted_v1` még megvan.

---

## 10. Kód-térkép

| Terület | Modulok |
|---|---|
| Alap | `common/paths.py` (minden útvonal), `common/tts_lexicon.py`, `run/bootstrap.py` (hash-pinelt letöltések), `run/audiocpp_pins.py`, `run/{rvc,gate,isolator}_env.py` (a `canary_env` kézzel épül: `requirements/canary.txt`), `run/build_audiocpp.sh`, `rebuild.sh`, `requirements/*.txt` |
| I. extrakció, adat | `mapping/{extract_audio,roster,lines,asr_english,rvc_dataset}.py`, `mapping/{nonspeech_rules,tts_lexicon,speech_overrides,keep_original,tf2_glossary_hu}.tsv`, `translation/*.tsv` |
| II. RVC-tanítás | `run/{rvc_step,rvc_train,rvc_split_datasets,robot_params,pitch_plan,pitch_tune}.py`, `run/rvc_all.sh` |
| III. TTS | `pipeline/{drama3_adapter,drama3_binding,drama3_tags,sentence_tags,synthesis_request,take_lineage,two_voice}.py`, `run/{tts_batch,tts_verify,tts_missing,tts_inputs}.py`, `run/tts_all.sh` |
| Javítás | `pipeline/{gap_compact,pron_class}.py`, `run/{pron_check,reeval_verify,restore_missing}.py` |
| **Pipeline v3** | `run/v3_main.py` (`./v3.sh`), `run/v3_autopilot.py` (szakaszgép), `run/v3_plan.py` (kötegek, szövegváltozatok, csere + névelő), `run/v3_fixplan.py` (fagyott terv, javítókötegek), `run/v3_chain.py` (jelzők, folytatás, hibavédelem), `run/v3_steps.py` (a lépések), `run/v3_tts.py` (15 take, 48-as motorhívások), `run/v3_gate.py` + `run/ctc_literal.py` (két hallgató), `run/v3_swaps.py` (csere-tanulás), `run/v3_rank.py`, `run/v3_two_voice_fix.py` (kétszereplős renderelés), `run/v3_actions.py` (GPU-ellenőrzés, tiszta lap), `run/finalize_v3.py` (zárolás, SHA-256), `run/reject_v3.py` (elutasítások besorolása), `run/preview_finals.py` (preview-csomag), `run/boost_finals.py` (2. generáció) |
| **R1 javítás** | `run/repair_main.py` (`./repair.sh`), `run/repair_plan.py` (kötegek, 22 take), `run/repair_roots.py` (külön gyökér), `run/repair_rollback.py` (visszagörgetés), `run/repair_tts.py`, `run/repair_steps.py` (kapu, RVC, mastering), `run/repair_dupcheck.py` (ismétlődő mondat), `run/repair_check.py` (a szerzői szöveg ellenőrzése), `run/accepted_audit.py` (egyediség, szó-tikek) |
| Sor-átnézés, ellenőrzők | `run/emotion_tags.py` (chunkok `tempo` oszloppal, `prep`/`apply`), `run/tf2_glossary.py`, `run/tf2_phonemes.py`, `run/tf2_line_audit.py`, `run/d3_lexicon.py`, `run/emotion_meter.py` (CPU, EN↔HU különbség), `run/emotion_cues.py`, `run/word_flags.py`, `run/voice_metrics.py` |
| Mérők | `run/asr_alt.py` (BuzzASR, ugyanaz a felület, mint a Whisper), `run/asr_canary.py` (Canary, külön `thirdparty/canary_env`) |
| Kiejtés | `common/hu_phon.py` (hangtani összevetés), `run/pron_dictionary.py` → `mapping/pron_dictionary.tsv`, `mapping/pron_swaps.tsv`, `run/pron_v3_{chunks,qwen,auto,words}.py` (a szóverdiktek előállítása) |
| IV–VI | `pipeline/{rvc_convert,rvc_batch,rvc_sweep,rvc_seed,rvc_gate,speaker_sim,voice_isolator,mastering,master_gate,encode_final}.py`, `run/install_dub.py` |
| Értékelő dashboard | `dashboard/` (ASP.NET Core MVC + SQLite), `review.html`, `review.sh` |
| **Leváltott (review v2)** | `run/gpu_queue.{py,sh}` (`./gpu.sh`), `run/apply_review.{py,sh}`, `run/reconvert_candidates.py`, `run/review_ready.py`, `run/review_en.py`, `run/preview_master.py` |

---

## 11. Feladatok

Státusz: **kész** / **folyamatban** / **todo**. A régebbi, kész sorok a [docs/DONE.md](docs/DONE.md)-ben vannak.

| # | Mit | Státusz |
|---|---|---|
| V3.1 | 1. fázis: normál beszéd, fix ábécé-sorrend, soronként 15 take | **kész (251/251)** |
| V3.2 | 2. fázis: a saját szövegű MvM robot-sorok (15 take, Drama 3, kapu) | **folyamatban (14/35, szünetel)** |
| V3.3 | Owner meghallgatás a dashboardon generálás közben és után; új nézetek: „📄 Átiratok”, folyamat-oldal, 1./2. generációs lejátszás | **folyamatban** (9 354 végleges: 7 594 elfogadott magyar + 1 760 angolul marad; 3 nyitott elutasítás) |
| V3.4 | A nyitott elutasítások javítása: **R1 kör** (klippenként 22 take: 10 szóváltozat × 2 érzelem-tag + a régi szöveg két újrarendezése, ismétlődés-kapu, külön gyökér, visszagörgethető); terv: [docs/REPAIR-R1.md](docs/REPAIR-R1.md) | **kész (2026-12-16)**: 61/61 köteg, 1 194/1 194 klip lecserélve, 0 hibás köteg, 827 dup take félretéve; 4 klipnek nincs átment take (MB-0023, MB-0024, MERAS-0760, SCOUT-1554); owner: +83 elfogadva, 6 elutasítva |
| R2 | **R2 kör**: az owner nyitott elutasításai (egykor 16, mind szerzőzve: `translation/repair_r2/`, 100 szerzőzött klip, 100 sor; 6. hullám `590db60`: ENGIN-0275 „Hé, segíts/segítés”, SPY-0480 „szó + segítsen”, `max_rate` 8), ugyanaz a javító lánc | **21/22 köteg, 115/116 klip kész, fut**: 08:29-kor az utolsó régi köteg (`r1-medic-001`, MEDIC-0085) renderel; utána az armed `--partial` hurok magától beszúrja a 2 elavult klip (ENGIN-0275, SPY-0480) friss kötegét és rendereli; HEAVY-0468 kész (`r1-heavy-001`) |
| V3.5 | 3. fázis: az elfogadott normál take-ekből származtatott MvM sorok (`./v3.sh derive`) | todo (**csak** ha minden elutasított klip ki van javítva; a `derive` addig visszautasít) |
| V3.6 | Kódolás az eredeti formátumra és overlay-telepítés `tf/custom/tf2hu_hungarian_vo` alá; **telepítés előtt owner jóváhagyás** | todo |
| V3.7 | **2. generációs utófeldolgozás** a jóváhagyott alapon (×1,40 hangerő, +8 dB basszus @110 Hz, limiter 0,97) és a jóváhagyott enyhe **visszhang** az administrator, bombinomicon, redmond, blutarch és mann_brothers klipjeire (ld. 4.7) | **folyamatban**: az alap és a **visszhang baseline** is jóváhagyva (owner, 2026-12-16; `mapping/gen2_baseline.json`, `mapping/gen2_effects.json`), a preview-csomagban él (1 072 klip echo-val); a végleges build/telepítés minden végleges klipre csak az R1/U1 körök után, owner jóváhagyással, a V3.6 előtt |
| V3.8 | Preview mod a játékban (elfogadott magyar klipek, a többi angol) | **kész**: 7 421 klip telepítve a `tf/custom/tf2hu_preview_vo/` alá (2026-12-17 06:44, hash 1c40f39eda28b165, `run.preview_finals --status`) |
| V3.9 | **Egyediség**: beszélőn belüli ismétlődő mondatok és a beszélők közti szó-tikek csökkentése ([docs/UNIQUENESS-PLAN.md](docs/UNIQUENESS-PLAN.md), `run.repair_u_select`, `python -m run.accepted_audit`) | **szünetel**: a szerzői szöveg kész (710/710 klip, 38 fájl, 0 hiba); a staged renderelés 36/43 köteg kész (633/710 klip), owner kérésre 2026-12-17 00:42 óta szünetel (`./repair.sh start --round u1`: 43 köteg / 14 200 take, 20 take/klip, `$DATA/v3u1`; a jelöltek csak a `$STATE/repair/u1/candidates.json`-ba kerülnek, a véglegesek érintetlenek); a zárolt klipek cseréje csak az owner szavára történik (`unfinalize` + váltás) |
| R.2 | A teljes újraépítés nulláról; a `rebuild.sh` frissítése a v3-ra | todo |
| T.1 | A `line_audit.tsv` jelöltjei (hivatalos angol vs fordítás), SPY-0261 `rvc_only` | todo |

---

## 12. Ismert gyenge pontok és fejlesztési irányok

- **Hosszeloszlás:** a magyar TTS-klipek jelentős része hosszabb az eredetnél (a mastering gyorsítása ≤ +20 %), a +20 %-os gyorsítás hallhatóan sietősebb hangot ad.
- **RVC-minőség** beszélőnként eltér: a Pyro, a Mann Brothers és a Bombinomicon kevés adatból tanult; a tanítóklipeken a hangleválasztás nem segít (mérve: a játék eredeti hangjai tiszták, nincs mit kivenni).
- **A Whisper-kapu gyenge**, a rejtett torzulásokat nem fogja meg; a végső ítélet emberi. Az érzelemmérő (`emotion_meter`) csak **különbségként** (HU–EN) használható, nem abszolút jutalomként.
- **Az eredeti előadás prozódiájának** átvitele a magyarra még nincs megoldva. Irányok: időtérképes (Rubber Band `--timemap`) tempó az egyenletes gyorsítás helyett; hangerő-burkoló átvitele (±6 dB); az eredeti f0 relatív alakja az RVC-nek (kísérlet, nagy kockázat); szó-szintű javítás (a hibás szót újragenerálni egy egész klip eldobása helyett).

---

## 13. Dokumentáció

| Dokumentum | Tartalom |
|---|---|
| [docs/PIPELINE-V3.md](docs/PIPELINE-V3.md) | a jelenlegi pipeline lépésről lépésre, közérthetően |
| [docs/REBUILD.md](docs/REBUILD.md) | újraépítés a nulláról |
| [docs/ENVIRONMENT.md](docs/ENVIRONMENT.md) | verziók, modellek, fájlhelyek, az audio.cpp build |
| [docs/DECISIONS.md](docs/DECISIONS.md) | owner döntések és mérési tanulságok |
| [docs/RESEARCH-2026-12.md](docs/RESEARCH-2026-12.md) | mérési tanulságok (modellek, mérők) |
| [docs/REPAIR-R1.md](docs/REPAIR-R1.md) | az R1 javító kör: take-ek, kötegek, visszagörgetés |
| [docs/UNIQUENESS-PLAN.md](docs/UNIQUENESS-PLAN.md) | egyediség: ismétlődő mondatok és szó-tikek terve |
| [docs/DONE.md](docs/DONE.md) | kész feladatok |
| `agent/STATE.md` | pillanatnyi munkaállapot |
