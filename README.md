# tf2hu – Team Fortress 2 magyar szinkron

Cél: a TF2 teljes angol hanganyagának jó minőségű, autentikus magyar szinkronja, amely megőrzi az eredeti karakterek lelkét, hangulatát és dinamikáját
(prozódia, időzítés, humor, hangszín).

## Folyamatábra (az extrakciótól a telepítésig)

![A teljes pipeline az extrakciótól a telepítésig](docs/img/pipeline.png)

Jelmagyarázat: zöld = kész, sárga = fut, szürke = hátra (a kép forrása: [`docs/pipeline.mmd`](docs/pipeline.mmd), Mermaid; újrarenderelése Playwrighttal PNG-be, ld. `docs/ENVIRONMENT.md`).

A repó csak a szerzői kódot, a fordítási korpuszt (`translation/*.tsv`) és a szabályokat tartalmazza. Minden letöltött, kinyert, tanított vagy generált adat a repón
kívül van (`common/paths.py`, `TF2HU_DATA`, alapértelmezés `/data/project/tf2hu`).

**A repó gyökere** csak belépési pontokat tartalmaz: `README.md`, `AGENTS.md`, `rebuild.sh` (újraépítés), `review.sh` + `review.html` (értékelő dashboard), `v3.sh` (a generálás: `start|pause|resume|status|variants|fixplan|derive`);
a kód a `common/`, `mapping/`, `pipeline/`, `run/`, `dashboard/`, `tests/` alatt, a függőséglisták a `requirements/` alatt vannak.

**Dokumentáció:** [docs/PIPELINE-V3.md](docs/PIPELINE-V3.md) (a jelenlegi pipeline lépésről lépésre, közérthetően) · [docs/REBUILD.md](docs/REBUILD.md) (újraépítés a nulláról) · [docs/ENVIRONMENT.md](docs/ENVIRONMENT.md) (verziók, modellek, fájlhelyek, az audio.cpp build) ·
[docs/DECISIONS.md](docs/DECISIONS.md) (owner döntések és mérési tanulságok) · [docs/DONE.md](docs/DONE.md) (kész feladatok) · `agent/STATE.md` (pillanatnyi munkaállapot).

## Aktuális állapot (2026-12-12 este)

A `state/lines.tsv` 12 728 sora közül 1 526 `rule=copy` sor marad angolul, 11 202 magyar sor van. **8 580 klip van a fagyott tervben** (`state/v3/plan.json`):
251 normál köteg (7 636 klip) és 35 saját szövegű MvM köteg (944 klip), soronként **15 take**, összesen **128 700 take**. A további 2 592 MvM-sor a 3. fázis
származtatott klipje: nincs a tervben, és nem kap új Drama 3-at vagy kaput, hanem egy elfogadott normál take-ből robot-RVC-vel és masteringgel készül.
~30 nem beszéd sort klip-azonosító nélkül tartunk nyilván.

Soronként 15 take: **A–J** a tíz terv-take a sor szövegváltozataival (az eredeti szöveg és a szócsere-jelöltek kombinációi, legkevesebb cserével
kezdve; két változatnál 5/5, háromnál 4/3/3 a felosztás, és ahol nincs cserélhető szó, ott mind a tíz szövege azonos, csak a seed más), **K–O** az eredeti szöveg öt take-je
szócsere és alternatív tag nélkül, új seedekkel. **D és I** az első, **E és J** a második
alternatív érzelem-tag készletét viszi (`mapping/emotion_alts.tsv`, ugyanazok a szavak). A dashboard csak az **A–J** take-eket játssza le (owner kérés,
2026-12-12), a generálás a K–O take-eket is elkészíti. Nincs pilot és nincs külön tesztfutás: minden élesben megy.
Lépésről lépésre: **[docs/PIPELINE-V3.md](docs/PIPELINE-V3.md)**; terv: `docs/superpowers/specs/2026-12-08-pipeline-v3-clean-slate-design.md`.

