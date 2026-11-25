# tf2hu – Team Fortress 2 magyar szinkron

Cél: a TF2 teljes angol hanganyagának jó minőségű, autentikus magyar szinkronja, amely megőrzi az eredeti karakterek
lelkét, hangulatát és dinamikáját (prozódia, időzítés, humor, hangszín).

A repó csak a szerzői kódot és a fordítási korpuszt (`translation/*.tsv`) tartalmazza. Minden letöltött, kinyert, tanított
vagy generált adat a repón kívül van, a `paths.py` által definiált helyen.

## Munkafolytatás (új sessionben ezt kövesd)

A „folytassuk a munkát" kérés jelentése: **először olvasd el az `agent/STATE.md`-t** (pillanatnyi állapot), utána a lenti
feladattáblát. Az `agent/tasks/*.md` a workerek specifikációi, az `agent/reports/*.md` a jelentéseik. A worker eredményét mindig a
saját parancsaddal ellenőrizd újra, mielőtt egy sort `kész`-re állítasz; a STATE.md-t minden lépés után frissítsd.

**Owner döntések (érvényesek):** egyszerre csak egy pipeline-lépéssor fut (nincs párhuzamos lépéssor, csak az adott lépésen belüli
párhuzamosítás, pl. több beszélő RVC-tanítása); nincs kézi meghallgatás, a minőséget automatikus mérések kapuzzák (P.3);
az RVC-fázisban a legjobb minőség a cél (idő nem szempont); az RVC a VRAM-ot ~22–23 GB-ig használja.

**Most fut: II. RVC-tanítás, minden beszélőre (kb. 25–30 óra, indult 2026-11-24 15:22 CET; várható vége 2026-11-25 késő délután–2026-11-26 reggel).**
1. Állapot: `cd /project/tf2hu && watch -n 30 /data/project/tf2hu/thirdparty/venv/bin/python -m run.rvc_status`
   (beszélőnként állapot, epoch, loss, ETA, VRAM, exportált modellek). Nyers napló: `/data/project/tf2hu/state/log.txt`.
2. Él-e: `pgrep -af run.rvc_train` és `nvidia-smi` (~22,7 GB, ~99 % kihasználtság = fut). A folyamat leválasztott (árva, saját folyamatcsoport),
   a session bezárását valószínűleg túléli; **az új session első teendője ennek ellenőrzése.**
3. Ha leállt (újraindítás, OOM, kill): `RESUME=1 setsid nohup sh run/rvc_all.sh > /tmp/rvc_all.log 2>&1 &` – `--fresh`/`--force` nélkül:
   a kész beszélőket kihagyja (dataset hash + súly egyezés), a megszakítottat az RVC az utolsó (20 epochonkénti) checkpointtól
   folytatja (a folytatás **még nincs kipróbálva**, ellenőrizd: az epoch ne 0-ról induljon). Nulláról: `sh run/rvc_all.sh` (mindent újratanít!).
4. Kész modell: `/data/project/tf2hu/rvc/models/<beszélő>/{model.pth,index.faiss,provenance.txt}`; munkafájlok és checkpointok:
   `thirdparty/rvc/logs/tf2hu_<beszélő>/` (a kész modell után törölhetők).
5. Beállítások és okuk: `--target-steps 15000` (epoch = lépéscél / lépés per epoch, 40..500; a 30 epoch túl kevés lenne, mert a lépésszám számít),
   batch 10 + `--cache-gpu 1` + `--workers 2` ≈ 22,7 GB; batch 12 két jobbal OOM. Az RVC-tanítás ~8 GB/job batch 8-cal, ~10–11 GB batch 10 + cache-sel.
6. A tanítás vége után a következő lépések sorban: III (II.4 és II.5 megszűnt) (Drama 3 batch: `agent/tasks/iii5-tts-batch.md`), IV, V (`agent/tasks/v1-voice-isolator.md`), VI.
   A III–V specek megírva, de **még nem indultak el**, mert a GPU-t az RVC foglalja.

## Adatelrendezés (`/data/project/tf2hu`, felülírható: `TF2HU_DATA`)

