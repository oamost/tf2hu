# tf2hu – Team Fortress 2 magyar szinkron

Cél: a TF2 teljes angol hanganyagának jó minőségű, autentikus magyar szinkronja, amely megőrzi az eredeti karakterek lelkét, hangulatát és dinamikáját
(prozódia, időzítés, humor, hangszín).

## Folyamatábra (az extrakciótól a telepítésig)

![A teljes pipeline az extrakciótól a telepítésig](docs/img/pipeline.png)

Jelmagyarázat: zöld = kész, sárga = fut, szürke = hátra (a kép forrása: [`docs/pipeline.mmd`](docs/pipeline.mmd), Mermaid; újrarenderelése Playwrighttal PNG-be, ld. `docs/ENVIRONMENT.md`). A lánc hibatűrően fut az RVC-konverzióig (`run/to_rvc_supervisor.sh`), onnan a lépések az owner jóváhagyásával indulnak.

A repó csak a szerzői kódot, a fordítási korpuszt (`translation/*.tsv`) és a szabályokat tartalmazza. Minden letöltött, kinyert, tanított vagy generált adat a repón
kívül van (`common/paths.py`, `TF2HU_DATA`, alapértelmezés `/data/project/tf2hu`).

**Hol tartunk (2026-12-02):** a magyar TTS, az RVC-konverzió és a minőségjavítás kész, az owner v1-es review-ja után a **review v2** fut: az LLM
egy teljes sor-átnézést végez (érzelem-tagek, Drama 3-barát szavak, hosszra illesztett rövidítés; `agent/tasks/emotion-tags-02.md`), utána egyetlen
GPU-sor (`run/gpu_queue.sh`, `./gpu.sh`) újragenerálja a változott sorokat (3 Drama 3 változat/klip) és végigviszi a pipeline-on. A GPU-s lépések
**a legvégére maradnak**: a helyi Qwen (llama-server) foglalja a kártyát, az owner jelére állítjuk le. A végső minőségellenőrzést az owner a
`./review.sh` dashboardon végzi.

**A repó gyökere** csak belépési pontokat tartalmaz: `README.md`, `AGENTS.md`, `rebuild.sh` (újraépítés), `review.sh` + `review.html` (értékelő dashboard), `gpu.sh` (a review v2 GPU-sor: `status|pause|resume`); a kód a `common/`, `mapping/`, `pipeline/`, `run/`, `dashboard/`, `tests/` alatt, a függőséglisták a `requirements/` alatt van.

**Dokumentáció:** [docs/REBUILD.md](docs/REBUILD.md) (újraépítés a nulláról) · [docs/ENVIRONMENT.md](docs/ENVIRONMENT.md) (verziók, modellek, fájlhelyek, az audio.cpp build) ·
[docs/DECISIONS.md](docs/DECISIONS.md) (owner döntések és mérési tanulságok) · [docs/DONE.md](docs/DONE.md) (kész feladatok) · `agent/STATE.md` (pillanatnyi munkaállapot).

## Egy kattintásos újraépítés (friss gép, frissen klónozott repó)

```bash
./rebuild.sh --list        # a lépések és a becsült idők
./rebuild.sh --dry-run     # kiírja a parancsokat, nem futtat semmit
./rebuild.sh               # prerequisite-ellenőrzés -> környezetek -> audio.cpp build -> letöltések -> adatok -> RVC-tanítás -> TTS -> javítás
./rebuild.sh --through package            # tovább: RVC-konverzió, mastering, kódolás
./rebuild.sh --install --yes              # a játékmappába is telepít (csak kifejezett kérésre)
```

Folytatható és idempotens. **Őszintén:** a `check`, a `--list` és a `--dry-run` tesztelt, de a teljes újraépítés nulláról még nem futott végig, az `audio.cpp` új gépi fordítása és a 9–13. lépés
(RVC-konverzió, mastering, kódolás, telepítés) valódi adaton még nem futott; az eredmények GPU-s számítások miatt nem bitre azonosak. Részletek: [docs/REBUILD.md](docs/REBUILD.md).

## Aktuális állapot (2026-11-27, ~11:30)

