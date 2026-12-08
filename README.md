# tf2hu – Team Fortress 2 magyar szinkron

Cél: a TF2 teljes angol hanganyagának jó minőségű, autentikus magyar szinkronja, amely megőrzi az eredeti karakterek lelkét, hangulatát és dinamikáját
(prozódia, időzítés, humor, hangszín).

## Folyamatábra (az extrakciótól a telepítésig)

![A teljes pipeline az extrakciótól a telepítésig](docs/img/pipeline.png)

Jelmagyarázat: zöld = kész, sárga = fut, szürke = hátra (a kép forrása: [`docs/pipeline.mmd`](docs/pipeline.mmd), Mermaid; újrarenderelése Playwrighttal PNG-be, ld. `docs/ENVIRONMENT.md`).

A repó csak a szerzői kódot, a fordítási korpuszt (`translation/*.tsv`) és a szabályokat tartalmazza. Minden letöltött, kinyert, tanított vagy generált adat a repón
kívül van (`common/paths.py`, `TF2HU_DATA`, alapértelmezés `/data/project/tf2hu`).

**A repó gyökere** csak belépési pontokat tartalmaz: `README.md`, `AGENTS.md`, `rebuild.sh` (újraépítés), `review.sh` + `review.html` (értékelő dashboard), `gpu.sh` (a GPU-sor: `status|pause|resume`);
a kód a `common/`, `mapping/`, `pipeline/`, `run/`, `dashboard/`, `tests/` alatt, a függőséglisták a `requirements/` alatt vannak.

**Dokumentáció:** [docs/REBUILD.md](docs/REBUILD.md) (újraépítés a nulláról) · [docs/ENVIRONMENT.md](docs/ENVIRONMENT.md) (verziók, modellek, fájlhelyek, az audio.cpp build) ·
[docs/DECISIONS.md](docs/DECISIONS.md) (owner döntések és mérési tanulságok) · [docs/DONE.md](docs/DONE.md) (kész feladatok) · `agent/STATE.md` (pillanatnyi munkaállapot).

## Aktuális állapot (2026-12-08)

A TTS-szintézis, a hibajavítás és az első RVC-konverzió az owner v1-es review-ja előtt elkészült. Azóta a **review v2** fut: az LLM egy teljes sor-átnézést végzett
(érzelem-tagek, Drama 3-barát szavak, hosszra illesztett rövidítés; spec: `agent/tasks/emotion-tags-02.md`), majd **egyetlen, folytatható GPU-sor** (`run/gpu_queue.sh`, vezérlés: `./gpu.sh`)
újragenerálja a változott sorokat (klipenként 3 Drama 3 változat), új RVC-modelleket tanít, és végigviszi a hangot az izolátoron és a masteringen. **A dashboardot csak az owner kérésére indítjuk**
(`./review.sh start`, csak az LLM indíthatja); a végső minőségellenőrzést az owner ott végzi a lánc legvégén.

| Szakasz | Állapot |
|---|---|
| Sor-átnézés (LLM): 4109 átírt sor, `changed_ids_full.txt` = 5497 azonosító; hivatalos TF2-szószedet, EN↔HU érzelemmérő | **kész, alkalmazva** |
| `bulk1`: 3 új Drama 3 változat a változott klipekre (17/17 beszélő) | **kész** |
| RVC-tanítás: 26 aktív modell (8 egyedi beszélő + a 9 zsoldos **külön ember- és robotmodellje**, 18 db; a 9 régi, közös zsoldosmodell a lemezen marad, a konverzió már nem használja), pitch-hangolás | **kész** (2026-12-06) |
| `round2`: a 5497 átírt sor újragenerálása (3 változat) → RVC → izolátor → mastering beszélőnként | **fut, jelenleg szünetel** – 8/17 beszélő kész (administrator, blutarch, bombinomicon, demoman, engineer, heavy, mann_brothers, medic; 2626 klip az 5497-ből), a `merasmus` következik, a hátralévő beszélők már a **V2 modellel és az audio.cpp v0.9.7-tel** készülnek |
| `extra`: +2 változat az összes többi klipre (3679 klip) | hátra |
| RVC + izolátor mind a 17 beszélőre az új modellekkel, `candidates`, `master` (`out/preview/src_v11`, **játékcsomag nélkül**), `measure`, `verify` | hátra |
| Végső QA az owner által a dashboardon | hátra (a sor végén) |
| Mastering a teljes anyagon, kódolás, **telepítés a játékba** | owner jóváhagyás kell; nem része a sornak |

