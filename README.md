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

## Futtatási szabályok (kötelezőek minden GPU/CPU-s feladatra)

1. **A hardvert mindig ki kell használni.** Minden GPU-s lépés előtt `nvidia-smi`: a VRAM-ot ~22–23 GB-ig, a GPU-kihasználtságot ~100 %-ig kell tölteni. Ha egy folyamat kevesebbet használ (pl. 8 GB a 23,5-ből), **több párhuzamos folyamatot** kell indítani
   (beszélő- vagy klip-szeletek szerint), nem egyet. Egy folyamat által elérhető kihasználtság nem elég érv.
2. A mért VRAM-igények (24 GB-os kártya, ~23,5 GB használható): Drama 3 `cpu_expert_layers=10` ~21 GB (egyedül fut; 8 réteg OOM-ra futott, két folyamat nem fér el), Whisper large-v3 ~8,4 GB batch 16 / ~5,6 GB batch 8 (**3 párhuzamos folyamat**, batch 8),
   F5-TTS ~1,4 GB (**6 párhuzamos folyamat**, vagy a Drama 3 mellett is elfér), RVC-tanítás ~10–11 GB/folyamat (2 párhuzamos), speaker-sim <1 GB.
3. CPU: 16 mag. A CPU-s munkákat (mastering, kódolás, csendvágás) a GPU-s futtatás mellett, `nice -n 10`-zel és ≤ 4 párhuzamos munkával kell futtatni.
4. Több folyamat esetén **ugyanazt a beszélőt/klipet soha nem dolgozhatja két folyamat** (lásd `--speakers`, `--skip-existing`, a beszélők szétosztása); a futtatók (`run/tts_all.sh`, `run/fix_loop.sh`) ezt már így csinálják.
5. A hosszú futásokat `setsid nohup`-pal indítjuk, a monitor külön terminálban fut (`python -m run.tts_status`).

**Állapot (2026-11-26 ~03:30): III szintézis kész (11 668 / 11 669 klip); a hibás klipek javítása (`run/fix_loop.sh`) indul, utána IV (RVC-konverzió).**
- II: mind a 17 RVC-modell exportálva (`rvc/models/<beszélő>/`). III: `tts/<beszélő>/` alatt a magyar Drama 3 klipek (1 sort a motor nem tud kimondani: ENGIN-0483).
- Whisper-kapu (hosszfüggő küszöb, `run/tts_verify.py`): **6228 ok / 5440 bad**. A `bad` okai: kiejtési hiba, hallucináció/lenyelt/extra szó, helyesírási mérőzaj, belső csend.
- **Javítási szabályok (owner, érvényesek):** (1) *belső csend (>=0,5 s)* -> determinisztikus vágás (`pipeline/gap_compact.py`, kész: 1351 klip, 1608 s csend; az Whisper-ítéletet alig javítja, az időtartamot igen); a csendvágott klipekre **tilos az F5**.
  (2) *kiejtési hiba* = magyar szó angolos közelítéssel kimondva egy-két hangban eltorzítva (`siker` -> `sziker`, `céltábla` -> `széltábla`; a Drama 3 korlátja) -> **csak ezekre F5-TTS**. A besorolást egy második, magyarra finomhangolt Whisper adja (`run/pron_check.py`,
  `thirdparty/whisper-large-v3-hu`): ha ez elfogadja a klipet, a generikus Whisper hibája zaj volt (elfogadva); ha mindkettő megbukik és torzult szót hallanak (`pipeline/pron_class.py`), az F5-re megy; (3) *minden más hiba* (hallucináció, hurok, lenyelt/extra szó, két ASR nem ért egyet, más szó) -> normál **Drama 3 újrapróba friss seeddel, legfeljebb 5 körben**.
  A besorolás eredménye (5440 bad): **1115 elfogadva (zaj)**, **960 kiejtési hiba -> F5**, **3365 más hiba -> Drama 3 újrapróba** (ebből different_words 2033, asr_disagree 693, swallowed 256, extra 183, gap_clip 95, loop 62). A listák: `state/pron_check/<beszélő>.{f5,retake}.txt`.
- F5-TTS fallback (`run/fallback_run.py`, `pipeline/fallback_tts.py`, env `thirdparty/alt_tts_env`, checkpoint `Maxdorger/f5-tts-hungarian`): 20 klipes smoke: 3 ok, 1 javult, 11 esetben a Drama 3-take maradt (az F5 rosszabb), ~1,2 s/klip, 1,4 GB VRAM => ezért több seeddel (4 menet) futtatjuk, a verifier a jobb take-et tartja meg.
- **Következő lépés: `bash run/fix_loop.sh`** (`SKIP_PRON=1`, mert a besorolás kész): F5 4 seeddel (6 párhuzamos folyamat) + Whisper-ellenőrzés (3 shard), majd Drama 3 újrapróba-körök a `retake` listára, végül záró besorolás + egy F5-menet.
  A csendvágott klipek az újrapróbák után újra csendet kaphatnak: a mastering előtt `gap_compact`-ot újra kell futtatni az újrapróbázott klipekre (a sidecar azonosító szerint kihagyja őket, ehhez `--redo` kell: még nincs megírva).