A magyar TTS szintézis és a **teljes minőségjavítás kész** (11 668 / 11 669 klip; az ENGIN-0483 sort a motor nem tudja kimondani). **Az RVC-konverzió kész** (hibatűrő láncban futott: `run/to_rvc_supervisor.sh`), a végső QA az owner review-hullámaiban zajlik.

| Lánc | Állapot |
|---|---|
| 1 TTS szintézis (Drama 3, 17 beszélő) | kész |
| 2 Whisper-érthetőségi kapu (hosszfüggő küszöb) | kész, 11 668 klip |
| 3 Csendvágás (≥ 0,5 s belső csend → 0,35 s) | kész, 1581 klip |
| 4 Hibabesorolás (generikus + magyar finomhangolt Whisper) | kész (a végén újra lefutott) |
| 5 F5-TTS javítás (anyanyelvi referencia, 4 + 1 seed) | kész |
| 6 Drama 3 újrapróba (friss seed, 5 kör) | **kész, mind az 5 kör** |
| 7 RVC-konverzió (sweep + konverzió, **kapu nélkül**) | **kész (17/17)** |
| 8 Mastering (gyorsítás ≤ +20 %) | kód kész, a teljes anyagon nem futott |
| 9 Kódolás és telepítés | kód kész, a játékmappába még nem írtunk |

**Minőség** (Whisper-kapu szerint jó klip): **80,6 %** (9408 / 11 668, ebből 1155 a magyar ASR által elfogadott „zajos” klip; a 4. kör előtt 76,3 %). A végleges hang forrása: Drama 3 88 %, F5 12 %.
A hosszeloszlás (a magyar klip hossza / az eredeti): ~52 % hosszabb az eredetinél, ~22 % ≥ 15 %-kal rövidebb; a hosszabbakat a mastering gyorsítja.
Az owner meghallgatta a heavy, scout és soldier RVC-kimenetét: **mind kiváló**. A Whisper-alapú RVC-kapu ezért **ki van kapcsolva** (a WER-ítéletei hamis elutasítások voltak: a hasonlóság és az f0 jó volt, a Whisper nem ismerte fel a konvertált hangot).

**Az RVC-szakasz tanulságai (2026-11-27):**
- A 913 nem-beszéd `rvc_only` klip közül 584-nek **üres az azonosítója** a `lines.tsv`-ben: az `rvc_batch` és a `mastering` csendben kihagyta őket. Javítva: stabil `NS-<sha1(út)[:10]>` azonosító (`run/tts_batch.py: row_key`).
- Két párhuzamos RVC-sáv **CUDA OOM-ot** okozott (a sweep csúcsa ~13 GB a Whisperrel együtt); az `rvc_sweep` mostantól nem ír paraméterfájlt, ha egy rácspont sem konvertálta le a klipek ≥ 90 %-át. Az alapérték: **egy sáv** (`RVC_LANES=1`).
- A sweep (8 rácspont × 40 klip, pitch-becslés) **marad**: a maximális minőség a cél, a sweep nem kapu.
- A `gap_compact` nem hasal el, ha az archív take neve foglalt (`-k` utótag).

**Következő lépések:** az RVC-lánc befejezése (`state/to_rvc/FINISHED`, `SUMMARY.txt`) → voice isolator csak akkor, ha mérhetően javít → mastering → kódolás → **telepítés a játékba (owner jóváhagyás után)** → végső QA az owner által a dashboardon.

