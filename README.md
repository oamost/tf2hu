# tf2hu – Team Fortress 2 magyar szinkron

Cél: a TF2 teljes angol hanganyagának jó minőségű, autentikus magyar szinkronja, amely megőrzi az eredeti karakterek
lelkét, hangulatát és dinamikáját (prozódia, időzítés, humor, hangszín).

A repó csak a szerzői kódot és a fordítási korpuszt (`translation/*.tsv`) tartalmazza. Minden letöltött, kinyert, tanított
vagy generált adat a repón kívül van, a `paths.py` által definiált helyen.

## Munkafolytatás (új sessionben ezt kövesd)

A „folytassuk a munkát" kérés jelentése: **először olvasd el az `agent/STATE.md`-t** (ez a pillanatnyi állapot: mi kész,
mi fut, mi a következő lépés), utána a lenti feladattáblát. Az `agent/tasks/*.md` a workerek specifikációi, az
`agent/reports/*.md` a jelentéseik. Ellenőrizd, hogy a STATE-ben említett háttérfolyamatok (letöltés, build) és a
Qwen-lease még élnek-e (`qwen-lease status`, `pgrep -af run.bootstrap`), és a worker eredményeit mindig a saját
parancsaiddal ellenőrizd újra, mielőtt egy sort `kész`-re állítasz. A STATE.md-t minden lépés után frissítsd.

## Adatelrendezés (`/data/project/tf2hu`, felülírható: `TF2HU_DATA`)

| Könyvtár | Tartalom |
|---|---|
| `thirdparty/` | letöltött eszközök, modellek, venv-ek, cache-ek (`thirdparty/tmp` = TMPDIR) |
| `input/` | I. fázis: nyers angol hangklipek, bájtra azonos a VPK-val |
| `rvc/dataset/`, `rvc/models/` | II. fázis: beszélőnkénti tanítóadat és betanított RVC-modellek |
| `tts/` | III. fázis: nyers magyar Drama 3 klipek beszélőnként |
| `converted/` | IV. fázis: RVC-vel konvertált magyar klipek beszélőnként |
| `final/` | V–VI. fázis: isolatorral javított, masterelt, telepíthető klipek |
| `state/` | gépi állapot és `log.txt` |

A TF2 telepítést a kód a Steam `libraryfolders.vdf` alapján találja meg (`paths.game_root()`), nincs beégetett útvonal.
Felülírás: `TF2HU_GAME`, `TF2HU_STEAM_VDF`. A játék fájljai csak olvashatók; kizárólag a végső `tf/custom` overlay telepíthető.

## Pipeline

```
I. extrakció → II. RVC-tanítás (beszélőnként) → III. Drama 3 TTS → IV. RVC-konverzió → V. voice isolator → VI. mastering + telepítés
```

Az I–VI. fázis előtt egy **pilot** fut egyetlen beszélőn (Heavy, 10 változatos sor); a teljes korpuszra csak a pilot
meghallgatása és a döntés után skálázunk.

## Feladatok

Státusz: **kész** / **folyamatban** / **todo**. A „folyamatban” jelentése: a kód megvan, de az új elérési utakkal még nincs
végigpróbálva.

### 0. Alap és függőségek

| # | Mit | Kimenet | Státusz |
|---|---|---|---|
| 0.1 | Repó takarítása: QA-kód, markdown és a régi pipeline törlése | 34 fájlos repó; visszaállítási pont: `pre-cleanup-2026-11-24` tag | kész |
| 0.2 | Központi útvonalkezelés, külső adatkönyvtár, TF2 felfedezése Steam-metaadatból | `paths.py`; `python3 -m run.bootstrap --init --discover-game` rc=0 | kész |
| 0.3 | Drama 3 GGUF + `audiocpp` letöltése pinelt hash-sel | `thirdparty/drama3-gguf/…`, `thirdparty/audio.cpp-drama3/…`; `bootstrap --check` ok | kész |
| 0.4 | RVC checkout + `rvc_env` telepítése (`run/rvc_env.py`) | `thirdparty/rvc`, `thirdparty/rvc_env`; `bootstrap --check` ok | kész |
| 0.5 | `inworld/voice-isolator` vizsgálata (licenc, futtatás, VRAM, sample rate), deklarálása a bootstrapben | döntési jegyzet a commit üzenetében + a bootstrap `DECLARED_ARTIFACTS` bejegyzése | kész |
| 0.6 | Projekt-venv a függőségekkel (srctools, numpy, …), követelménylista rögzítése | `requirements.txt` + `thirdparty/venv` | kész |