A GPU-sor hátralévő futásideje ~35–40 óra (a mért tempó ~22 mp/klip a `round2`-ben). A sor `./gpu.sh status` paranccsal kérdezhető; **szüneteltetés és folytatás csak az owner szavára** (`./gpu.sh pause` / `resume`):
a leállítás biztonságos, a félbemaradt klipeket visszaállítja (`restore_missing`), a folytatás onnan megy tovább. A klipazonosító-listák (`state/bulk_regen*/`, `state/extra_variants/`) az első írás után **fagyottak**:
a sor szövege futásidőben olvasódik, de a `rule` oszlopot ilyenkor tilos átírni.

**Modellek és verziók (2026-12-08, a legfrissebbre állítva, a régiek törölve):** Drama 3 GGUF **V2** (`Jmica/Drama-3-GGUF` @060acc8, a fishaudio 10-29-i checkpointja; a V1 törölve), audio.cpp **v0.9.7** (`b913f2e`), RVC `81eed5e` (az `origin/main` csúcsa, a 2.3.260718 címkénél újabb), Rubber Band 4.0.0 és az Inworld izolátor a legutóbbi kiadáson. **Mindkét új Drama 3-komponens a sor indulásakor fut először GPU-n** (A/B nem készült: az owner kihagyta); ha elromlik, a sor megáll, a visszaút a v0.9.6 újrafordítása és a V1 letöltése. A magyar kiejtés javulása nem várható, a megbízhatóságé (kevesebb néma/kifutó take) igen; részletek: [docs/RESEARCH-2026-12.md](docs/RESEARCH-2026-12.md). Mérők: a kapu a Whisper-hu, mellé került a `BuzzASR/hungarian` és a `Canary-1b-v2` mint második és harmadik vélemény; az UTMOSv2-t elvetettük, a ReDimNet2+ kiértékelés nélkül eltávolítottuk (az ECAPA a kapu).

**A hivatalos angol szöveg forrása:** az `state/english.tsv` egy **Whisper-átirat, és hibázik** (mért példa: `soldier_trade_12` = „all mine”, nem „Oh, man!”). A játék valódi szövege
a `tf2_misc_dir.vpk` `scripts/game_sounds_vo_phonemes.txt` `PLAINTEXT` blokkjaiban van (`run/tf2_phonemes.py` → `state/tf2_phonemes_en.tsv`, 5686 sor, a beszédsorok ~43 %-a; az MvM, compmode és items hangoknak nincs bejegyzésük).
Fordítást a Whisper-angol alapján javítani tilos. Gépi ellenőrző: `run/tf2_line_audit.py` → `state/review/line_audit.tsv` (3899 vizsgált sor, 438 jelölt; a hivatalos névhiány-jelölt a legmegbízhatóbb). A jelöltek átnézése egy későbbi, kis javítókörben történik, nem a futó `round2` alatt.

**Hangerő (szabály a végső buildre):** minden dubolt klip integrált hangerejének (ebur128 LUFS) az angol eredetivel kell egyeznie, klipenként eltérő gainnel; ezt a mastering végzi (tiszta gain, ±24 dB clamp, `alimiter`, −1 dBTP true-peak plafon).
**Ezt a lépést nem hagyjuk ki a végső buildből.** A keep-original (angol) klipek byte-azonosak, ők a hangerő-referenciák. Az RVC-takes átlagosan ~2,7 dB-lel halkabbak az angolnál, a mastering mediánja ~+2,4 dB.

**Ismert hibás sorok:** a Drama 3 egyes sorokat nem tud kimondani (`generation_limit_reached`, „ended before producing an audio frame”; pl. ENGIN-0483): ezek a `round2`/`extra` után a `verify` lépésben derülnek ki, és kézi javítást kapnak.
Nyitott fordítási tétel: SPY-0261 (angolul sikoly, magyarul mondat; helyes megoldás `rule=rvc_only`, de a fagyott listák miatt a sor végén).

## Egy kattintásos újraépítés (friss gép, frissen klónozott repó)

```bash
./rebuild.sh --list        # a lépések és a becsült idők
./rebuild.sh --dry-run     # kiírja a parancsokat, nem futtat semmit
./rebuild.sh               # prerequisite-ellenőrzés -> környezetek -> audio.cpp build -> letöltések -> adatok -> RVC-tanítás -> TTS -> javítás
./rebuild.sh --through package            # tovább: RVC-konverzió, mastering, kódolás
./rebuild.sh --install --yes              # a játékmappába is telepít (csak kifejezett kérésre)
```