| Könyvtár | Tartalom |
|---|---|
| `thirdparty/` | letöltött eszközök, modellek, venv-ek, cache-ek (`thirdparty/tmp` = TMPDIR) |
| `input/` | I. fázis: nyers angol hangklipek, bájtra azonos a VPK-val |
| `rvc/dataset/`, `rvc/models/` | II. fázis: beszélőnkénti tanítóadat és betanított RVC-modellek |
| `tts/` | III. fázis: nyers magyar Drama 3 klipek beszélőnként |
| `converted/` | IV. fázis: RVC-vel konvertált magyar klipek beszélőnként |
| `final/` | V–VI. fázis: isolatorral javított, masterelt, telepíthető klipek |
| `state/` | gépi állapot, `log.txt`, `lines.tsv` (per-sor tábla), `english.tsv` (angol Whisper-átirat), `pilot/lines.tsv` (P.1), `rvc_dataset.json` |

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
| I.5 | Nem-beszéd hangok (kiáltás, nevetés, nyögés, Pyro-mormolás, robotok, sfx) szétválasztása, és szabály: változatlan átvétel / csak RVC / TTS | `category` + `rule` oszlop az `I.3` táblában + `mapping/nonspeech_rules.tsv` szabályfájl (hangzáró regex, sfx, robot, `path_glob_untranslated`); `unknown` = 0 (speech 11669, nonspeech 1059: 913 rvc_only, 146 copy; a hhh, monoculus, bot_worker és sfx klipek mind `copy`: nekik nincs RVC-modell, owner döntés). A fordítás nélküli sorok Whisper-átirata (`state/english.tsv`) alapján mind hangadás | kész |
| I.6 | Angol átirat minden beszédklipről (a játékban nincs VO-felirat; a Drama 3 referenciához és az ellenőrzéshez kell) | `state/english.tsv` (path, english, duration_sec; 11 835 klip); `rvc_env/bin/python -m mapping.asr_english` (Whisper large-v3, ~16 perc, 8–11 GB VRAM, folytatható) | kész |

### II. RVC-tanítás beszélőnként (hangidentitás-modell)

| # | Mit | Kimenet | Státusz |
|---|---|---|---|
| II.1 | Tanítóadat-készítés beszélőnként: csak szavakat tartalmazó, tiszta klipek, 48 kHz mono s16 szeletek, szivárgásmentes train/val szétválasztás | `rvc/dataset/<beszélő>/{train,val}/` + `index.tsv`; `python -m mapping.rvc_dataset [--check]`, 17 beszélő, 11358 klip, 502,5 perc | kész |
| II.2 | Egy beszélő tanítása (preprocess, train, index, export) a `run/rvc_step.py` + `run/rvc_train.py` lánccal | `rvc/models/<beszélő>/` (`.pth` + `.index` + proveniencia JSON) | folyamatban |
| II.3 | Sorozatfuttató: összes beszélő sorban, folytatható, 2 beszélő egyszerre (VRAM ~22,7 GB) | `sh run/rvc_all.sh` (`RESUME=1` a folytatáshoz); napló `state/log.txt`, állapot `python -m run.rvc_status`; **fut** (indult 2026-11-24 15:22 CET, ~25–30 óra) | folyamatban |
| II.4 | (megszűnt, owner döntés) Nincs külön modell-ellenőrzés: a modell valódi próbája a magyar TTS-klip konverziója, ezt a IV.3 kapu méri (beszélői hasonlóság, WER, f0, hossz); egy gyenge modellt ott derítünk ki és csak azt a beszélőt tanítjuk újra (a TTS kimenete nem függ az RVC-modelltől) | - | kész |
| II.5 | (megszűnt, owner döntés) Nincs külön kezelés: a Pyro ugyanúgy halad, mint a többi beszélő; a Horseman, Monoculus és a robotok eredetije változatlanul települ (`copy`, `mapping/nonspeech_rules.tsv`) | - | kész |

### III. Drama 3 TTS (magyar, érzelemvezérelt, időkényszeres)