**Hangereő (owner-megfigyelés 2026-11-29, a preview mod alapján):** az RVC-konvertált magyar takes **átlagosan halkabbak az angol eredetinél** — 11 313 beszédklipen mért magyar–angol RMS-különbség mediana **−2,7 dB**, miközben a takes csúcsterhelése ~0,99 (a „halk” hatást a nagy csúcs/átlag-arány adja). **Szabály a végső buildre:** minden dubolt klip integreált hangerejének (ebur128 LUFS) az angol eredetivel kell egyeznie, klipenként eltérő gain-értékkel — ezt a mastering (VI.1) pontosan így csinálja (tiszta gain, ±24 dB clamp, `alimiter`, −1 dBTP true-peak plafon), **ezt a lépést ne hagyjuk ki a végső buildből**; a keep-original (angol) klipek byte-azonosak, ők a hangerő-referenciák. A preview pakk (`out/preview/tf2hu_hungarian_vo`) klipenkénti LUFS-matchtel készül: median gain **+2,40 dB** (p90 +5,20), limiter 10 473 klipen, matchelés után a |magyar–angol LUFS| különbség mediana 0,6 dB (100-klipes mintán 0,5 dB), true peak mindenhol ≤ −1,0 dBTP (forrás: `out/preview/src_matched`; szkript és gain-tábla: `out/preview/match_loudness.py`, `out/preview/matched_gains.tsv`). Ismert hibaállomány: **5 gyakorlatilag csendes take** (sikertelen TTS-kimenet: SCOUT-0676, SCOUT-1081, SCOUT-0534, MEDIC-0416, MERAS-0128) + az **ENGIN-0483** hiányzik a pakkból — ez a 6 sor a játékban csendes (vagy MVM-nél angol) lesz; javítandó a következő GPU-s szabad ablakban.
## Pipeline

```
I. extrakció → II. RVC-tanítás (17 modell) → III. Drama 3 TTS + Whisper-kapu → javítás → IV. RVC-konverzió (sweep + batch, kapu nélkül) → (V. isolator) → VI. mastering → kódolás → telepítés
                                                         │
          javítás: csendvágás → két-ASR besorolás ┬─ kiejtési hiba (egy magyar szó angolos közelítéssel) ─→ F5-TTS (anyanyelvi referencia, több seed)
                                                   ├─ csendvágott klip ─→ SOHA nem F5, csak vágás
                                                   └─ minden más hiba (hallucináció, hurok, lenyelt/extra szó, ASR-eltérés) ─→ Drama 3 újrapróba (≤ 5 kör)
                                                  klipenként mindig a Whisper szerint jobb take marad (a régi a `_takes/`-ben)
```

A stratégia és a döntések indoklása: [docs/DECISIONS.md](docs/DECISIONS.md). Röviden: nincs kézi meghallgatás (automatikus kapuk), nincs pilot (a teljes halmazon dolgozunk), a Horseman, Monoculus,
robotok és sfx klipjei változatlanul települnek, a hosszabb klipek ≤ +20 %-kal gyorsulnak az eredeti hosszra, és a lecserélt VO a hivatalos szervereken is működik (`tf/custom`). Az **RVC-kapu ki van kapcsolva** (owner döntés 2026-11-27: a hallgatás szerint minden klip jó); a végső minőségellenőrzés **emberi**, a dashboardon (`./review.sh`), a lánc legvégén.

## Futtatási szabályok (kötelezőek minden GPU/CPU-s feladatra)

1. **A hardvert ki kell használni.** GPU-s lépés előtt `nvidia-smi`: a VRAM-ot ~22–23 GB-ig, a GPU-t ~100 %-ig kell tölteni; ha egy folyamat kevesebbet használ, **több párhuzamos folyamatot** indítunk (beszélő- vagy klip-szeletek szerint).
2. Mért VRAM-igények (24 GB-os kártya, ~23,5 GB használható): Drama 3 `cpu_expert_layers=10` ~21 GB (**egyedül** fut; 8 réteg OOM-határ, két folyamat nem fér el), Whisper large-v3 ~8,4 GB batch 16 / ~5,6 GB batch 8 (**3 párhuzamos shard**),
   F5-TTS ~1,4 GB (**8 párhuzamos folyamat**, CPU-kötött; a Drama 3 mellett is elfér), RVC-tanítás ~10–11 GB/folyamat (2 párhuzamos), RVC-konverzió ≤ ~11 GB, **RVC-sweep csúcs ~13 GB** (Whisper + RVC-hívás együtt) → **két RVC-sáv nem fér el** (OOM, mérve 2026-11-27), speaker-sim < 1 GB.
3. CPU: 16 mag. A háttérfutások `nice -n 15`-tel indulnak, és a CPU-terhelés nem megy a magok száma fölé: **az asztal reagálóképessége számít** (az F5 12 folyamattal akasztotta az asztalt, 8-cal nem).
4. Több folyamatnál ugyanazt a beszélőt/klipet soha nem dolgozhatja két folyamat (`--speakers`, `--skip-existing`, a beszélők szétosztása); a hosszú futásokat `setsid nohup`-pal indítjuk.
5. A futtatók folytathatók: megszakítás után újraindítva a kész munkát kihagyják; a retake által félretett klipekhez `python -m run.restore_missing --all`.