Folytatható és idempotens. **Őszintén:** a `check`, a `--list` és a `--dry-run` tesztelt, de a teljes újraépítés nulláról még nem futott végig; az eredmények GPU-s számítások miatt nem bitre azonosak.
A `rebuild.sh` a review v2 előtti láncot írja le (egy modell/beszélő, nincs külön robotmodell, nincs `gpu_queue`): a mostani állapotot a `run/gpu_queue.sh` fejléce írja le. Részletek: [docs/REBUILD.md](docs/REBUILD.md).

## Pipeline

```
I. extrakció → II. RVC-tanítás (26 modell: ember + robot) → III. Drama 3 TTS + Whisper-kapu → javítás
   → [review v2: sor-átnézés → 3 Drama 3 változat/klip (bulk1, round2, extra)] → IV. RVC-konverzió → V. isolator → VI. mastering → (kódolás → telepítés, owner)
                                                         │
          javítás: csendvágás → két-ASR besorolás ┬─ kiejtési hiba (egy magyar szó angolos közelítéssel) ─→ F5-TTS (anyanyelvi referencia, több seed)
                                                  ├─ csendvágott klip ─→ SOHA nem F5, csak vágás
                                                  └─ minden más hiba (hallucináció, hurok, lenyelt/extra szó, ASR-eltérés) ─→ Drama 3 újrapróba (≤ 5 kör)
                                                 klipenként mindig a Whisper szerint jobb take marad (a régi a `_takes/`-ben)
```

A review v2-ben **az F5 megszűnt**: a javító körök 3 Drama 3 jelöltet (3 seed) készítenek; a másodszor is elutasított klipnél az LLM szószintű átfogalmazást ír (`reword`), és az „érzelemszegény” klipekhez 3 tagvariációt.
A stratégia és az owner döntések indoklása: [docs/DECISIONS.md](docs/DECISIONS.md). Röviden: a Horseman, Monoculus, robotok és sfx klipjei változatlanul települnek, a hosszabb klipek ≤ +20 %-kal gyorsulnak az eredeti hosszra,
a lecserélt VO a hivatalos szervereken is működik (`tf/custom`), az RVC-kapu ki van kapcsolva, a végső minőségellenőrzés **emberi**, a dashboardon.

## Futtatási szabályok (kötelezőek minden GPU/CPU-s feladatra)

1. **Egy GPU-s lépés egyszerre** (egy 24 GB-os kártya, ~23,5 GB használható): a helyi Qwen `llama-server` a kártyát ~24 GB-tal foglalja, ezért a GPU-sor csak akkor fut, ha a Qwen nem fut; a Qwent csak az owner indítja és állítja le.
2. Mért VRAM-igények: Drama 3 `cpu_expert_layers=14` (a BF16 embed/fej profil alapértéke, `pipeline/drama3_adapter.py`), mért ~20,5–21 GB (**egyedül** fut), Whisper large-v3 ~5,6 GB batch 8 (3 shard), RVC-tanítás ~10–11 GB/folyamat (2 párhuzamos), RVC-konverzió ≤ ~11 GB,
   **RVC-sweep csúcs ~13 GB** → **két RVC-sáv nem fér el** (CUDA OOM, mérve 2026-11-27): `RVC_LANES=1`.
3. CPU: 16 mag. A háttérfutások `nice -n 15`-tel indulnak, és a CPU-terhelés nem megy a magok száma fölé: **az asztal reagálóképessége számít**.
4. Ugyanazt a beszélőt/klipet soha nem dolgozhatja két folyamat; a hosszú futásokat `setsid nohup`-pal indítjuk.
5. A futtatók folytathatók: megszakítás után újraindítva a kész munkát kihagyják; a retake által félretett klipekhez `python -m run.restore_missing --all`.

## Adatelrendezés (`TF2HU_DATA`, alapértelmezés `/data/project/tf2hu`)

