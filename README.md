# tf2hu – Team Fortress 2 magyar szinkron

Cél: a TF2 teljes angol hanganyagának jó minőségű, autentikus magyar szinkronja, amely megőrzi az eredeti karakterek lelkét, hangulatát és dinamikáját
(prozódia, időzítés, humor, hangszín).

## Folyamatábra (az extrakciótól a telepítésig)

![A teljes pipeline az extrakciótól a telepítésig](docs/img/pipeline.png)

Az ábra a review-v2 korszakot mutatja (a v3-at a [docs/PIPELINE-V3.md](docs/PIPELINE-V3.md) írja le). Jelmagyarázat: zöld = kész, sárga = fut, szürke = hátra (a kép forrása: [`docs/pipeline.mmd`](docs/pipeline.mmd), Mermaid; újrarenderelése Playwrighttal PNG-be, ld. `docs/ENVIRONMENT.md`).

A repó csak a szerzői kódot, a fordítási korpuszt (`translation/*.tsv`) és a szabályokat tartalmazza. Minden letöltött, kinyert, tanított vagy generált adat a repón
kívül van (`common/paths.py`, `TF2HU_DATA`, alapértelmezés `/data/project/tf2hu`).

**A repó gyökere** csak belépési pontokat tartalmaz: `README.md`, `AGENTS.md`, `rebuild.sh` (újraépítés), `review.sh` + `review.html` (értékelő dashboard), `v3.sh` (a v3-as generálás: `start|pause|resume|status`), `gpu.sh` (a régi, leváltott review-v2 GPU-sor);
a kód a `common/`, `mapping/`, `pipeline/`, `run/`, `dashboard/`, `tests/` alatt, a függőséglisták a `requirements/` alatt vannak.

**Dokumentáció:** [docs/PIPELINE-V3.md](docs/PIPELINE-V3.md) (a jelenlegi pipeline lépésről lépésre, közérthetően) · [docs/REBUILD.md](docs/REBUILD.md) (újraépítés a nulláról) · [docs/ENVIRONMENT.md](docs/ENVIRONMENT.md) (verziók, modellek, fájlhelyek, az audio.cpp build) ·
[docs/DECISIONS.md](docs/DECISIONS.md) (owner döntések és mérési tanulságok) · [docs/DONE.md](docs/DONE.md) (kész feladatok) · `agent/STATE.md` (pillanatnyi munkaállapot).

## Aktuális állapot (2026-12-08 este): pipeline v3, tiszta lap, indításra kész