## Adatelrendezés (`TF2HU_DATA`, alapértelmezés `/data/project/tf2hu`)

| Könyvtár | Tartalom |
|---|---|
| `thirdparty/` | környezetek (`venv`, `rvc_env`, `alt_tts_env`, `gate_env`, `isolator_env`, `piper_env`; opcionálisan `pw_env` + `pw_browsers` a dashboard böngészős teszteléséhez), modellek, az audio.cpp build, cache-ek, `tmp/` |
| `input/` | az eredeti angol VO, bájtra azonos a VPK-val (12 728 fájl) |
| `rvc/dataset/`, `rvc/models/` | beszélőnkénti tanítóadat; a 17 kész RVC-modell (`model.pth`, `index.faiss`, `provenance.txt`) |
| `tts/<beszélő>/` | a magyar klipek (az érvényes take); a régebbi take-ek: `_takes/<klip>.attempt<N>.wav` |
| `converted/`, `final/`, `mastered/`, `pack/` | RVC-kimenet; isolator-kimenet; masterelt klipek; az eredeti formátumú telepíthető csomag (`pack/sound/vo/…`) |
| `state/` | gépi állapot: `lines.tsv` (per-sor tábla), `english.tsv`, `tts_verify/`, `gap_compact/`, `pron_check/`, `fallback_run/`, `fallback_ref/`, `lineage/`, `mastering/`, `master_gate/`, `rvc_*` (`rvc_params/`, `rvc_sweep/`, `rvc_batch/` a konverzió sidecarja), `to_rvc/` (a lánc jelzőfájljai), `review/` (a dashboard SQLite-ja és exportjai), `pause/`, `log.txt` |
| `dotnet-artifacts/` | a dashboard build-kimenete (a repóba nem kerül) |

A TF2 helyét a kód a Steam `libraryfolders.vdf`-ből találja meg (`paths.game_root()`; `TF2HU_GAME`, `TF2HU_STEAM_VDF` felülírja). A játék fájljai csak olvashatók; kizárólag a végső `tf/custom/tf2hu_hungarian_vo` overlay telepíthető.

## Kód-térkép

| Terület | Modulok |
|---|---|
| Alap | `common/paths.py` (minden útvonal), `run/bootstrap.py` (hash-pinelt letöltések), `run/audiocpp_pins.py`, `run/{rvc,alt_tts,gate,isolator,piper}_env.py`, `run/build_audiocpp.sh`, `rebuild.sh`, `requirements/*.txt` |
| I. extrakció, adat | `mapping/{extract_audio,roster,lines,asr_english,rvc_dataset}.py`, `mapping/nonspeech_rules.tsv`, `translation/*.tsv` |
| II. RVC-tanítás | `run/{rvc_step,rvc_train}.py`, `run/rvc_all.sh`, `run/rvc_status.py` |
| III. TTS | `pipeline/{drama3_adapter,drama3_binding,drama3_tags,synthesis_request,take_lineage,two_voice}.py`, `run/{tts_batch,tts_all.sh,tts_verify,tts_missing}.py` |
| Javítás | `pipeline/{gap_compact,pron_class,fallback_tts}.py`, `run/{pron_check,fallback_run,make_native_refs,reeval_verify,restore_missing}.py`, `run/{repair_all,fix_loop,native_f5,finish_repairs,resume_repairs}.sh` |
| IV–VI | `pipeline/{rvc_convert,rvc_batch,rvc_sweep,rvc_gate,speaker_sim,voice_isolator,mastering,master_gate,encode_final}.py`, `run/install_dub.py` |
| Hibatűrő lánc | `run/to_rvc_supervisor.sh` (újraindítja) → `run/to_rvc.sh` (jelzőfájlok, újrapróbák, beszélőnkénti RVC); állapot: `run/to_rvc_status.py` |
| Monitor, minták | `run/tts_status.py` (kezelőpult), `run/rvc_status.py`, `run/tts_preview.py`, `run/rvc_preview.py` (RVC-klipek lejátszása) |
| Review v2 (sor-átnézés, mérők, GPU-sor) | `run/emotion_tags.py` (chunkok `tempo` oszloppal, `prep`/`apply`), `run/tf2_glossary.py` (hivatalos TF2-szószedet a játék lokalizációjából: `mapping/tf2_glossary_hu.tsv`), `run/d3_lexicon.py` (kiejtési valószínűségek), `run/emotion_meter.py` (CPU-s érzelemmérő: arousal/dominance/valence, EN↔HU különbség, `state/review/emotion_meter.tsv`), `run/preview_master.py`, `run/pitch_plan.py`, `run/pitch_tune.py`, `run/gpu_queue.{py,sh}` (`./gpu.sh status\|pause\|resume`) |
| Értékelő dashboard | `dashboard/` (ASP.NET Core MVC + SQLite), `review.html`, `review.sh` |