| # | Mit | Kimenet | Státusz |
|---|---|---|---|
| III.1 | Drama 3 adapter működésének igazolása az új útvonalakkal (egy sor szintézise) | referencia nélkül és referenciával is igazolva (18,6 GB VRAM 14 CPU-expert réteggel, 2,2x valós idő; 32 réteggel ~10,5 GB, lassabb); a take-lineage rekord a III.5 batch-futtatóval jön | folyamatban |
| III.2 | Referencia-klipek: a sor saját angol klipje + Whisper-átirata (`state/english.tsv`); átirat nélkül/ASR-hurok esetén referencia nélküli TTS | `state/refs/<beszélő>.tsv` (döntés soronként); a prototípus: `agent/notes/pilot_tts_prototype.py`, produkciós verzió: `agent/tasks/iii5-tts-batch.md` | folyamatban |
| III.3 | Érzelem- és előadás-tagek a fordítási TSV `tags` oszlopából a Drama 3 szintaxisra (`drama3_tags` / `drama3_binding`) | hibamentes kérés minden sorra, érvénytelen tagre elutasítás | folyamatban |
| III.4 | Időkényszer: ha a generált klip hosszabb az eredetinél, újragenerálás vagy javaslat rövidebb szövegre, nincs vak nyújtás/zsugorítás | `timing_report.tsv` (eredeti vs. generált hossz, kockázat) | todo |
| III.5 | Batch-futtató: beszélőnként folytatható generálás, seedek és paraméterek rögzítve, hibás takek megőrzése | `tts/<beszélő>/<útvonal>.wav` + `take_lineage` rekordok | todo |

### IV. RVC utófeldolgozás (a magyar TTS ráhúzása a beszélő modelljére)

| # | Mit | Kimenet | Státusz |
|---|---|---|---|
| IV.1 | `pipeline/rvc_convert.py` működésének igazolása az új útvonalakkal (egy klip konverziója) | egy WAV `converted/<beszélő>/` alatt + metrikák | folyamatban |
| IV.2 | Batch-konverzió beszélőnként a beszélő saját modelljével, rögzített seed | `converted/<beszélő>/<útvonal>.wav` | todo |
| IV.3 | Automatikus minőségkapu a konvertált klipeken: beszélői hasonlóság (speaker embedding) a beszélő valódi klipjeihez, Whisper-WER a magyar szöveghez, f0-kontúr, hossz, energia a TTS és a konvertált klip között | `state/rvc_prosody/<beszélő>.tsv` küszöbökkel (a küszöböket a valódi klip–klip hasonlóságból kalibráljuk), a küszöb alatti klipek listája; beszélőnként gyenge modell -> újratanítás | todo |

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
| P.1 | A 10 sor kiválasztása (különböző hossz, érzelem, kategória) | `state/pilot/lines.tsv` (10 Heavy-sor angol átirattal); a Drama 3 pilot-klipek már megvannak: `tts/heavy/**.wav` (32 réteggel generálva) | kész |
| P.2 | A 10 sor végigvitele a II–V fázison | `final/heavy/…` + minden köztes állapot megőrizve | todo |
| P.3 | Automatikus kapuk a Heavy-n (nincs kézi meghallgatás): TTS hossz-arány + Whisper-visszaátírás WER, RVC f0/hossz/energia + beszélői hasonlóság, isolator dinamika/zaj, mastering loudness; küszöb alatti klipek újragenerálása másik seeddel | `state/qa/<beszélő>.tsv` küszöbökkel + összesítő; a 10 pilot sor regressziós teszt | todo |
| P.4 | Skálázás a többi beszélőre (ha a P.3 kapuk a Heavy-n teljesülnek; ezután magától fut, a hibás klipek listájával; a végén egyetlen szúrópróba) | beszélőnkénti `final/` fa | todo |

## Használat

```
python3 -m run.bootstrap --init --discover-game   # adatkönyvtár létrehozása, TF2 felfedezése
python3 -m run.bootstrap --check                  # függőségek ellenőrzése
python3 -m run.bootstrap --download               # hiányzó függőségek letöltése (pinelt hash-sel)
python3 -m mapping.extract_audio [--verify]       # I. fázis
python3 -m run.rvc_status                         # RVC-tanítás állapota (egy képernyő; `watch -n 30` ajánlott)
sh run/rvc_all.sh                                 # minden beszélő RVC-tanítása (RESUME=1: folytatás); detach: setsid nohup ... &
rvc_env/bin/python -m mapping.asr_english         # angol Whisper-átirat (state/english.tsv), folytatható
python -m mapping.rvc_dataset [--check]           # II.1 tanítóadat
python -m mapping.lines [--check]                 # per-sor tábla (I.3-I.5)
```