Az owner döntése (2026-12-08): **minden magyar hangot újragenerálunk** a Drama 3 V2-vel, a már elkészült hang eldobható. **Soronként 15 take** készül, és mind végigmegy a teljes láncon (RVC → izolátor → mastering → mérés):
**K–O** a mostani szöveggel, szócsere nélkül (öt eredeti take, új seedek — így a sima szövegnek is megvan az esélye, hogy egy seed jól mondja a szót), **A–E** szintén az eredeti szöveggel, **F–J** ugyanaz a sor a kiejtés miatt lecserélt szavakkal (ahol nincs csere, ott a tíz A–J take szövege azonos, csak a seed más); **D és I** a sor első, **E és J** a második alternatív érzelem-tag készletét viszi (`mapping/emotion_alts.tsv`, ugyanazok a szavak). A dashboardon a K–O az első öt („Eredeti 1-5"). **Nincs pilot és nincs külön tesztfutás**, minden élesben megy, a kész kötegek azonnal megjelennek a dashboardon, és az owner már generálás közben hallgathat.
Lépésről lépésre: **[docs/PIPELINE-V3.md](docs/PIPELINE-V3.md)**; terv: `docs/superpowers/specs/2026-12-08-pipeline-v3-clean-slate-design.md`.

**Nincs automatikus indulás.** A generálás csak a `./v3.sh start` parancsra indul, amit az agent **kizárólag az owner utasítására** ad ki (`--stop-qwen`, ha a helyi Qwen-t is le kell állítani). `./v3.sh pause` azonnal leállít mindent a GPU-munkával együtt, a következő `start` onnan folytatja.
Élesítés (`state/v3/ARMED`) nélkül a háttérfolyamat azonnal kilép; foglalt GPU (pl. fut a játék) vagy futó Qwen esetén a `start` nem vár, hanem visszautasít és kiírja az okát. Figyelő-automatizmus nincs: az állapotot a `./v3.sh status` mutatja.

| Szakasz | Állapot |
|---|---|
| Fordítás + érzelem-tagek (11 181 beszédsor); a tagek az angol eredeti mért hangerejéhez/aktivációjához igazítva (halk angol → nincs `[shouting]`, pl. a Sniper fenyegetései `[calm]`; hangos angol + lapos magyar → `[shouting]`) | **kész** |
| Kiejtési szótár mind a 8375 szóra (`mapping/pron_dictionary.tsv`: verdikt + bizonyíték) | **kész** |
| Kézzel, mondatban ellenőrzött, természetes szócserék (`mapping/pron_swaps.tsv`, 72 csere, 889 sor; kivétel-oszlop, névelő-egyeztetés) | **kész** |
| A v3 kód: tervező, köteglánc, TTS (15 take/sor), kapu (Whisper + szó szerinti CTC-hallgató), csere-tanulás, RVC, izolátor, mastering, rangsor, dashboard (K–O eredeti elöl, A–J), indító | **kész, tesztelt (543 teszt), GPU-n még nem futott** |
| Generálás három fázisban: 1. normál beszéd (fix ábécé-sorrend), 2. a saját szövegű MvM robot-sorok (15 take, Drama 3, kapu), 3. az owner által elfogadott normál take-ekből származtatott MvM sorok (robot-RVC + izolátor + mastering); a köteg-számokat a `./v3.sh status` mutatja | **indításra vár** (az owner szavára) |
| Owner meghallgatás a dashboardon, véglegesítés, kódolás, telepítés | a generálás közben/után; telepítés csak jóváhagyással |

**Becslés:** 128 850 take (8 590 sor × 15) × ~3,3 mp ≈ **~118 óra (~5 nap)** folyamatos GPU, ~150 GB helyett **kb. 225 GB** lemez (a take-szám 1,5-szerese); meghallgatandó: ~90–115 óra generált hang, reálisan **25–50 óra** átnézés (a gépi rangsor legjobbja + 2–3 változat soronként).

**Modellek:** Drama 3 GGUF **V2** (`Jmica/Drama-3-GGUF` @060acc8), audio.cpp **v0.9.7** (`b913f2e`), RVC `81eed5e`, Whisper large-v3 (kapu), `jonatasgrosman/wav2vec2-large-xlsr-53-hungarian` (szó szerinti hallgató, nyelvi modell nélkül, `run/ctc_literal.py`), Inworld izolátor, Rubber Band 4.0.0. Mérési tanulságok: [docs/RESEARCH-2026-12.md](docs/RESEARCH-2026-12.md).

**A kiejtés mérésének két csapdája** (a szótár és a cserék ezek figyelembevételével készültek):
1. a Whisper nyelvi modellje „kijavítja" a rosszul kimondott szót (a Drama 3 „nier"-t mond, a Whisper „nyer"-t ír), ezért mellette egy nyelvi modell nélküli hallgató is dönt;
2. a magyar kiejtés és helyesírás eltér (`tolja` = „tojja", `védjétek` = „végyétek"): az összevetés hangtani alakon történik (`common/hu_phon.py`), különben a helyes take is hibásnak tűnne.

**A hivatalos angol szöveg forrása:** az `state/english.tsv` egy **Whisper-átirat, és hibázik**; a játék valódi szövege a `scripts/game_sounds_vo_phonemes.txt`-ből jön (`run/tf2_phonemes.py` → `state/tf2_phonemes_en.tsv`, a beszédsorok ~43 %-a). A hangklónozás hivatkozó szövege ott, ahol van, a hivatalos angol (3071 sor).

**Hangerő (szabály a végső buildre):** minden dubolt klip integrált hangerejének (ebur128 LUFS) az angol eredetivel kell egyeznie (tiszta gain, ±24 dB clamp, `alimiter`, −1 dBTP true-peak plafon); a mastering beszélőnként rögzített hangszín-EQ-val dolgozik. A keep-original (angol) klipek byte-azonosak.

## Egy kattintásos újraépítés (friss gép, frissen klónozott repó)

```bash
./rebuild.sh --list        # a lépések és a becsült idők
./rebuild.sh --dry-run     # kiírja a parancsokat, nem futtat semmit
./rebuild.sh               # prerequisite-ellenőrzés -> környezetek -> audio.cpp build -> letöltések -> adatok -> RVC-tanítás -> TTS -> javítás
./rebuild.sh --through package            # tovább: RVC-konverzió, mastering, kódolás
./rebuild.sh --install --yes              # a játékmappába is telepít (csak kifejezett kérésre)
```

Folytatható és idempotens. **Őszintén:** a `check`, a `--list` és a `--dry-run` tesztelt, de a teljes újraépítés nulláról még nem futott végig; az eredmények GPU-s számítások miatt nem bitre azonosak.
A `rebuild.sh` a review v2 előtti láncot írja le (egy modell/beszélő, nincs külön robotmodell); a mostani generálást a `./v3.sh` és a [docs/PIPELINE-V3.md](docs/PIPELINE-V3.md) írja le. Részletek: [docs/REBUILD.md](docs/REBUILD.md).

## Pipeline

```
I. extrakció → II. RVC-tanítás (26 modell: ember + robot) → szöveg: fordítás + tagek + kiejtési szótár + szócserék
   → v3 1–2. fázis: Drama 3 (15 take: K–O eredeti szöveg, A–E eredeti szó, F–J cserés szöveg) → kapu (Whisper + CTC, csere-tanulás)
   → IV. RVC → V. izolátor → VI. mastering → rangsor → dashboard (owner választ)
   → v3 3. fázis (az owner normál meghallgatása után): elfogadott normál take → robot-RVC → izolátor → mastering az MvM klipre
   → (kódolás → telepítés, owner jóváhagyással)
```

Részletesen, számozott lépésekben: [docs/PIPELINE-V3.md](docs/PIPELINE-V3.md). Hibavédelem: minden lépés jelzőfájlokkal folytatható; ha a motor nem ad hangot vagy 3 köteg egymás után hibás, a futás megáll és kiírja az okát;
kevés lemezhelynél megáll; a már kész hangot soha nem törli; a „tiszta lap" (régi hang törlése) csak egyszer, az első indításkor fut, és visszautasít, ha már van kész v3-as köteg.
A Horseman, Monoculus, robot-sfx és az owner által angolnak hagyott klipek változatlanul települnek; a lecserélt VO a hivatalos szervereken is működik (`tf/custom`).

## Futtatási szabályok (kötelezőek minden GPU/CPU-s feladatra)

1. **Egy GPU-s lépés egyszerre** (egy 24 GB-os kártya, ~23,5 GB használható). A generálás **csak az owner utasítására** indul (`./v3.sh start`), és visszautasít, ha a GPU-t más használja (játék, Qwen); a Qwen-t csak az owner engedélyével (`--stop-qwen`) állítja le.
2. Mért VRAM-igények: Drama 3 `cpu_expert_layers=14` (a BF16 embed/fej profil alapértéke, `pipeline/drama3_adapter.py`), mért ~20,5–21 GB (**egyedül** fut), Whisper large-v3 ~5,6 GB batch 8 (3 shard), RVC-tanítás ~10–11 GB/folyamat (2 párhuzamos), RVC-konverzió ≤ ~11 GB,
   **RVC-sweep csúcs ~13 GB** → **két RVC-sáv nem fér el** (CUDA OOM, mérve 2026-11-27): `RVC_LANES=1`.
3. CPU: 16 mag. A háttérfutások `nice -n 15`-tel indulnak, és a CPU-terhelés nem megy a magok száma fölé: **az asztal reagálóképessége számít**.
4. Ugyanazt a beszélőt/klipet soha nem dolgozhatja két folyamat (a v3 hurok zárral védett); a hosszú futás saját folyamatcsoportban fut (`setsid`), így a `pause` minden GPU-munkáját egyszerre állítja le.
5. A futtatók folytathatók: megszakítás után újraindítva a kész munkát kihagyják; a retake által félretett klipekhez `python -m run.restore_missing --all`.

## Adatelrendezés (`TF2HU_DATA`, alapértelmezés `/data/project/tf2hu`)

| Könyvtár | Tartalom |
|---|---|
| `thirdparty/` | környezetek (`venv`, `rvc_env`, `gate_env`, `isolator_env`, `canary_env`; opcionálisan `pw_env` + `pw_browsers`), modellek (`audeering-emotion/`, `drama3-gguf/`, `voice-isolator/` …), az audio.cpp build, cache-ek, `tmp/` |
| `input/` | az eredeti angol VO, bájtra azonos a VPK-val (12 728 fájl) |
| `rvc/dataset/`, `rvc/models/` | beszélőnkénti tanítóadat (a 9 zsoldosnál `<név>_human` / `<név>_robot` szétválasztva); a kész modellek (`model.pth`, `index.faiss`, `provenance.txt`) |
| `v3/` | **a v3 generálás**: `raw/<A–O>/`, `converted/<A–O>/`, `final/<A–O>/`, `mastered/<A–O>/` (`<beszélő>/<klip>.wav`), `batches/<köteg>/` (lépésjelzők, `tts.json`, `gate.json`, `entries.json`), `eq/` (beszélőnkénti mastering-EQ) |
| `tts/`, `converted/`, `final/`, `mastered/`, `out/preview/` | a review-v2 hangjai; az első `./v3.sh start` törli őket (tiszta lap) |
| `state/` | gépi állapot: `v3/` (az indító állapota: `autopilot.json`, `ARMED`, `ALERT`, `swap_stats.json`, `backup/`), `lines.tsv` (per-sor tábla), `english.tsv` (Whisper), `tf2_phonemes_en.tsv` (hivatalos angol), `gpu_queue/` (a sor jelzői, `status.json`), `bulk_regen*/`, `extra_variants/` (fagyott klipid-listák), `rvc_params/`, `review/` (SQLite, `emotion/`, `emotion_meter.tsv`, `line_audit.tsv`, `fix_work/`, `candidates.json`), `log.txt` |
| `dotnet-artifacts/` | a dashboard build-kimenete (a repóba nem kerül) |

Mentés nincs: a 2026-12-02-i másolatot (`/project/tf2hu-backup`) az owner kérésére töröltük (2026-12-08). Lemezhely (2026-12-08, a nagy takarítás után): a `/data` ~51 %-on áll (~276 GB szabad), a `/project` partíción ~336 GB szabad. **Törölve:** az RVC tanítási logok és köztes checkpointok (a tanítás nem folytatható, újratanításhoz az `rvc/dataset`-ből kell újraépíteni), a régi közös zsoldosmodellek, az RVC epoch-snapshotok, a régi `out/preview` verziók (a `src_v8` marad, amíg a `src_v11` el nem készül), a `tts_staging`, a `fix_work/cands` és a `tts/*/_takes` a kész és a még nem futó beszélőkre; a **merasmus** (folyamatban) munkafájljai megmaradtak, és a `converted_v1` is.

A TF2 helyét a kód a Steam `libraryfolders.vdf`-ből találja meg (`paths.game_root()`; `TF2HU_GAME`, `TF2HU_STEAM_VDF` felülírja). A játék fájljai csak olvashatók; kizárólag a végső `tf/custom/tf2hu_hungarian_vo` overlay telepíthető.

## Kód-térkép

| Terület | Modulok |
|---|---|
| Alap | `common/paths.py` (minden útvonal), `common/tts_lexicon.py`, `run/bootstrap.py` (hash-pinelt letöltések), `run/audiocpp_pins.py`, `run/{rvc,gate,isolator}_env.py` (a `canary_env` kézzel épül: `requirements/canary.txt`), `run/build_audiocpp.sh`, `rebuild.sh`, `requirements/*.txt` |
| I. extrakció, adat | `mapping/{extract_audio,roster,lines,asr_english,rvc_dataset}.py`, `mapping/{nonspeech_rules,tts_lexicon,speech_overrides,keep_original,tf2_glossary_hu}.tsv`, `translation/*.tsv` |
| II. RVC-tanítás | `run/{rvc_step,rvc_train,rvc_split_datasets,robot_params,pitch_plan,pitch_tune}.py`, `run/rvc_all.sh` |
| III. TTS | `pipeline/{drama3_adapter,drama3_binding,drama3_tags,sentence_tags,synthesis_request,take_lineage,two_voice}.py`, `run/{tts_batch,tts_verify,tts_missing,tts_inputs}.py`, `run/tts_all.sh` |
| Javítás | `pipeline/{gap_compact,pron_class}.py`, `run/{pron_check,reeval_verify,restore_missing}.py` (az F5-javító lánc törölve) |
| Review v2: sor-átnézés, ellenőrzők | `run/emotion_tags.py` (chunkok `tempo` oszloppal, `prep`/`apply`), `run/tf2_glossary.py`, `run/tf2_phonemes.py`, `run/tf2_line_audit.py`, `run/d3_lexicon.py`, `run/emotion_meter.py` (CPU, EN↔HU különbség), `run/emotion_cues.py`, `run/word_flags.py`, `run/voice_metrics.py` |
| Mérők (2026-12 bővítés) | `run/asr_alt.py` (második magyar ASR: `BuzzASR/hungarian`, ugyanaz a felület, mint `tts_verify.whisper_transcriber`), `run/asr_canary.py` (harmadik: `nvidia/canary-1b-v2`, külön `thirdparty/canary_env` NeMo-környezet; a sima Whisper-nél nem egyértelműen jobb, harmadik véleménynek); a döntési szabály: új mérő csak akkor kerül a kapuba, ha a saját klipjeinken mérve egyértelműen jobb (az UTMOSv2 ezen elbukott és törölve, a ReDimNet2+ kiértékelés nélkül eltávolítva) |
| Review v2 (leváltva) | `run/gpu_queue.{py,sh}` (`./gpu.sh`), `run/apply_review.{py,sh}` (javítókör: Drama 3 jelöltek → RVC → izolátor → mastering), `run/reconvert_candidates.py`, `run/review_ready.py`, `run/review_en.py`, `run/preview_master.py` |
| IV–VI | `pipeline/{rvc_convert,rvc_batch,rvc_sweep,rvc_seed,rvc_gate,speaker_sim,voice_isolator,mastering,master_gate,encode_final}.py`, `run/install_dub.py` |
| **Pipeline v3** | `run/v3_main.py` (`./v3.sh`), `run/v3_autopilot.py` (szakaszgép), `run/v3_plan.py` (kötegek, szövegváltozatok, csere + névelő), `run/v3_chain.py` (jelzők, folytatás, hibavédelem), `run/v3_steps.py` (a lépések), `run/v3_tts.py` (15 take, 48-as motorhívások), `run/v3_gate.py` + `run/ctc_literal.py` (két hallgató), `run/v3_swaps.py` (csere-tanulás), `run/v3_rank.py`, `run/v3_actions.py` (GPU-ellenőrzés, tiszta lap) |
| Kiejtés | `common/hu_phon.py` (hangtani összevetés), `run/pron_dictionary.py` → `mapping/pron_dictionary.tsv`, `mapping/pron_swaps.tsv`, `run/pron_v3_{chunks,qwen,auto,words}.py` (a szóverdiktek előállítása) |
| Értékelő dashboard | `dashboard/` (ASP.NET Core MVC + SQLite), `review.html`, `review.sh` |

## Parancsok

```bash
./v3.sh status                                                   # fut-e, élesítve-e, szakasz, kész kötegek (x / 361), megállás oka, dashboard
./v3.sh start [--stop-qwen]                                      # CSAK az owner utasítására: indítás / folytatás (a dashboardot is elindítja)
./v3.sh pause                                                    # azonnali, biztonságos leállítás (a dashboard fut tovább; a köteg a következő startnál folytatódik)
./v3.sh variants                                                 # a szócserés sorok listája (state/v3/swapped_lines.tsv)
python -m run.pron_dictionary                                    # a kiejtési szótár újraépítése
python -m mapping.lines --check                                  # a `state/lines.tsv` és a `translation/*.tsv` egyezése (üres tábla: python -m mapping.lines)
python -m run.bootstrap --check                                  # függőségek hash-ellenőrzése
python -m pytest -q tests                                        # 543 egységteszt (a projekt-venv Pythonjával)
```

### Értékelő dashboard (ASP.NET Core MVC + SQLite)

```bash
./review.sh start|stop|restart|status|build    # a ./v3.sh start magától elindítja (az owner kérése: generálás közben bármikor review-zhasson)
```

`http://127.0.0.1:8765/` (csak loopback). Klipenként az angol eredeti és a **15 magyar take (a K–O „Eredeti 1-5” elöl, utána A–J)**, mindegyiknél a gépi átirat, az átment-jel (✓) és a szócserés takeknél a tényleges szöveg, mérőszámok (Whisper, időzítés, RVC-hasonlóság, vékonyság, érzelem-, szókockázat-jelzők),
angol és magyar átiratok, szűrők, **élő állapot** fül (GPU-sor). Elfogad / elutasít + megjegyzés + okcímkék a `state/review/review.db` SQLite-ba kerül; billentyűparancs nincs. A build a `$TF2HU_DATA/dotnet-artifacts` alá kerül (.NET 10 SDK kell).

Minden módosítás azonnal mentődik; a döntés később átírható. Állapotok: 🟢🔒 **végleges** (zárolt), 🔵 **elfogadott – véglegesítésre vár**, 🟡 **javítva – újrahallgatandó**, 🔴 elutasított, nem értékelt.
**Véglegesíteni csak az LLM tud** (`python -m run.apply_review finalize --speaker X`), egy review-hullám lezárása után, az owner jelentésére; ez rögzíti a SHA-256 lenyomatot (`finals` tábla), a szerver a véglegesítettre küldött módosítást 409-cel utasítja el.

### A review alkalmazása (elutasítások → javítás)

```bash
bash run/apply_review.sh <beszélő>   # review-v2 javítókör (GPU kell; a v3 alatt nem futtatható)
```

A megjegyzések osztályai (`run/apply_review.py`): „maradjon az (eredeti) angol” → `keep_original` (`rule=copy`, byte-azonos másolat); „drama 3” / tag / érzelem / „nem kiabál” / „újra kell generálni” → új Drama 3 jelöltek
(klipenként 3, 3 seeddel; a másodszori elutasításnál `reword`: az LLM szószintű átfogalmazást ír a `fix_work/<sp>.r<N>.text_overrides.tsv`-be). A Whisper-ítélet, a hossz és a **vékonyság-mérték** (300 Hz alatti energiaarány) alapján a legjobb kerül be,
a régi take a `_takes/review/` alá; az érintett klipek RVC-újrakonvertálása, a javítás a `fixes` táblába kerül (sárga jelzés). **Az elfogadott klipekhez a folyamat soha nem nyúl.**

Python: a projekt-venv (`thirdparty/venv/bin/python`), a Whisper/RVC/torch-os lépések `thirdparty/rvc_env/bin/python`, a hasonlóság `gate_env`, az isolator `isolator_env`, a Canary `canary_env`.
Modulként, a repó gyökeréből futtatunk (`python -m run.x`); a közös útvonalmodul: `from common import paths`.

## Feladatok (nyitott munka)

Státusz: **kész** / **folyamatban** / **todo**. A régebbi, kész sorok a [docs/DONE.md](docs/DONE.md)-ben vannak.

| # | Mit | Státusz |
|---|---|---|
| V3.1 | A v3 generálás: két menetben (normál, majd MvM robot), fix ábécé-sorrend, soronként 15 take (a köteg-számokat a `./v3.sh status` mutatja; `./v3.sh start`, az owner szavára) | **indításra vár** |
| V3.2 | Owner meghallgatás a dashboardon generálás közben és után | todo |
| V3.3 | A véglegesítés és a telepítés átállítása a 15 take-re (a `choose`/`finalize` még a review-v2 A/B/C útvonalán megy) | todo (a meghallgatás után) |
| T.1 | A `line_audit.tsv` jelöltjei (hivatalos angol vs fordítás), SPY-0261 `rvc_only` | todo |
| VI.2–3 | Kódolás az eredeti formátumra és overlay-telepítés `tf/custom/tf2hu_hungarian_vo` alá; **telepítés előtt owner jóváhagyás** | todo |
| R.2 | A teljes újraépítés nulláról; a `rebuild.sh` frissítése a v3-ra | todo |

## Ismert gyenge pontok és fejlesztési irányok

- A hosszeloszlás: a magyar TTS-klipek jelentős része hosszabb az eredetinél (a review v2 hosszra illesztett rövidítése ezt javítja, a mastering gyorsítása ≤ +20 %), a +20 %-os gyorsítás hallhatóan sietősebb hangot ad.
- Az RVC-minőség beszélőnként eltér: a Pyro, a Mann Brothers és a Bombinomicon kevés adatból tanult; a tanítóklipeken a hangleválasztás nem segít (mérve: a játék eredeti hangjai tiszták, nincs mit kivenni).
- A Whisper-kapu gyenge, a rejtett torzulásokat nem fogja meg; a végső ítélet emberi. Az érzelemmérő (`emotion_meter`) csak **különbségként** (HU–EN) használható, nem abszolút jutalomként.
- Az eredeti előadás **prozódiájának** átvitele a magyarra még nincs megoldva. Irányok: időtérképes (Rubber Band `--timemap`) tempó az egyenletes gyorsítás helyett; hangerő-burkoló átvitele (±6 dB); az eredeti f0 relatív alakja az RVC-nek (kísérlet, nagy kockázat);
  szó-szintű javítás (a hibás szót újragenerálni egy egész klip eldobása helyett).