| Könyvtár | Tartalom |
|---|---|
| `thirdparty/` | környezetek (`venv`, `rvc_env`, `alt_tts_env`, `gate_env`, `isolator_env`, `piper_env`; opcionálisan `pw_env` + `pw_browsers`), modellek (`audeering-emotion/`, `drama3-gguf/`, `voice-isolator/` …), az audio.cpp build, cache-ek, `tmp/` |
| `input/` | az eredeti angol VO, bájtra azonos a VPK-val (12 728 fájl) |
| `rvc/dataset/`, `rvc/models/` | beszélőnkénti tanítóadat (a 9 zsoldosnál `<név>_human` / `<név>_robot` szétválasztva); a kész modellek (`model.pth`, `index.faiss`, `provenance.txt`) |
| `tts/<beszélő>/` | a magyar klipek (az érvényes take); a régebbi take-ek: `_takes/<klip>.attempt<N>.wav` |
| `converted/`, `final/`, `mastered/` | RVC-kimenet; isolator-kimenet; masterelt klipek |
| `out/preview/` | a dashboard hangja: `src_current` → `src_v11` (masterelt WAV-ok), a jelöltek (`candidates/`); játékcsomag **nincs** |
| `state/` | gépi állapot: `lines.tsv` (per-sor tábla), `english.tsv` (Whisper), `tf2_phonemes_en.tsv` (hivatalos angol), `gpu_queue/` (a sor jelzői, `status.json`), `bulk_regen*/`, `extra_variants/` (fagyott klipid-listák), `rvc_params/`, `review/` (SQLite, `emotion/`, `emotion_meter.tsv`, `line_audit.tsv`, `fix_work/`, `candidates.json`), `log.txt` |
| `dotnet-artifacts/` | a dashboard build-kimenete (a repóba nem kerül) |

Mentés nincs: a 2026-12-02-i másolatot (`/project/tf2hu-backup`) az owner kérésére töröltük (2026-12-08). Lemezhely (2026-12-08): a `/data` ~83 %-on áll (~97 GB szabad), a `/project` partíción ~335 GB szabad; a további takarítási lehetőségeket a sor és az ellenőrzések után lehet értékelni.

A TF2 helyét a kód a Steam `libraryfolders.vdf`-ből találja meg (`paths.game_root()`; `TF2HU_GAME`, `TF2HU_STEAM_VDF` felülírja). A játék fájljai csak olvashatók; kizárólag a végső `tf/custom/tf2hu_hungarian_vo` overlay telepíthető.

## Kód-térkép

| Terület | Modulok |
|---|---|
| Alap | `common/paths.py` (minden útvonal), `common/tts_lexicon.py`, `run/bootstrap.py` (hash-pinelt letöltések), `run/audiocpp_pins.py`, `run/{rvc,alt_tts,gate,isolator,piper}_env.py`, `run/build_audiocpp.sh`, `rebuild.sh`, `requirements/*.txt` |
| I. extrakció, adat | `mapping/{extract_audio,roster,lines,asr_english,rvc_dataset}.py`, `mapping/{nonspeech_rules,tts_lexicon,speech_overrides,keep_original,tf2_glossary_hu}.tsv`, `translation/*.tsv` |
| II. RVC-tanítás | `run/{rvc_step,rvc_train,rvc_split_datasets,robot_params,pitch_plan,pitch_tune}.py`, `run/rvc_all.sh`, `run/rvc_status.py` |
| III. TTS | `pipeline/{drama3_adapter,drama3_binding,drama3_tags,sentence_tags,synthesis_request,take_lineage,two_voice}.py`, `run/{tts_batch,tts_verify,tts_missing,tts_inputs}.py`, `run/tts_all.sh` |
| Javítás | `pipeline/{gap_compact,pron_class,fallback_tts}.py`, `run/{pron_check,fallback_run,make_native_refs,reeval_verify,restore_missing}.py`, `run/{repair_all,fix_loop,native_f5,finish_repairs,resume_repairs}.sh` (a F5-javító lánc a review v2 előtti) |
| Review v2: sor-átnézés, ellenőrzők | `run/emotion_tags.py` (chunkok `tempo` oszloppal, `prep`/`apply`), `run/line_rules.py`, `run/tf2_glossary.py`, `run/tf2_phonemes.py`, `run/tf2_line_audit.py`, `run/d3_lexicon.py`, `run/emotion_meter.py` (CPU, EN↔HU különbség), `run/emotion_cues.py`, `run/word_flags.py`, `run/voice_metrics.py` |
| Mérők (2026-12 bővítés) | `run/asr_alt.py` (második magyar ASR: `BuzzASR/hungarian`, ugyanaz a felület, mint `tts_verify.whisper_transcriber`), `run/asr_canary.py` (harmadik: `nvidia/canary-1b-v2`, külön `thirdparty/canary_env` NeMo-környezet; a sima Whisper-nél nem egyértelműen jobb, harmadik véleménynek), `pipeline/speaker_embed_redimnet.py` + `pipeline/redimnet2_vendor/` (ReDimNet2+ beszélő-hasonlítás az ECAPA mellé, összehasonlító CLI a saját adatainkon); a döntési szabály: új mérő csak akkor kerül a kapuba, ha a saját klipjeinken mérve egyértelműen jobb (az UTMOSv2 ezen elbukott és törölve, a ReDimNet2+ kiértékelés nélkül eltávolítva) |
| Meghallgatás | `run/round2_listen.py` (beszélőnként N véletlen klip: eredeti angol, majd A/B/C) |
| Review v2: a GPU-sor | `run/gpu_queue.{py,sh}` (`./gpu.sh`), `run/apply_review.{py,sh}` (javítókör: Drama 3 jelöltek → RVC → izolátor → mastering), `run/reconvert_candidates.py`, `run/review_ready.py`, `run/review_en.py`, `run/preview_master.py` |
| IV–VI | `pipeline/{rvc_convert,rvc_batch,rvc_sweep,rvc_seed,rvc_gate,speaker_sim,voice_isolator,mastering,master_gate,encode_final}.py`, `run/install_dub.py` |
| Értékelő dashboard | `dashboard/` (ASP.NET Core MVC + SQLite), `review.html`, `review.sh` |
| Elavult (a `gpu_queue` leváltotta, törlés nem történt) | `run/to_rvc{,_supervisor}.sh`, `run/to_rvc_status.py`, `run/{after_bulk,after_bulk2,after_chain,bulk_regen,bulk_regen2,extra_variants,finish_all,gpu_chain}.sh`, `run/scan_f5.sh` |

