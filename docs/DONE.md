# Kész elemek (DONE)

A README feladattáblájából kikerült, `kész` státuszú sorok. **Történeti lista:** az itt említett F5-lánc (`fallback_tts`, `fallback_run`, `repair_all`, `fix_loop` stb.) és a `to_rvc` lánc a 2026-12-08-i takarításban törölve (git előzmények, tag: `pre-cleanup-20261208`). Az aktuális állapot és a nyitott munka: `../README.md` és `../agent/STATE.md`.


### 0. Alap és függőségek

| # | Mit | Kimenet | Státusz |
|---|---|---|---|
| 0.1 | Repó takarítása: QA-kód, markdown és a régi pipeline törlése | 34 fájlos repó; visszaállítási pont: `pre-cleanup-2026-11-24` tag | kész |
| 0.2 | Központi útvonalkezelés, külső adatkönyvtár, TF2 felfedezése Steam-metaadatból | `common/paths.py`; `python3 -m run.bootstrap --init --discover-game` rc=0 | kész |
| 0.3 | Drama 3 GGUF + `audiocpp` letöltése pinelt hash-sel | `thirdparty/drama3-gguf/…`, `thirdparty/audio.cpp-drama3/…`; `bootstrap --check` ok | kész |
| 0.4 | RVC checkout + `rvc_env` telepítése (`run/rvc_env.py`) | `thirdparty/rvc`, `thirdparty/rvc_env`; `bootstrap --check` ok | kész |
| 0.5 | `inworld/voice-isolator` vizsgálata (licenc, futtatás, VRAM, sample rate), deklarálása a bootstrapben | döntési jegyzet a commit üzenetében + a bootstrap `DECLARED_ARTIFACTS` bejegyzése | kész |
| 0.6 | Projekt-venv a függőségekkel (srctools, numpy, …), követelménylista rögzítése | `requirements/base.txt` + `thirdparty/venv` | kész |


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
| II.2 | Egy beszélő tanítása (preprocess, train, index, export) a `run/rvc_step.py` + `run/rvc_train.py` lánccal | `rvc/models/<beszélő>/` (`.pth` + `.index` + proveniencia JSON) | kész |
| II.3 | Sorozatfuttató: összes beszélő sorban, folytatható, 2 beszélő egyszerre (VRAM ~22,7 GB) | `sh run/rvc_all.sh` (`RESUME=1` a folytatáshoz); napló `state/log.txt`, állapot `python -m run.rvc_status`; **lefutott** (2026-11-24 15:22 – 2026-11-25 ~16:40 CET); 17 modell exportálva, mind a 17 beszélőnek van `model.pth` + `index.faiss` + `provenance.txt` | kész |
| II.4 | (megszűnt, owner döntés) Nincs külön modell-ellenőrzés: a modell valódi próbája a magyar TTS-klip konverziója, ezt a IV.3 kapu méri (beszélői hasonlóság, WER, f0, hossz); egy gyenge modellt ott derítünk ki és csak azt a beszélőt tanítjuk újra (a TTS kimenete nem függ az RVC-modelltől) | - | kész |
| II.5 | (megszűnt, owner döntés) Nincs külön kezelés: a Pyro ugyanúgy halad, mint a többi beszélő; a Horseman, Monoculus és a robotok eredetije változatlanul települ (`copy`, `mapping/nonspeech_rules.tsv`) | - | kész |


### III. Drama 3 TTS (magyar, érzelemvezérelt, időkényszeres)

| # | Mit | Kimenet | Státusz |
|---|---|---|---|
| III.5 | Batch-futtató: beszélőnként folytatható generálás, seedek és paraméterek rögzítve, hibás takek megőrzése | `tts/<beszélő>/<útvonal>.wav` + `take_lineage` rekordok Kód kész és fut: `bash run/tts_all.sh` (10 CPU-réteg, 1 folyamat, ellenőrzés + max. 5 újrapróba), monitor: `python -m run.tts_status`, minták: `python -m run.tts_preview`. | kész |
| III.6 | Whisper-érthetőségi kapu (hosszfüggő küszöb, legjobb take marad) | `run/tts_verify.py`, `state/tts_verify/<beszélő>.tsv`; 11 668 klip lefutott: 6167 ok / 5501 bad | kész |
| III.7 | Természetellenes belső csend (>=0,5 s) determinisztikus vágása; a csendvágott klipekre tilos a fallback | `pipeline/gap_compact.py`, sidecar `state/gap_compact/<beszélő>.tsv`; 1351 klip, 1608 s csend ki, a jobb take marad | kész |
| III.8 | Kiejtési hiba (magyar szó angolos közelítéssel) szétválasztása a többi hibától egy magyar Whisperrel; csak ezek mennek F5-re | `run/pron_check.py` + `pipeline/pron_class.py`, `state/pron_check/<beszélő>.{tsv,f5.txt,retake.txt}`; 5440 bad: 1115 zaj, 960 kiejtés, 3365 egyéb | kész |


