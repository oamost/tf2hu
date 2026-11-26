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
   F5-TTS ~1,4 GB (**8 párhuzamos folyamat**, CPU-kötött; a Drama 3 mellett is elfér), RVC-tanítás ~10–11 GB/folyamat (2 párhuzamos), speaker-sim <1 GB.
3. CPU: 16 mag. A CPU-s munkákat (mastering, kódolás, csendvágás) a GPU-s futtatás mellett, `nice -n 10`-zel és ≤ 4 párhuzamos munkával kell futtatni.
   **Az asztal reagálóképessége számít (owner):** a hosszú háttérfutásokat `nice -n 15`-tel indítjuk, és a CPU-t nem terheljük 100 % fölé: az F5 8 párhuzamos folyamat (a 12 már akasztotta az asztalt; a terhelés 18 volt a 16 magon), a Whisper 3 shard.
4. Több folyamat esetén **ugyanazt a beszélőt/klipet soha nem dolgozhatja két folyamat** (lásd `--speakers`, `--skip-existing`, a beszélők szétosztása); a futtatók (`run/tts_all.sh`, `run/fix_loop.sh`) ezt már így csinálják.
5. A hosszú futásokat `setsid nohup`-pal indítjuk, a monitor külön terminálban fut (`python -m run.tts_status`).

**Állapot (2026-11-26 ~10:00): III szintézis kész, a hibajavító lánc (`run/fix_loop.sh`) a Drama 3 újrapróba 2. körében jár; utána mastering és IV (RVC-konverzió).** Kész elemek: [docs/DONE.md](docs/DONE.md).
- II: mind a 17 RVC-modell kész. III: `tts/<beszélő>/` alatt a magyar Drama 3 klipek (11 668 / 11 669; ENGIN-0483-at a motor nem tudja kimondani).
- Whisper-kapu (hosszfüggő küszöb) állása: **~8200 / 11 668 jó (70 %)**: 6228 eleve jó + 1115 elfogadva (a magyar ASR szerint a generikus Whisper hibája zaj volt) + 155 F5 + ~700 Drama 3 újrapróba; ~3470 még hibás.
- **Javítási szabályok (owner, érvényesek):** (1) belső csend (>=0,5 s) -> determinisztikus vágás (`pipeline/gap_compact.py`, kész: 1351 klip); csendvágott klipre tilos az F5. (2) Kiejtési hiba = magyar szó angolos közelítéssel kimondva egy-két hangban torzítva (`siker` -> `sziker`, `céltábla` -> `széltábla`; a Drama 3 korlátja) -> csak erre F5-TTS;
  a besorolást egy második, magyarra finomhangolt Whisper adja (`run/pron_check.py`, `pipeline/pron_class.py`). (3) Minden más hiba -> Drama 3 újrapróba friss seeddel, legfeljebb 5 körben. Minden újrapróba/F5 után Whisper-ellenőrzés, klipenként a jobb take marad (`run/tts_verify.py`).
- Eredmények: F5 4 seeddel a 960 kiejtési hibás klipből 155-öt javított (16 %); a Drama 3 újrapróba körönként a hibás klipek ~21 %-át javítja. A fennmaradó hibás halmaz: different_words ~1600 (a magyar ASR más szót hall; sok közülük összetett szó szóközzel írva vagy valódi torzítás), asr_disagree ~570, F5 után is hibás kiejtési ~800, lenyelt/extra szó/hurok ~380.
- **Ismert hiányosságok a kapuban (fontos):** (a) a hosszfüggő küszöb átengedi az **egyszavas/háromszavas klipekben az egyetlen torzult szót** (`siker`->`sziker`: CER 0,20 = a határ; 3 szavas mondatban 1 rossz szó: WER 0,33 <= 0,34), tehát valódi kiejtési hibák az `ok` halmazban is vannak;
  a megoldás: a kiejtés-besorolást (`pron_check`, két ASR) a JÓ klipekre is le kell futtatni, és ami torzult szót tartalmaz, az F5-re megy (még nincs megírva). (b) Azonos betűk eltérő szóelválasztással (`ellenőrzőpont`/`ellenőrző pont`) mostantól `ok` (`tts_verify`: metric `nospace`, 288 klip); a meglévő tábla sorait a lánc vége után kell újraértékelni.