### I. TF2 audio extrakció (nyers angol klipek)

| # | Mit | Kimenet | Státusz |
|---|---|---|---|
| I.1 | VO VPK kinyerése bájtra azonosan, CRC-ellenőrzéssel | `input/sound/vo/…` (12 728 fájl), `mapping/manifest_audio.tsv`; `python -m mapping.extract_audio --verify` rc=0 | kész |
| I.2 | Beszélő-hozzárendelés útvonal/fájlnév alapján | `mapping/roster.py` (minden fájl pontosan egy beszélőhöz vagy az `sfx` csoporthoz tartozik) | kész |
| I.3 | Beszélőnkénti lapos tábla: beszélő, útvonal, eredeti hossz, magyar szöveg, tagek, kategória (beszéd / nem-beszéd / ismertetlen) | `state/lines.tsv` (12 728 sor, fájlenként); `python -m mapping.lines` építi és jelentést nyom, `--check` ellenőrzi (árva/duplikált sorok, elavult tábla) | kész |
| I.4 | Időtartam-mérés az eredeti klipekről (időkényszer a TTS-hez) | az `I.3` tábla `original_duration_sec` oszlopa: fordítási érték, ha az hiányzik ffprobe-mérés (3 tizedesjegy); összesen 32 197,6 s | kész |
| I.5 | Nem-beszéd hangok (kiáltás, nevetés, nyögés, Pyro-mormolás, robotok, sfx) szétválasztása, és szabály: változatlan átvétel / csak RVC / TTS | `category` + `rule` oszlop az `I.3` táblában + `mapping/nonspeech_rules.tsv` szabályfájl (hangzáró regex, sfx, robot, `path_glob_untranslated`); `unknown` = 0 (speech 11669, nonspeech 1059: 985 rvc_only, 74 copy). A fordítás nélküli sorok Whisper-átirata (`state/english.tsv`) alapján mind hangadás | kész |

### II. RVC-tanítás beszélőnként (hangidentitás-modell)

| # | Mit | Kimenet | Státusz |
|---|---|---|---|
| II.1 | Tanítóadat-készítés beszélőnként: csak szavakat tartalmazó, tiszta klipek, 48 kHz mono s16 szeletek, szivárgásmentes train/val szétválasztás | `rvc/dataset/<beszélő>/{train,val}/` + `index.tsv`; `python -m mapping.rvc_dataset [--check]`, 17 beszélő, 11358 klip, 502,5 perc | kész |
| II.2 | Egy beszélő tanítása (preprocess, train, index, export) a `run/rvc_step.py` + `run/rvc_train.py` lánccal | `rvc/models/<beszélő>/` (`.pth` + `.index` + proveniencia JSON) | folyamatban |
| II.3 | Sorozatfuttató: összes beszélő sorban, folytatható, a GPU-t kizárólagosan használja | `python -m run.rvc_train <beszélő>… --dataset-root rvc/dataset` több beszélővel sorban; az `--all` kapcsoló még nincs, naplóbejegyzések a `state/log.txt`-ben | folyamatban |
| II.4 | Modell-ellenőrzés: ismert klipek visszakonvertálása, hangszín-hasonlóság és érthetőség mérése | beszélőnkénti mérési jelentés (`state/rvc_check/<beszélő>.json`) | todo |
| II.5 | Problémás hangok külön kezelése (Pyro mufla, robotok, torzított hangok): külön szabály vagy modell | döntés + szabály a `mapping/` alatt | todo |

### III. Drama 3 TTS (magyar, érzelemvezérelt, időkényszeres)

| # | Mit | Kimenet | Státusz |
|---|---|---|---|
| III.1 | Drama 3 adapter működésének igazolása az új útvonalakkal (egy sor szintézise) | egy WAV `tts/<beszélő>/` alatt + take-lineage rekord | folyamatban |
| III.2 | Referencia-klipek kiválasztása beszélőnként (az eredeti angol klip mint prozódia/érzelem-referencia) | determinisztikus referencialista (`state/refs/<beszélő>.tsv`) | todo |
| III.3 | Érzelem- és előadás-tagek a fordítási TSV `tags` oszlopából a Drama 3 szintaxisra (`drama3_tags` / `drama3_binding`) | hibamentes kérés minden sorra, érvénytelen tagre elutasítás | folyamatban |
| III.4 | Időkényszer: ha a generált klip hosszabb az eredetinél, újragenerálás vagy javaslat rövidebb szövegre, nincs vak nyújtás/zsugorítás | `timing_report.tsv` (eredeti vs. generált hossz, kockázat) | todo |
| III.5 | Batch-futtató: beszélőnként folytatható generálás, seedek és paraméterek rögzítve, hibás takek megőrzése | `tts/<beszélő>/<útvonal>.wav` + `take_lineage` rekordok | todo |