## Parancsok

```bash
watch -n 15 /data/project/tf2hu/thirdparty/venv/bin/python -m run.tts_status       # a teljes TTS-lánc egy képernyőn
watch -n 10 /data/project/tf2hu/thirdparty/venv/bin/python -m run.to_rvc_status    # az RVC-konverzió élőben (RUN k/8 = sweep, RUN = konverzió)
python -m run.rvc_preview --no-mvm --speaker heavy -n 10                             # 10 RVC-klip lejátszása (eredeti → TTS → RVC); --exclude, --good-only, --print-only
python -m run.tts_preview --per-speaker 5                                            # beszélőnként 5 minta: eredeti, majd magyar (ffplay)
(setsid nohup bash run/to_rvc_supervisor.sh >> /tmp/to_rvc.log 2>&1 &)               # az RVC-lánc (újra)indítása; folytatható, egy példány (flock)
bash run/repair_all.sh                                                               # a teljes javítási lánc (folytatható)
python -m run.restore_missing --all                                                  # félbehagyott retake után: hiányzó klipek visszaállítása
python -m run.bootstrap --check                                                      # függőségek hash-ellenőrzése
python -m pytest -q tests                                                            # 394 egységteszt (a projekt-venv Pythonjával)
```

**A hibatűrő RVC-lánc** (`run/to_rvc.sh`): a lépések (`repairs`, `restore`, `reeval`, `gap`, `classify`, `calibrate`, `rvc`) jelzőfájlt írnak a `state/to_rvc/` alá, és újraindításkor kimaradnak; minden lépés újrapróbálja magát, a végleg hibás lépést feljegyzi és a lánc megy tovább; az RVC beszélőnként fut (sweep → konverzió; sweep-hibánál alapparaméter), időkorláttal, a hibás beszélők második kört kapnak; a végén `SUMMARY.txt` + `FINISHED`. Naplója: `/tmp/to_rvc.log`. A mastering, kódolás és telepítés **nem** része (owner jóváhagyás kell). `RVC_GATE=1`-gyel az RVC-kapu visszakapcsolható; `RVC_LANES=2` csak a VRAM előzetes mérése után.

### Értékelő dashboard (ASP.NET Core MVC + SQLite)

```bash
./gpu.sh status|pause|resume   # a review v2 GPU-sor (run/gpu_queue.sh): szüneteltetés játékhoz, folytatás onnan, ahol abbamaradt
./review.sh            # egy kattintás: elindítja (és megnyitja a böngészőt), ha fut, leállítja;  start|stop|restart|status|build
```

`http://127.0.0.1:8765/` (csak loopback). Klipenként külön lejátszó: eredeti, Drama 3 / F5 TTS, RVC-zett, isolator-ozott, masterelt, végleges játékfájl; mérőszámok (Whisper-kapu, 2. ASR, időzítés, csendvágás, RVC-hasonlóság, mastering), angol és magyar átiratok, a TTS-motor (Drama 3 vagy F5 fallback), szűrők (beszélő, motor, Whisper-ítélet, MvM, véletlen minta), **élő állapot** fül (RVC-lánc, GPU). Elfogad / elutasít + megjegyzés + okcímkék a `state/review/review.db` SQLite-ba kerül; az „Elutasítottak exportja” `rejected.tsv`-t és beszélőnkénti id-listát (`rejected_<beszélő>.txt`, `--only-ids`) ír, ezekből indítható a javítás. Billentyűparancs nincs. A build a `$TF2HU_DATA/dotnet-artifacts` alá kerül (.NET 10 SDK kell).