- Utána: mastering időillesztés (`pipeline/mastering.py`, +-8 % automatikus, +-15 % határ), IV RVC (`rvc_sweep` -> `rvc_batch` -> `rvc_gate`; a hasonlóság beszélői átlagkapu, EER 22,9 %), V isolator ha mérhetően javít, VI `encode_final` -> `run.install_dub` (owner jóváhagyás a telepítés előtt), szúrópróba.
- Futtatók/monitorok: `bash run/tts_all.sh` (szintézis+ellenőrzés; az újrapróba-kör itt már nem használatos), `bash run/fix_loop.sh`, `python -m run.tts_status` (a `wer` oszlop a medián), `python -m run.tts_preview --per-speaker 5`, `python -m pipeline.gap_compact --all`, `python -m run.pron_check --all`.
- Minden kód megírva és tesztelve (277 teszt): `pipeline/{rvc_batch,speaker_sim,rvc_gate,rvc_sweep,voice_isolator,mastering,encode_final,gap_compact,pron_class,fallback_tts}.py`, `run/{install_dub,fallback_run,pron_check,fix_loop.sh}`; **valódi GPU-s futás még nem volt** az IV, V, VI lépésekkel.
- RVC-tanítás (múlt): `sh run/rvc_all.sh`, monitor `python -m run.rvc_status`; a checkpointok (`thirdparty/rvc/logs/tf2hu_*`, 80 GB) törölhetők, ha kell a hely.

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
| II.2 | Egy beszélő tanítása (preprocess, train, index, export) a `run/rvc_step.py` + `run/rvc_train.py` lánccal | `rvc/models/<beszélő>/` (`.pth` + `.index` + proveniencia JSON) | kész |
| II.3 | Sorozatfuttató: összes beszélő sorban, folytatható, 2 beszélő egyszerre (VRAM ~22,7 GB) | `sh run/rvc_all.sh` (`RESUME=1` a folytatáshoz); napló `state/log.txt`, állapot `python -m run.rvc_status`; **lefutott** (2026-11-24 15:22 – 2026-11-25 ~16:40 CET); 17 modell exportálva, mind a 17 beszélőnek van `model.pth` + `index.faiss` + `provenance.txt` | kész |
| II.4 | (megszűnt, owner döntés) Nincs külön modell-ellenőrzés: a modell valódi próbája a magyar TTS-klip konverziója, ezt a IV.3 kapu méri (beszélői hasonlóság, WER, f0, hossz); egy gyenge modellt ott derítünk ki és csak azt a beszélőt tanítjuk újra (a TTS kimenete nem függ az RVC-modelltől) | - | kész |
| II.5 | (megszűnt, owner döntés) Nincs külön kezelés: a Pyro ugyanúgy halad, mint a többi beszélő; a Horseman, Monoculus és a robotok eredetije változatlanul települ (`copy`, `mapping/nonspeech_rules.tsv`) | - | kész |

### III. Drama 3 TTS (magyar, érzelemvezérelt, időkényszeres)

| # | Mit | Kimenet | Státusz |
|---|---|---|---|
| III.1 | Drama 3 adapter működésének igazolása az új útvonalakkal (egy sor szintézise) | referencia nélkül és referenciával is igazolva (18,6 GB VRAM 14 CPU-expert réteggel, 2,2x valós idő; 32 réteggel ~10,5 GB, lassabb); a take-lineage rekord a III.5 batch-futtatóval jön | folyamatban |
| III.2 | Referencia-klipek: a sor saját angol klipje + Whisper-átirata (`state/english.tsv`); átirat nélkül/ASR-hurok esetén referencia nélküli TTS | `state/refs/<beszélő>.tsv` (döntés soronként); a prototípus: `agent/notes/pilot_tts_prototype.py`, produkciós verzió: `agent/tasks/iii5-tts-batch.md` | folyamatban |
| III.3 | Érzelem- és előadás-tagek a fordítási TSV `tags` oszlopából a Drama 3 szintaxisra (`drama3_tags` / `drama3_binding`) | hibamentes kérés minden sorra, érvénytelen tagre elutasítás | folyamatban |
| III.4 | Időkényszer: ha a generált klip hosszabb az eredetinél, újragenerálás vagy javaslat rövidebb szövegre, nincs vak nyújtás/zsugorítás | `timing_report.tsv` (eredeti vs. generált hossz, kockázat) Kód kész: `state/timing_report.tsv` (LONG >1,15x, SHORT <0,6x); a ±15 %-on kívüli klipek újrapróbája még nincs megírva. | folyamatban |
| III.5 | Batch-futtató: beszélőnként folytatható generálás, seedek és paraméterek rögzítve, hibás takek megőrzése | `tts/<beszélő>/<útvonal>.wav` + `take_lineage` rekordok Kód kész és fut: `bash run/tts_all.sh` (10 CPU-réteg, 1 folyamat, ellenőrzés + max. 5 újrapróba), monitor: `python -m run.tts_status`, minták: `python -m run.tts_preview`. | kész |
| III.6 | Whisper-érthetőségi kapu (hosszfüggő küszöb, legjobb take marad) | `run/tts_verify.py`, `state/tts_verify/<beszélő>.tsv`; 11 668 klip lefutott: 6167 ok / 5501 bad | kész |
| III.7 | Természetellenes belső csend (>=0,5 s) determinisztikus vágása; a csendvágott klipekre tilos a fallback | `pipeline/gap_compact.py`, sidecar `state/gap_compact/<beszélő>.tsv`; 1351 klip, 1608 s csend ki, a jobb take marad | kész |
| III.8 | Kiejtési hiba (magyar szó angolos közelítéssel) szétválasztása a többi hibától egy magyar Whisperrel; csak ezek mennek F5-re | `run/pron_check.py` + `pipeline/pron_class.py`, `state/pron_check/<beszélő>.{tsv,f5.txt,retake.txt}`; 5440 bad: 1115 zaj, 960 kiejtés, 3365 egyéb | kész |
| III.9 | F5-TTS fallback a kiejtési hibákra (célhossz = eredeti hossz, több seed, klipenként a jobb take) | `run/fallback_run.py`, `pipeline/fallback_tts.py`; smoke kész, a teljes futás a `run/fix_loop.sh`-ban | folyamatban |
| III.10 | Drama 3 újrapróba (friss seed, max. 5 kör) a nem kiejtési, nem csendes hibákra | `run/fix_loop.sh` 3. lépés, `state/pron_check/<beszélő>.retake.txt` | folyamatban |