### IV. RVC utófeldolgozás (a magyar TTS ráhúzása a beszélő modelljére)

| # | Mit | Kimenet | Státusz |
|---|---|---|---|
| IV.1 | `pipeline/rvc_convert.py` működésének igazolása az új útvonalakkal (egy klip konverziója) | egy WAV `converted/<beszélő>/` alatt + metrikák | folyamatban |
| IV.2 | Batch-konverzió beszélőnként a beszélő saját modelljével, rögzített seed | `converted/<beszélő>/<útvonal>.wav` | todo |
| IV.3 | Prozódia-megőrzési mérés (f0-kontúr, hossz, energia a TTS és a konvertált klip között) | `state/rvc_prosody/<beszélő>.tsv` küszöbökkel, a küszöb alatti klipek listája | todo |

### V. Voice isolator utókezelés (visszhang, zaj, darabos hang)

| # | Mit | Kimenet | Státusz |
|---|---|---|---|
| V.1 | A `inworld/voice-isolator` integrálása adapterként (bemenet: `converted/`, kimenet: `final/`) | `pipeline/voice_isolator.py` + egy klip kipróbálva | todo |
| V.2 | Batch futtatás beszélőnként, folytatható | `final/<beszélő>/<útvonal>.wav` | todo |
| V.3 | Mérés: az isolator ne simítsa le az eredeti dinamikát (előtte/utána: zajszint, visszhang, dinamikatartomány, érthetőség) | összehasonlító jelentés, a lecsúszott klipek listája | todo |

### VI. Mastering és telepítés (az eredetivel azonos formátumban)

| # | Mit | Kimenet | Státusz |
|---|---|---|---|
| VI.1 | Hangerő- és időzítés-illesztés az eredeti klipekhez (loudness, hossz, némaság az elején/végén) | `pipeline/mastering.py`, illesztési jelentés | todo |
| VI.2 | Kódolás az eredeti formátumra és az eredeti útvonal-szerkezet tükrözése (mp3/wav, mintavétel, csatornaszám) | `final/` fa, amely bájt-szinten telepíthető a játék `sound/vo/` szerkezetébe | todo |
| VI.3 | Overlay-csomag és telepítés/eltávolítás a játék `tf/custom` könyvtárába (a stock fájlok érintetlenek) | `python -m run.install_dub --install / --remove`, ellenőrző parancs | todo |

### Pilot (Heavy, 10 változatos sor)

| # | Mit | Kimenet | Státusz |
|---|---|---|---|
| P.1 | A 10 sor kiválasztása (különböző hossz, érzelem, kategória) | `state/pilot/lines.tsv` | todo |
| P.2 | A 10 sor végigvitele a II–V fázison | `final/heavy/…` + minden köztes állapot megőrizve | todo |
| P.3 | Automatikus kapuk a Heavy-n (nincs kézi meghallgatás): TTS hossz-arány + Whisper-visszaátírás WER, RVC f0/hossz/energia + beszélői hasonlóság, isolator dinamika/zaj, mastering loudness; küszöb alatti klipek újragenerálása másik seeddel | `state/qa/<beszélő>.tsv` küszöbökkel + összesítő; a 10 pilot sor regressziós teszt | todo |
| P.4 | Skálázás a többi beszélőre (ha a P.3 kapuk a Heavy-n teljesülnek; ezután magától fut, a hibás klipek listájával; a végén egyetlen szúrópróba) | beszélőnkénti `final/` fa | todo |

## Használat

```
python3 -m run.bootstrap --init --discover-game   # adatkönyvtár létrehozása, TF2 felfedezése
python3 -m run.bootstrap --check                  # függőségek ellenőrzése
python3 -m run.bootstrap --download               # hiányzó függőségek letöltése (pinelt hash-sel)
python3 -m mapping.extract_audio [--verify]       # I. fázis
```