**Minden módosítás azonnal mentődik** (gombok, címkék; a megjegyzés gépelés után 0,7 s-sal), submit nincs; a döntés később átírható. Állapotok: 🟢🔒 **végleges** (véglegesített: zárolt, a dashboardon már nem módosítható; a kártyán zöld doboz mutatja az eredeti kommentet és az alkalmazott javítást), 🔵 **elfogadott – véglegesítésre vár** (a te „Elfogadom”-od; még módosítható), 🟡 **javítva – újrahallgatandó** (az elutasítás megjegyzése alapján alkalmaztuk a javítást; a részleteknél az eredeti komment és az alkalmazott javítás látszik), 🔴 elutasított (javításra vár), nem értékelt. **Véglegesíteni csak az LLM tud** (`python -m run.apply_review finalize --speaker X`), egy review-hullám lezárása után, a te jelentésedre; ez rögzíti a leszállított fájlok SHA-256 lenyomatát (`finals` tábla; `finals-check` ellenőrzi, hogy semmi nem változott), a szerver a véglegesített klipre küldött módosítást 409-cel elutasítja, a javító folyamat pedig sosem nyúl hozzájuk. A listában a **HU** / **EN** jelvény a leszállított hang nyelvét, a 🔒 a véglegesítést jelzi; a véglegesek a „Véglegek mutatása” kapcsolóhoz kötöttek (alapból rejtve; a „Véglegek” szűrő mindig mutatja őket). Visszaállítás csak a te kifejezett kérésedre (`UNFINALIZE_IDS=… run.apply_review unfinalize`).

### A review alkalmazása (elutasítások → javítás)

```bash
setsid nohup bash run/apply_review.sh heavy > /tmp/apply_review_heavy.log 2>&1 &   # egy beszélő összes elutasítása; GPU kell (az RVC-láncot előbb szüneteltetni)
```

A megjegyzések osztályai (`run/apply_review.py`): „maradjon az (eredeti) angol” → `keep_original` (`rule=copy`: `mapping/keep_original.tsv` + `state/lines.tsv`, az RVC és a mastering kihagyja, a csomagba bájtazonosan kerül); „drama 3” → új Drama 3 take (soha nem F5); „f5” → F5-TTS fallback (az owner kifejezett kérésére a csendvágott klipekre is); tag/érzelem/„nem kiabál” → más tagekkel és hangsúllyal újragenerált Drama 3 take; minden más „újra kell generálni” → friss seedes Drama 3 take. Klipenként 3 (Drama 3) vagy 4 (F5) jelölt készül; a Whisper-ítélet, a hossz és a **vékonyság-mérték** (a 300 Hz alatti spektrális energia aránya: a „túl vékony” klipeknél ~0,02, az elfogadottaknál ~0,10) alapján a legjobb kerül be, a régi, elutasított take a `tts/<beszélő>/…/_takes/review/` alá. Utána az érintett klipek RVC-újrakonvertálása (hash-kötött, csak a cserélt klipek), és a javítás az adatbázisba kerül (`fixes` tábla), amit a dashboard sárgával jelez. **Az elfogadott klipekhez a folyamat soha nem nyúl.**

Python: a projekt-venv (`thirdparty/venv/bin/python`), a Whisper/RVC/torch-os lépések `thirdparty/rvc_env/bin/python`, az F5 `alt_tts_env`, a hasonlóság `gate_env`, az isolator `isolator_env`. Modulként, a repó gyökeréből futtatunk (`python -m run.x`); a közös útvonalmodul: `from common import paths`.

## Feladatok (nyitott munka)

Státusz: **kész** / **folyamatban** / **todo**. A „folyamatban” jelentése: a kód megvan és tesztelt, de a lépés valódi adaton még nem fejeződött be. A `kész` sorok a [docs/DONE.md](docs/DONE.md)-ben vannak.