### Pilot (Heavy, 10 változatos sor)

| # | Mit | Kimenet | Státusz |
|---|---|---|---|
| P.1 | A 10 sor kiválasztása (különböző hossz, érzelem, kategória) | `state/pilot/lines.tsv` (10 Heavy-sor angol átirattal); a Drama 3 pilot-klipek már megvannak: `tts/heavy/**.wav` (32 réteggel generálva) | kész |


### III. Drama 3 TTS (kiegészítés: a README-ből a nyitott sorokból átkerült kész elemek)

| # | Mit | Kimenet | Státusz |
|---|---|---|---|
| III.1 | Drama 3 adapter igazolása (referencia nélkül és referenciával) | `pipeline/drama3_adapter.py`; 10 CPU-réteg ~21 GB, ~0,85× valós idő; a helyben épített audio.cpp hash-e `pins.json`-ból | kész |
| III.2 | Referencia-klipek: a sor saját angol klipje + Whisper-átirata (Drama 3); az F5-höz anyanyelvi Piper-referencia | `state/refs/`, `state/fallback_ref/native_{imre,berta}.{wav,txt}` (`run/make_native_refs.py`) | kész |
| III.3 | Érzelem- és előadás-tagek a Drama 3 szintaxisra; kétszereplős sorok (`<|speaker:N|>`) | `pipeline/{drama3_tags,drama3_binding,two_voice}.py`; mind a 11 669 sor érvényes kérés | kész |
| III.4 | Időkényszer-jelentés (eredeti vs. generált hossz) és a hossz kezelése | `state/timing_report.tsv`; a döntés: ≤ +20 % gyorsítás a masteringben (docs/DECISIONS.md) | kész |
| III.9 | F5-TTS fallback a kiejtési hibákra (anyanyelvi referencia, több seed, klipenként a jobb take) | `run/fallback_run.py`, `pipeline/fallback_tts.py`, `run/native_f5.sh`; 4 seedes menet lefutott | kész |

### R. Reprodukálhatóság

| # | Mit | Kimenet | Státusz |
|---|---|---|---|
| R.1 | Egy kattintásos újraépítés a nulláról: főszkript, az audio.cpp forrásból építése + `pins.json`, Piper-env és anyanyelvi referencia, a javító lánc szkriptje, a teljes letöltés-deklaráció, dokumentáció | `rebuild.sh`, `run/{build_audiocpp.sh,audiocpp_pins.py,piper_env.py,make_native_refs.py,repair_all.sh}`, `docs/{REBUILD,ENVIRONMENT,DECISIONS}.md` (a `check`/`--dry-run` tesztelt; a teljes nulláról-futás nem) | kész |


### 2026-11-27: javítási lánc lezárása, RVC-lánc, dashboard, takarítás

| # | Mit | Kimenet | Státusz |
|---|---|---|---|
| III.10 | Drama 3 újrapróba mind az 5 körben + záró besorolás + F5 pass 9 (80,6 % jó klip) | `state/pause/fix_loop_done`, `round_{4,5}_finished` | kész |
| IV.0 | Hibatűrő RVC-lánc (jelzőfájlok, újrapróbák, felügyelő, beszélőnkénti sweep→konverzió, élő állapot) | `run/to_rvc.sh`, `run/to_rvc_supervisor.sh`, `run/to_rvc_status.py` | kész (fut) |
| IV.4 | Nem-beszéd klipek üres azonosítójának javítása (`row_key`), a kész beszélők pótlása | `run/tts_batch.py`, `pipeline/{rvc_batch,mastering}.py` | kész |
| D.1 | Értékelő dashboard: ASP.NET Core MVC + SQLite, lejátszók (eredeti, Drama 3/F5, RVC, isolator, master, pack), mérőszámok, átiratok, élő állapot; böngészőben (Chromium) tesztelve | `dashboard/`, `review.html`, `review.sh` | kész |
| 0.7 | A repó gyökerének takarítása: `paths.py` → `common/paths.py`, `requirements*.txt` → `requirements/` | 296 teszt zöld | kész |