### IV. RVC utófeldolgozás (a magyar TTS ráhúzása a beszélő modelljére)

| # | Mit | Kimenet | Státusz |
|---|---|---|---|
| IV.1 | `pipeline/rvc_convert.py` működésének igazolása az új útvonalakkal (egy klip konverziója) | egy WAV `converted/<beszélő>/` alatt + metrikák Kód: `pipeline/rvc_batch.py` (valódi GPU-futás még nem volt). | folyamatban |
| IV.2 | Batch-konverzió beszélőnként a beszélő saját modelljével, rögzített seed | `converted/<beszélő>/<útvonal>.wav` Kód: `pipeline/rvc_batch.py`. | folyamatban |
| IV.3 | Automatikus minőségkapu a konvertált klipeken: beszélői hasonlóság (speaker embedding) a beszélő valódi klipjeihez, Whisper-WER a magyar szöveghez, f0-kontúr, hossz, energia a TTS és a konvertált klip között | `state/rvc_prosody/<beszélő>.tsv` küszöbökkel (a küszöböket a valódi klip–klip hasonlóságból kalibráljuk), a küszöb alatti klipek listája; beszélőnként gyenge modell -> újratanítás Kód: `pipeline/speaker_sim.py` (kalibrálva, EER 22,9 % => beszélői átlagkapu), `pipeline/rvc_gate.py`/`rvc_sweep.py` készül. | folyamatban |

### V. Voice isolator utókezelés (visszhang, zaj, darabos hang)

| # | Mit | Kimenet | Státusz |
|---|---|---|---|
| V.1 | A `inworld/voice-isolator` integrálása adapterként (bemenet: `converted/`, kimenet: `final/`) | `pipeline/voice_isolator.py` + egy klip kipróbálva Kód kész: `pipeline/voice_isolator.py` + `isolator_env` (CPU-n kipróbálva; tiszta TTS-en szinte semmit nem távolít el, a hasznát az RVC-kimeneten kell mérni). | folyamatban |
| V.2 | Batch futtatás beszélőnként, folytatható | `final/<beszélő>/<útvonal>.wav` | todo |
| V.3 | Mérés: az isolator ne simítsa le az eredeti dinamikát (előtte/utána: zajszint, visszhang, dinamikatartomány, érthetőség) | összehasonlító jelentés, a lecsúszott klipek listája | todo |

### VI. Mastering és telepítés (az eredetivel azonos formátumban)

| # | Mit | Kimenet | Státusz |
|---|---|---|---|
| VI.1 | Hangerő- és időzítés-illesztés az eredeti klipekhez (loudness, hossz, némaság az elején/végén) | `pipeline/mastering.py`, illesztési jelentés Kód kész: `pipeline/mastering.py` (±8 %/±15 % illesztés rubberband R3-mal, LUFS-gain); pilot: 4/6 klip `needs_retake`. | folyamatban |
| VI.2 | Kódolás az eredeti formátumra és az eredeti útvonal-szerkezet tükrözése (mp3/wav, mintavétel, csatornaszám) | `final/` fa, amely bájt-szinten telepíthető a játék `sound/vo/` szerkezetébe Kód kész: `pipeline/encode_final.py` (eredeti formátumra kódol, a copy sorok byte-azonosak). | folyamatban |
| VI.3 | Overlay-csomag és telepítés/eltávolítás a játék `tf/custom` könyvtárába (a stock fájlok érintetlenek) | `python -m run.install_dub --install / --remove`, ellenőrző parancs Kód kész: `python -m run.install_dub --install|--remove|--status` (a valós játékmappára csak `--status` és `--dry-run` futott). | folyamatban |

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