| # | Mit | Kimenet | Státusz |
|---|---|---|---|
| III.10 | Drama 3 újrapróba (friss seed), mind az 5 kör + záró besorolás + F5 pass 9 | `state/pause/fix_loop_done`, `round_{4,5}_finished` | **kész** (2026-11-27) |
| III.11 | A fennmaradó hibás klipek sorsa (~19 % a Whisper-kapu szerint; a legjobb take marad) és a ±15 %-on kívüli hosszak (mastering gyorsítás után maradó átnyúlás > 2 s) listája; az ENGIN-0483 sor F5-tel pótolható; a dashboardon elutasított klipek javítása | `state/mastering/<beszélő>.retake.txt`, `state/review/rejected_*.txt` | todo |
| IV.1–2 | RVC-konverzió beszélőnként a saját modellel (TTS-klipek + a 913 `rvc_only` nem-beszéd klip); sweep → batch, kapu nélkül | `converted/<beszélő>/`, `state/to_rvc/` — 4/17 kész (heavy, scout, soldier, merasmus), a lánc fut | **folyamatban** |
| IV.3 | Paraméter-sweep (8 rácspont, pitch-becslés) **marad**; a minőségkapu **ki van kapcsolva** (owner: a hallgatás szerint minden jó; `RVC_GATE=1`-gyel visszakapcsolható) | `pipeline/{speaker_sim,rvc_gate,rvc_sweep}.py`, `state/rvc_params/` | folyamatban |
| V.1–3 | Voice isolator: adapter kész (CPU-smoke); a haszna az **RVC-kimeneten** mérendő; csak mérhető javulás esetén kerül a láncba | `pipeline/voice_isolator.py`, `final/` | folyamatban |
| VI.1 | Mastering: hangerő (LUFS) + a hosszabb klipek gyorsítása ≤ +20 %-kal az eredeti hosszra; `master_gate` Whisper-ellenőrzés | `pipeline/{mastering,master_gate}.py`, `mastered/` (valódi adaton nem futott teljesen) | folyamatban |
| VI.2 | Kódolás az eredeti formátumra és útvonalra (mp3 128 kbps / 22,05 kHz, wav, sztereó wav; a `copy` klipek bájtazonosak) | `pipeline/encode_final.py`, `pack/` | folyamatban |
| VI.3 | Overlay-telepítés/eltávolítás a `tf/custom/tf2hu_hungarian_vo` alá; **telepítés előtt owner jóváhagyás** | `python -m run.install_dub --install / --remove / --status` | folyamatban |
| D.1 | Értékelő dashboard (ASP.NET Core MVC + SQLite, élő állapot, lejátszók, mérőszámok, átiratok) | `dashboard/`, `review.html`, `review.sh` | **kész** (böngészőben tesztelve) |
| R.2 | A teljes újraépítés végigfuttatása nulláról egy tiszta gépen (a `rebuild.sh` eddig csak `--dry-run`-nal tesztelt) | `rebuild.sh`, `docs/REBUILD.md` | todo |
| S.1 | **Végső QA az owner által a dashboardon**, a lánc legvégén (elfogad / elutasít + megjegyzés; az elutasítottakat javítjuk) | `./review.sh` | todo |

## Értékelés (2026-11-27, őszinte pontozás)

Fenntartás: a végterméket **még nem hallottuk teljesen**; az RVC-konverzió négy beszélőre elkészült és kiváló (owner), de a mastering és a csomagolás valódi adaton nem futott, ezért a „várható végeredmény” csak becslés.

| Szempont | Pont | Miért |
|---|---|---|
| **Az alapprobléma nehézsége** | **8,5 / 10** | Egyéni léptékhez nagyon nehéz, profi stúdióhoz képest közepes. |
| **A pipeline mérnöki minősége** | **8 / 10** | Folytatható, klipenként követhető (take-ek, lineage), automatikus kapuk, 296 teszt, reprodukálható újraépítés, tudatos hardverkihasználás. |
| **Mennyire élvonalbeli** | **6 / 10** | Az eszközök korszerűek, az architektúra konzervatív. |
| **A várható végeredmény** | **~6 / 10 (becslés)** | Az érthetőség valószínűleg jó, a karakterhűség és a prozódia bizonytalan. |