**A generálás SZÜNETEL** (owner kérésére `./v3.sh pause`, 2026-12-14; folytatás az owner szavára: `./v3.sh resume`; korábban a pid 1078081 futott 2026-12-09 óta): az 1. fázis **kész (251/251)**, a 2. fázis **1/35** kötegnél tart (élő szám: `./v3.sh status`), a 3. fázis hátra van.
A kötegek most ~**17 perc/köteg** tempóban futnak, ezért a 2. fázis hátralévő 34 kötegére még nagyjából **9,5 óra GPU** kell, utána a 3. fázis (sokkal gyorsabb) következik.
Eddig **7 668** klip készült el (masteringgel), ebből **5 921 zárolt** (végleges, SHA-256), **1 099 nyitott owner-elutasítás**, **648 kész, de még nem hallgatott** (szürke, főleg spy/wheatley). A véglegesített klipek száma összesen **7 301** (a 5 921 gyártott mellett 1 380 soha nem gyártott „angolul marad" sor is végleges).

Két javítás lefutott: `fix-mann_brothers-000` (28 kétszereplős klip, szegmensenkénti renderelés) és a három bombinomicon köteg,
`fix-bombinomicon-000..002` (32+32+8 = 72 klip, merasmusból átsorolva); a regenerált klipek régi verdiktjei törlődnek (`run/v3_steps.py: step_ready`), így újra szürkék, a `verdict_log` megőrzi az előzményt.

**Nincs automatikus indulás.** A generálás csak a `./v3.sh start` parancsra indul, amit az agent **kizárólag az owner utasítására** ad ki (`--stop-qwen`, ha a helyi Qwen-t is le kell állítani).
`./v3.sh pause` azonnal leállít mindent a GPU-munkával együtt, a következő `start` onnan folytatja. Élesítés (`state/v3/ARMED`) nélkül a háttérfolyamat azonnal kilép;
foglalt GPU (pl. fut a játék) vagy futó Qwen esetén a `start` nem vár, hanem visszautasít és kiírja az okát. Figyelő-automatizmus nincs: az állapotot a `./v3.sh status` mutatja.

**Modellek:** Drama 3 GGUF **V2** (`Jmica/Drama-3-GGUF` @060acc8), audio.cpp **v0.9.7** (`b913f2e`), RVC `81eed5e`, Whisper large-v3 (kapu),
`jonatasgrosman/wav2vec2-large-xlsr-53-hungarian` (szó szerinti hallgató, nyelvi modell nélkül, `run/ctc_literal.py`), Inworld izolátor, Rubber Band 4.0.0.
Mérési tanulságok: [docs/RESEARCH-2026-12.md](docs/RESEARCH-2026-12.md).

**Szöveg kész:** fordítás + érzelem-tagek, kiejtési szótár mind a 8 375 szóra (`mapping/pron_dictionary.tsv`), 72 kézzel, mondatban ellenőrzött
szócsere (`mapping/pron_swaps.tsv`). **Lemez (2026-12-12):** a `/data` 268 GB szabad (53 %), a `/project` partíción 336 GB szabad.

## Státusz mátrix (2026-12-13)

| Beszélő | Sor | Angolul marad | Gyártott klip | Zárolt | Elutasítva | Nem hallgatott | Hátralévő TTS | Származtatott |
|---|---|---|---|---|---|---|---|---|
| administrator | 803 | 0 | 802 | 729 | 73 | 0 | 0 | 0 |
| blutarch | 132 | 0 | 131 | 122 | 9 | 0 | 0 | 0 |
| bombinomicon | 134 | 0 | 134 | 106 | 28 | 0 | 0 | 0 |
| bot_worker | 9 | 9 | 0 | 0 | 0 | 0 | 0 | 0 |
| demoman | 1064 | 195 | 490 | 369 | 89 | 32 | 64 | 315 |
| engineer | 961 | 182 | 534 | 413 | 121 | 0 | 68 | 177 |
| heavy | 1500 | 179 | 651 | 593 | 58 | 0 | 110 | 560 |
| hhh | 43 | 43 | 0 | 0 | 0 | 0 | 0 | 0 |
| mann_brothers | 28 | 0 | 28 | 21 | 7 | 0 | 0 | 0 |
| medic | 716 | 125 | 438 | 373 | 65 | 0 | 31 | 122 |
| merasmus | 788 | 0 | 767 | 629 | 138 | 0 | 0 | 0 |
| monoculus | 20 | 20 | 0 | 0 | 0 | 0 | 0 | 0 |
| pauling | 343 | 0 | 343 | 306 | 37 | 0 | 0 | 0 |
| pyro | 322 | 135 | 97 | 89 | 8 | 0 | 6 | 84 |
| redmond | 111 | 0 | 111 | 103 | 8 | 0 | 0 | 0 |
| scout | 1768 | 174 | 854 | 731 | 123 | 0 | 299 | 441 |
| sfx | 44 | 44 | 0 | 0 | 0 | 0 | 0 | 0 |
| sniper | 1313 | 103 | 757 | 577 | 180 | 0 | 115 | 338 |
| soldier | 1452 | 193 | 719 | 596 | 123 | 0 | 112 | 428 |
| spy | 946 | 117 | 595 | 164 | 32 | 399 | 107 | 127 |
| wheatley | 231 | 7 | 217 | 0 | 0 | 217 | 0 | 0 |
| ÖSSZESEN | 12728 | 1526 | 7668 | 5921 | 1099 | 648 | 912 | 2592 |

Jelmagyarázat: **Angolul marad** = `rule=copy` sor (az eredeti angol szól); **Gyártott klip** = masteringelt klip a `candidates.json`-ban; **Zárolt** = a gyártott klipből véglegesített (`finals`, SHA-256; a soha nem gyártott angolul maradó sorok nincsenek
benne); **Elutasítva** = nyitott owner-elutasítás; **Nem hallgatott** = szürke, kész de nincs verdikt; **Hátralévő TTS** = a fagyott tervben lévő,
még nem gyártott klip; **Származtatott** = 3. fázisú MvM sor (nincs a tervben). A klip-azonosító nélküli nem beszéd sorok miatt a beszélőnkénti oszlopok
néhány sorral eltérhetnek.

## Pipeline

```
I. extrakció → II. RVC-tanítás (26 modell: ember + robot) → szöveg: fordítás + tagek + kiejtési szótár + szócserék
   → 1–2. fázis: Drama 3 (15 take) → kapu (Whisper + CTC, csere-tanulás)
   → IV. RVC → V. izolátor → VI. mastering → rangsor → dashboard (owner választ)
   → 3. fázis (az owner normál meghallgatása után): elfogadott normál take → robot-RVC → izolátor → mastering az MvM klipre
   → (kódolás → telepítés, owner jóváhagyással)
```

Részletesen, számozott lépésekben: [docs/PIPELINE-V3.md](docs/PIPELINE-V3.md). Hibavédelem: minden lépés jelzőfájlokkal folytatható; ha a motor nem ad hangot vagy 3 köteg egymás után hibás, a futás megáll és kiírja az okát;
kevés lemezhelynél megáll; a már kész hangot soha nem törli. A „tiszta lap" (régi hang törlése) egyszer, 2026-12-08-án lefutott (`state/v3/reset.done`), és visszautasít, ha már van kész v3-as köteg.
A Horseman, Monoculus, robot-sfx és az owner által angolnak hagyott klipek változatlanul települnek; a lecserélt VO a hivatalos szervereken is működik (`tf/custom`).

**Hangerő (szabály a végső buildre):** minden dubolt klip integrált hangerejének (ebur128 LUFS) az angol eredetivel kell egyeznie (tiszta gain, ±24 dB clamp, `alimiter`, −1 dBTP true-peak plafon); a mastering beszélőnként rögzített hangszín-EQ-val dolgozik. A keep-original (angol) klipek byte-azonosak.

## Futtatási szabályok (kötelezőek minden GPU/CPU-s feladatra)

1. **Egy GPU-s lépés egyszerre** (egy 24 GB-os kártya, ~23,5 GB használható). A generálás **csak az owner utasítására** indul (`./v3.sh start`), és visszautasít, ha a GPU-t más használja (játék, Qwen); a Qwen-t csak az owner engedélyével (`--stop-qwen`) állítja le.
2. Mért VRAM-igények: Drama 3 `cpu_expert_layers=14` (a BF16 embed/fej profil alapértéke, `pipeline/drama3_adapter.py`), mért ~19–21 GB (**egyedül** fut), Whisper large-v3 ~5,6 GB batch 8 (3 shard), RVC-tanítás ~10–11 GB/folyamat, RVC-konverzió ≤ ~11 GB,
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
| `v3/` | **a generálás hangja**: `raw/<A–O>/`, `converted/<A–O>/`, `final/<A–O>/`, `mastered/<A–O>/` (`<beszélő>/<klip>.wav`), `batches/<köteg>/` (lépésjelzők, `tts.json`, `gate.json`, `entries.json`), `eq/` (beszélőnkénti mastering-EQ) |
| `tts/`, `converted/`, `final/`, `mastered/`, `out/preview/` | a review-v2 hangkönyvtárai: a 2026-12-08-i tiszta lap kiürítette őket (üresek); a régi `out/preview` verziók is törölve |
| `state/` | gépi állapot: `v3/` (`autopilot.json`, `ARMED`, `ALERT`, `plan.json` a fagyott kötegterv, `fixes.json` a javítókötegek, `swap_stats.json`, `backup/`), `lines.tsv` (per-sor tábla), `english.tsv` (Whisper), `tf2_phonemes_en.tsv` (hivatalos angol), `review/` (SQLite `review.db`, `candidates.json`, `emotion/`, `emotion_meter.tsv`, `line_audit.tsv`, `fix_work/`), `gpu_queue/` (a leváltott review-v2 sor jelzői), `log.txt` |
| `dotnet-artifacts/` | a dashboard build-kimenete (a repóba nem kerül) |

Mentés nincs: a 2026-12-02-i másolatot (`/project/tf2hu-backup`) az owner kérésére töröltük (2026-12-08). **Törölve:** az RVC tanítási logok és köztes checkpointok (a tanítás nem folytatható, újratanításhoz az `rvc/dataset`-ből kell újraépíteni), a régi közös zsoldosmodellek, az RVC epoch-snapshotok, a régi `out/preview` verziók, a `tts_staging`, a `fix_work/cands` és a `tts/*/_takes`; a `converted_v1` még megvan.

A TF2 helyét a kód a Steam `libraryfolders.vdf`-ből találja meg (`paths.game_root()`; `TF2HU_GAME`, `TF2HU_STEAM_VDF` felülírja). A játék fájljai csak olvashatók; kizárólag a végső `tf/custom/tf2hu_hungarian_vo` overlay telepíthető.

## Kód-térkép

| Terület | Modulok |
|---|---|
| Alap | `common/paths.py` (minden útvonal), `common/tts_lexicon.py`, `run/bootstrap.py` (hash-pinelt letöltések), `run/audiocpp_pins.py`, `run/{rvc,gate,isolator}_env.py` (a `canary_env` kézzel épül: `requirements/canary.txt`), `run/build_audiocpp.sh`, `rebuild.sh`, `requirements/*.txt` |
| I. extrakció, adat | `mapping/{extract_audio,roster,lines,asr_english,rvc_dataset}.py`, `mapping/{nonspeech_rules,tts_lexicon,speech_overrides,keep_original,tf2_glossary_hu}.tsv`, `translation/*.tsv` |
| II. RVC-tanítás | `run/{rvc_step,rvc_train,rvc_split_datasets,robot_params,pitch_plan,pitch_tune}.py`, `run/rvc_all.sh` |
| III. TTS | `pipeline/{drama3_adapter,drama3_binding,drama3_tags,sentence_tags,synthesis_request,take_lineage,two_voice}.py`, `run/{tts_batch,tts_verify,tts_missing,tts_inputs}.py`, `run/tts_all.sh` |
| Javítás | `pipeline/{gap_compact,pron_class}.py`, `run/{pron_check,reeval_verify,restore_missing}.py` |
| **Pipeline v3** | `run/v3_main.py` (`./v3.sh`), `run/v3_autopilot.py` (szakaszgép), `run/v3_plan.py` (kötegek, szövegváltozatok, csere + névelő), `run/v3_fixplan.py` (fagyott terv, javítókötegek), `run/v3_chain.py` (jelzők, folytatás, hibavédelem), `run/v3_steps.py` (a lépések), `run/v3_tts.py` (15 take, 48-as motorhívások), `run/v3_gate.py` + `run/ctc_literal.py` (két hallgató), `run/v3_swaps.py` (csere-tanulás), `run/v3_rank.py`, `run/v3_two_voice_fix.py` (kétszereplős renderelés), `run/v3_actions.py` (GPU-ellenőrzés, tiszta lap), `run/finalize_v3.py` (zárolás, SHA-256) |
| Sor-átnézés, ellenőrzők | `run/emotion_tags.py` (chunkok `tempo` oszloppal, `prep`/`apply`), `run/tf2_glossary.py`, `run/tf2_phonemes.py`, `run/tf2_line_audit.py`, `run/d3_lexicon.py`, `run/emotion_meter.py` (CPU, EN↔HU különbség), `run/emotion_cues.py`, `run/word_flags.py`, `run/voice_metrics.py` |
| Mérők | `run/asr_alt.py` (második magyar ASR: `BuzzASR/hungarian`, ugyanaz a felület, mint a Whisper), `run/asr_canary.py` (harmadik: `nvidia/canary-1b-v2`, külön `thirdparty/canary_env` NeMo-környezet, harmadik véleménynek); új mérő csak akkor kerül a kapuba, ha a saját klipjeinken mérve egyértelműen jobb |
| Kiejtés | `common/hu_phon.py` (hangtani összevetés), `run/pron_dictionary.py` → `mapping/pron_dictionary.tsv`, `mapping/pron_swaps.tsv`, `run/pron_v3_{chunks,qwen,auto,words}.py` (a szóverdiktek előállítása) |
| IV–VI | `pipeline/{rvc_convert,rvc_batch,rvc_sweep,rvc_seed,rvc_gate,speaker_sim,voice_isolator,mastering,master_gate,encode_final}.py`, `run/install_dub.py` |
| Értékelő dashboard | `dashboard/` (ASP.NET Core MVC + SQLite), `review.html`, `review.sh` |
| **Leváltott (review v2)** | `run/gpu_queue.{py,sh}` (`./gpu.sh`), `run/apply_review.{py,sh}`, `run/reconvert_candidates.py`, `run/review_ready.py`, `run/review_en.py`, `run/preview_master.py` |

## Parancsok

```bash
./v3.sh status                                                   # fut-e, élesítve-e, szakasz, kész kötegek, megállás oka, dashboard
./v3.sh start [--stop-qwen]                                      # CSAK az owner utasítására: indítás / folytatás (a dashboardot is elindítja)
./v3.sh pause                                                    # azonnali, biztonságos leállítás (a dashboard fut tovább; a köteg a következő startnál folytatódik)
./v3.sh resume                                                   # folytatás szünet után
./v3.sh variants                                                 # a szócserés sorok listája (state/v3/swapped_lines.tsv)
./v3.sh fixplan show                                             # a fagyott kötegterv (state/v3/plan.json)
./v3.sh fixplan add-fixes                                        # javítókötegek hozzáadása a tervhez (state/v3/fixes.json)
./v3.sh derive                                                   # a 3. fázis származtatott MvM klipjei
python -m mapping.lines --check                                  # a state/lines.tsv és a translation/*.tsv egyezése (üres tábla: python -m mapping.lines)
python -m run.bootstrap --check                                  # függőségek hash-ellenőrzése
python -m pytest -q tests                                        # 737 egységteszt (a projekt-venv Pythonjával)
```

Python: a projekt-venv (`thirdparty/venv/bin/python`), a Whisper/RVC/torch-os lépések `thirdparty/rvc_env/bin/python`, a hasonlóság `gate_env`, az isolator `isolator_env`, a Canary `canary_env`.
Modulként, a repó gyökeréből futtatunk (`python -m run.x`); a közös útvonalmodul: `from common import paths`.

### Értékelő dashboard (ASP.NET Core MVC + SQLite)

```bash
./review.sh start|stop|restart|status|build    # a ./v3.sh start magától elindítja (az owner kérése: generálás közben bármikor review-zhasson)
```

`http://127.0.0.1:8765/` (csak loopback). Beszélőnként a kész klipek és az **A–J take-ek** (a K–O eredeti take-eket az owner kérésére 2026-12-12 óta nem játssza le
a felület, a generálás továbbra is elkészíti őket), mindegyiknél a gépi átirat, az átment-jel (✓), a szócserés takeknél a tényleges szöveg és a mérőszámok
(Whisper, időzítés, RVC-hasonlóság, vékonyság, érzelem-, szókockázat-jelzők). Szűrők és **élő állapot** fül (GPU-sor); billentyűparancs nincs.
Elfogadás / elutasítás + megjegyzés + okcímkék a `state/review/review.db` SQLite-ba kerülnek; minden módosítás azonnal mentődik, a döntés később átírható.
A build a `$TF2HU_DATA/dotnet-artifacts` alá kerül (.NET 10 SDK kell).

Állapotok: ⚪ szürke = nem hallgatott (kész, nincs verdikt), 🔵 kék = elfogadott, véglegesítésre vár, 🟡 sárga = javítva, újrahallgatandó,
🔴 piros = elutasított, 🔒 zöld = végleges (zárolt). **Véglegesíteni csak az LLM tud**, egy review-hullám lezárása után, az owner jelentésére:
`python -m run.finalize_v3 --all` rögzíti a `finals` táblát SHA-256 lenyomattal; a szerver a véglegesítettre küldött módosítást 409-cel utasítja el.

Az elutasított klipek külön, csak olvasható nézetbe gyűlnek: `python -m run.reject_v3 --all` rögzíti a `rejects` táblát (SHA-256 lenyomattal, `--check` ellenőrzi),
a besorolt klipek kikerülnek a normál listából az **Elutasitott (open)** nézetbe (a „Végleges (locked)” alatt); a véglegesítés törli a rejects-sorukat. Mindkét
csak olvasható nézet tetején kördiagram mutatja az összetételt (végleges: magyar take / angol marad, illetve beszélőnként; elutasított: beszélőnként), alatta
véletlen **páros lejátszó** szól angol → magyar sorrendben, automatikus folytatással vagy kézzel (a véglegeseknél az „angol maradjon” klipek kimaradnak).

A régi `run.apply_review finalize` a review-v2 könyvtárait hashelte, a v3-hoz nem használható.

### A review alkalmazása (elutasítások → javítás)

A v3-ban a javítás **javítóköteg**: a `state/v3/fixes.json` írja le, a `./v3.sh fixplan add-fixes` adja hozzá a fagyott tervhez, és a köteg
a normál láncon fut végig (Drama 3 → kapu → RVC → izolátor → mastering). Az elkészült javítókötegek: `fix-mann_brothers-000` (kétszereplős renderelés,
`run/v3_two_voice_fix.py`) és `fix-bombinomicon-000..002`.
A köteg, amely klipeket regenerál, azok **régi verdiktjeit törli** (`run/v3_steps.py: step_ready`), így a dashboardon újra szürkék lesznek, és újra meg kell
hallgatni őket; a `verdict_log` megőrzi az előzményt, a zárolt klipekhez a folyamat nem nyúl. Az elfogadott klipek véglegesítése: `python -m run.finalize_v3 --all`.

## Feladatok (nyitott munka)

Státusz: **kész** / **folyamatban** / **todo**. A régebbi, kész sorok a [docs/DONE.md](docs/DONE.md)-ben vannak.

| # | Mit | Státusz |
|---|---|---|
| V3.1 | 1. fázis: normál beszéd, fix ábécé-sorrend, soronként 15 take | **kész (251/251)** |
| V3.2 | 2. fázis: a saját szövegű MvM robot-sorok (15 take, Drama 3, kapu) | **folyamatban (1/35)** |
| V3.3 | Owner meghallgatás a dashboardon generálás közben és után | **folyamatban** (5 921 zárolt gyártott klip, összesen 7 301 végleges, 1 099 nyitott elutasítás, 648 nem hallgatott) |
| V3.4 | A nyitott elutasítások javítása javítókötegekkel | todo |
| V3.5 | 3. fázis: az elfogadott normál take-ekből származtatott MvM sorok (`./v3.sh derive`) | todo (a normál meghallgatás után) |
| V3.6 | Kódolás az eredeti formátumra és overlay-telepítés `tf/custom/tf2hu_hungarian_vo` alá; **telepítés előtt owner jóváhagyás** | todo |
| R.2 | A teljes újraépítés nulláról; a `rebuild.sh` frissítése a v3-ra | todo |
| T.1 | A `line_audit.tsv` jelöltjei (hivatalos angol vs fordítás), SPY-0261 `rvc_only` | todo |

## Ismert gyenge pontok és fejlesztési irányok

- A hosszeloszlás: a magyar TTS-klipek jelentős része hosszabb az eredetnél (a mastering gyorsítása ≤ +20 %), a +20 %-os gyorsítás hallhatóan sietősebb hangot ad.
- Az RVC-minőség beszélőnként eltér: a Pyro, a Mann Brothers és a Bombinomicon kevés adatból tanult; a tanítóklipeken a hangleválasztás nem segít (mérve: a játék eredeti hangjai tiszták, nincs mit kivenni).
- A Whisper-kapu gyenge, a rejtett torzulásokat nem fogja meg; a végső ítélet emberi. Az érzelemmérő (`emotion_meter`) csak **különbségként** (HU–EN) használható, nem abszolút jutalomként.
- Az eredeti előadás **prozódiájának** átvitele a magyarra még nincs megoldva. Irányok: időtérképes (Rubber Band `--timemap`) tempó az egyenletes gyorsítás helyett; hangerő-burkoló átvitele (±6 dB); az eredeti f0 relatív alakja az RVC-nek (kísérlet, nagy kockázat);
  szó-szintű javítás (a hibás szót újragenerálni egy egész klip eldobása helyett).