- **Futó:** `bash run/fix_loop.sh` (`/tmp/fix_loop.log`): Drama 3 újrapróba-körök a `state/pron_check/<beszélő>.retake.txt` listára (max. 5 kör), majd záró besorolás + F5-menet. **Befejezés után kötelező:** `python -m run.restore_missing --all` (a félbehagyott retake elvitt klipek visszaállítása), a `tts_verify` tábla újraértékelése a `nospace` szabállyal, `gap_compact` az újrapróbázott klipekre (`--redo` még nincs megírva).
- Utána: mastering időillesztés (`pipeline/mastering.py`, +-8 % automatikus, +-15 % határ; a ±15 %-on kívüli klipek `needs_retake`), IV RVC (`rvc_sweep` -> `rvc_batch` -> `rvc_gate`; a hasonlóság beszélői átlagkapu, EER 22,9 %), V isolator ha mérhetően javít, VI `encode_final` -> `run.install_dub` (owner jóváhagyás a telepítés előtt), szúrópróba.
- Futtatók/monitorok: `bash run/tts_all.sh` (szintézis; az újrapróba-kör itt már nem használatos), `bash run/fix_loop.sh`, `python -m run.tts_status` (`ok`/`bad`/medián `wer`), `python -m run.tts_preview --per-speaker 5`, `python -m pipeline.gap_compact --all`, `python -m run.pron_check --all`, `python -m run.restore_missing --all`.
- Minden kód megírva és tesztelve (279 teszt); **valódi GPU-s futás még nem volt** az IV (RVC-konverzió, kapu, sweep), V és VI lépésekkel. RVC-tanítás (múlt): `sh run/rvc_all.sh`, monitor `python -m run.rvc_status`; a checkpointok (`thirdparty/rvc/logs/tf2hu_*`, 80 GB) törölhetők, ha kell a hely.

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

A `kész` sorok a [docs/DONE.md](docs/DONE.md)-ben vannak; itt csak a nyitott (folyamatban / todo) munka szerepel.

### 0. Alap és függőségek: minden sor kész (lásd docs/DONE.md).

### I. TF2 audio extrakció (nyers angol klipek): minden sor kész (lásd docs/DONE.md).

### II. RVC-tanítás beszélőnként (hangidentitás-modell): minden sor kész (lásd docs/DONE.md).

### III. Drama 3 TTS (magyar, érzelemvezérelt, időkényszeres)
| # | Mit | Kimenet | Státusz |
|---|---|---|---|
| III.1 | Drama 3 adapter működésének igazolása az új útvonalakkal (egy sor szintézise) | referencia nélkül és referenciával is igazolva (18,6 GB VRAM 14 CPU-expert réteggel, 2,2x valós idő; 32 réteggel ~10,5 GB, lassabb); a take-lineage rekord a III.5 batch-futtatóval jön | folyamatban |
| III.2 | Referencia-klipek: a sor saját angol klipje + Whisper-átirata (`state/english.tsv`); átirat nélkül/ASR-hurok esetén referencia nélküli TTS | `state/refs/<beszélő>.tsv` (döntés soronként); a prototípus: `agent/notes/pilot_tts_prototype.py`, produkciós verzió: `agent/tasks/iii5-tts-batch.md` | folyamatban |
| III.3 | Érzelem- és előadás-tagek a fordítási TSV `tags` oszlopából a Drama 3 szintaxisra (`drama3_tags` / `drama3_binding`) | hibamentes kérés minden sorra, érvénytelen tagre elutasítás | folyamatban |
| III.4 | Időkényszer: ha a generált klip hosszabb az eredetinél, újragenerálás vagy javaslat rövidebb szövegre, nincs vak nyújtás/zsugorítás | `timing_report.tsv` (eredeti vs. generált hossz, kockázat) Kód kész: `state/timing_report.tsv` (LONG >1,15x, SHORT <0,6x); a ±15 %-on kívüli klipek újrapróbája még nincs megírva. | folyamatban |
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