**Miért nehéz az alapprobléma (8,5):**
- Kb. 11 700 rövid, érzelmes, karakterhez kötött sort kell **magyarul** szinkronizálni úgy, hogy a hangszín, az indulat és az **időzítés** megmarad (a játék a pontos hosszra épül).
- Magyar nyelvre alig van jó nyílt TTS: a Drama 3 a magyar hangokat angolos közelítéssel mondja, és ez a leggyengébb pontja.
- Nincs ground truth: automatikusan nem tudjuk, mi „szól jól”; a minőség-ellenőrzés közvetett (Whisper-átirat, beszélő-embedding).
- A profi szinkron részeit (színészi játék, szájszinkron, rendezés) nem is próbáljuk megoldani.

**Mi erős (8):** a tanulságok beépültek, és mérésre épülnek: „jobb take marad” logika, hibabesorolás két ASR-rel, determinisztikus csendvágás, reprodukálhatóság. A hibákat mérések fogták meg: a kapu átengedi az egyetlen torzult szót, az F5 örökli a referencia akcentusát, a verifier archív-névhibája ~350 jó klipet rontott el.

**Miért csak 6 az élvonalbeli:**
- *Korszerű:* Drama 3 (MoE, érzelemvezérelt TTS), F5-TTS, Whisper large-v3 és magyar finomhangolása, Rubber Band R3.
- *Konzervatív vagy elavult:* az RVC 2023-as technika, az ECAPA 2020-as (és rosszul szétválaszt rövid, kiabált klipeken: EER 22,9 %), a TTS→RVC kétlépcsős felépítés a legkisebb kockázatú, de nem a csúcs. A kaszkád két rendszere két műtermékforrás, és az eredeti **előadás** (prozódia, hangsúly, időzítés) csak referenciaklipként és érzelem-tagként jut be.
- Magyarra nyílt, kész beszéd-beszéd szinkronmodell tudomásunk szerint nincs, ezért a kaszkád a járható út; a „jobb” nem modellcserétől jön, hanem attól, hogy az eredeti előadásból többet használunk fel.

**A minőség gyenge pontjai (a mért számokból):**
- A jó klipek aránya ~81 %, és ez egy **gyenge kapu** szerint van, amely a rejtett torzulásokat nem fogja meg.
- Az F5 a hibás halmaz csak ~25–40 %-át javítja, a Drama 3 újrapróba körönként ~15–25 %-ot.
- Az időzítés a klipek ~52 %-ában túl hosszú; a +20 %-os gyorsítás hallhatóan sietősebb hangot ad.
- Az RVC-minőség beszélőnként eltérő lesz (a Pyro, a Mann Brothers és a Bombinomicon kevés adatból tanult).

### Fejlesztési irányok (nincs elvégezve, nincs eldöntve)

Az eredeti angol előadás **durva prozódiájának** átvitele a magyar klipre (nem a finom hanglejtésé: a magyar és az angol intonáció eltér, a magyarban fix az első szótagi hangsúly):
1. **Időzítés időtérképpel** az egyenletes gyorsítás helyett: a frázishatárok és szünetek az eredetihez igazodnak, a magyar beszéd frázisonként nyúlik/tömörödik (±20 %-on belül, Rubber Band `--timemap`). Ez a leginkább biztos nyereség, és a mastering cseréje.
2. **Hangerő-burkoló átvitele** (±6 dB határon belül): a kiabált és a csendes részek érzete.
3. **Hangmagasság-átvitel kísérletként**: az eredeti f0 relatív alakja külső f0-görbeként az RVC-nek (az RVC WebUI-nak van ilyen bemenete, az itteni CLI-t módosítani kellene; ellenőrizendő). Nagy kockázat: csak durván, és automatikus visszaváltással, ha a Whisper-érthetőség romlik.
4. **Automatikus kapu:** prozódia-korreláció az eredetivel és változatlan érthetőség; klipenként a jobb változat marad.

További irányok: szó-szintű javítás (a hibás szót újragenerálni és beilleszteni egy egész klip eldobása helyett), karakterenként finomhangolt, egylépcsős TTS (kockázat: az angol adaton a magyar hangtan elveszhet, kis beszélőknél kevés az adat).