## Parancsok

```bash
./gpu.sh status                                                   # a GPU-sor állapota (lépés, egészség, idő); pause/resume csak az owner szavára
grep -E "START|DONE|FAILED|PAUSED" /tmp/gpu_queue.log | tail      # a sor naplója (újraindítás után kiürülhet)
python -m run.restore_missing --all                              # félbehagyott retake után: hiányzó klipek visszaállítása
python -m run.tf2_phonemes && python -m run.tf2_line_audit        # hivatalos angol szöveg + EN/HU eltérés-szűrő
python -m run.bootstrap --check                                  # függőségek hash-ellenőrzése
python -m mapping.lines --check                                  # a `state/lines.tsv` és a `translation/*.tsv` egyezése
python -m pytest -q tests                                        # 509 egységteszt (a projekt-venv Pythonjával)
```

A watchdog (opencode-automatizmus, 30 perc) a `./gpu.sh status`-ból olvas, nem a dashboardból, és hiba esetén a `/tmp/gpu_watchdog_alert.log`-ba ír.

### Értékelő dashboard (ASP.NET Core MVC + SQLite)

```bash
./review.sh start|stop|restart|status|build    # NEM indul magától: csak akkor indítjuk, ha az owner review-zni akar
```

`http://127.0.0.1:8765/` (csak loopback). Klipenként külön lejátszó (eredeti, TTS, RVC-zett, isolator-ozott, masterelt), **A/B/C változatok**, mérőszámok (Whisper, időzítés, RVC-hasonlóság, vékonyság, érzelem-, szókockázat-jelzők),
angol és magyar átiratok, szűrők, **élő állapot** fül (GPU-sor). Elfogad / elutasít + megjegyzés + okcímkék a `state/review/review.db` SQLite-ba kerül; billentyűparancs nincs. A build a `$TF2HU_DATA/dotnet-artifacts` alá kerül (.NET 10 SDK kell).

Minden módosítás azonnal mentődik; a döntés később átírható. Állapotok: 🟢🔒 **végleges** (zárolt), 🔵 **elfogadott – véglegesítésre vár**, 🟡 **javítva – újrahallgatandó**, 🔴 elutasított, nem értékelt.
**Véglegesíteni csak az LLM tud** (`python -m run.apply_review finalize --speaker X`), egy review-hullám lezárása után, az owner jelentésére; ez rögzíti a SHA-256 lenyomatot (`finals` tábla), a szerver a véglegesítettre küldött módosítást 409-cel utasítja el.

### A review alkalmazása (elutasítások → javítás)

```bash
bash run/apply_review.sh <beszélő>   # GPU kell; a GPU-sort előbb szüneteltetni (./gpu.sh pause)
```

A megjegyzések osztályai (`run/apply_review.py`): „maradjon az (eredeti) angol” → `keep_original` (`rule=copy`, byte-azonos másolat); „drama 3” / tag / érzelem / „nem kiabál” / „újra kell generálni” → új Drama 3 jelöltek
(klipenként 3, 3 seeddel; a másodszori elutasításnál `reword`: az LLM szószintű átfogalmazást ír a `fix_work/<sp>.r<N>.text_overrides.tsv`-be). A Whisper-ítélet, a hossz és a **vékonyság-mérték** (300 Hz alatti energiaarány) alapján a legjobb kerül be,
a régi take a `_takes/review/` alá; az érintett klipek RVC-újrakonvertálása, a javítás a `fixes` táblába kerül (sárga jelzés). **Az elfogadott klipekhez a folyamat soha nem nyúl.**

Python: a projekt-venv (`thirdparty/venv/bin/python`), a Whisper/RVC/torch-os lépések `thirdparty/rvc_env/bin/python`, az F5 `alt_tts_env`, a hasonlóság `gate_env`, az isolator `isolator_env`.
Modulként, a repó gyökeréből futtatunk (`python -m run.x`); a közös útvonalmodul: `from common import paths`.

## Feladatok (nyitott munka)

Státusz: **kész** / **folyamatban** / **todo**. A régebbi, kész sorok a [docs/DONE.md](docs/DONE.md)-ben vannak.

| # | Mit | Státusz |
|---|---|---|
| G.1 | A GPU-sor végigfuttatása: `round2` (8/17 kész) → `extra` → RVC + izolátor → `candidates` → `master` → `measure` → `verify` (`./gpu.sh`) | **folyamatban** (szünetel) |
| G.2 | `verify` utáni hiánylista: a Drama 3 által kimondhatatlan sorok (pl. ENGIN-0483, `generation_limit_reached`), csendes take-ek | todo |
| T.1 | A `line_audit.tsv` jelöltjeinek átnézése és javítása (`--only-ids` + RVC), SPY-0261 `rvc_only`-ra váltása; a hivatalos névhiány-jelöltek (Heavy → Gépágyús …) | todo (a sor után) |
| S.1 | **Végső QA az owner által a dashboardon** (elfogad / elutasít + megjegyzés; az elutasítottakat javítjuk, majd véglegesítés) | todo |
| VI.2–3 | Kódolás az eredeti formátumra (mp3 128 kbps / 22,05 kHz, wav; a `copy` klipek byte-azonosak) és overlay-telepítés `tf/custom/tf2hu_hungarian_vo` alá (`python -m run.install_dub`); **telepítés előtt owner jóváhagyás** | todo (kód kész, valódi adaton nem futott) |
| R.2 | A teljes újraépítés végigfuttatása nulláról egy tiszta gépen; a `rebuild.sh` frissítése a review v2 lépéseire | todo |

## Ismert gyenge pontok és fejlesztési irányok

- A hosszeloszlás: a magyar TTS-klipek jelentős része hosszabb az eredetinél (a review v2 hosszra illesztett rövidítése ezt javítja, a mastering gyorsítása ≤ +20 %), a +20 %-os gyorsítás hallhatóan sietősebb hangot ad.
- Az RVC-minőség beszélőnként eltér: a Pyro, a Mann Brothers és a Bombinomicon kevés adatból tanult; a tanítóklipeken a hangleválasztás nem segít (mérve: a játék eredeti hangjai tiszták, nincs mit kivenni).
- A Whisper-kapu gyenge, a rejtett torzulásokat nem fogja meg; a végső ítélet emberi. Az érzelemmérő (`emotion_meter`) csak **különbségként** (HU–EN) használható, nem abszolút jutalomként.
- Az eredeti előadás **prozódiájának** átvitele a magyarra még nincs megoldva. Irányok: időtérképes (Rubber Band `--timemap`) tempó az egyenletes gyorsítás helyett; hangerő-burkoló átvitele (±6 dB); az eredeti f0 relatív alakja az RVC-nek (kísérlet, nagy kockázat);
  szó-szintű javítás (a hibás szót újragenerálni egy egész klip eldobása helyett).
