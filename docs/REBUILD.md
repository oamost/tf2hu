# Újraépítés a nulláról (friss gép, frissen klónozott repó)

Egy belépési pont van: **`./rebuild.sh`** (a repó gyökerében). Minden lépés folytatható és idempotens: ami kész, azt kihagyja, ezért egy megszakított
futást egyszerűen újraindítunk.

```bash
git clone <remote> /project/tf2hu && cd /project/tf2hu
./rebuild.sh --list                  # a lépések és a becsült idők
./rebuild.sh --dry-run               # kiírja az összes parancsot, nem futtat semmit (az előfeltétel-ellenőrzés kivételével, ami csak olvas)
./rebuild.sh                         # 0-7. lépés: a magyar TTS-ig (a review v2 fázis: `./gpu.sh resume`)
./rebuild.sh --through package       # ... a csomagolásig (az RVC-konverzióval, mastering-gel)
./rebuild.sh --only tts              # egy lépés;  --from STAGE  onnan indul
./rebuild.sh --install --yes         # a játékmappába is telepít (az `install` lépés csak ezzel fut)
```

Az adatok a `TF2HU_DATA` alatt vannak (alapértelmezés: `/data/project/tf2hu`), a repóba semmi generált vagy letöltött nem kerül.
Más gépen: `TF2HU_DATA=/valahol ./rebuild.sh`. A játék helye a Steam `libraryfolders.vdf`-ből jön (`TF2HU_GAME`, `TF2HU_STEAM_VDF` felülírja).

## Előfeltételek (a `check` lépés ellenőrzi, nem telepít semmit)

| Mi | Miért | Fejlesztési gép |
|---|---|---|
| Linux, NVIDIA GPU **24 GB VRAM-mal** | a VRAM-tervek (README "Futtatási szabályok") erre épülnek | Arch Linux 7.3, RTX 3090 Ti (sm_86), driver 620.73 |
| `uv`, `git`, `curl`, `python3` | környezetek, letöltés | uv 0.13.9 |
| `ffmpeg` (rubberband szűrővel), `rubberband` | dekódolás, kódolás, időnyújtás (mastering) | ffmpeg 9.0.2, rubberband 4.0.0 |
| `cmake`, `ninja`, `gcc`, **CUDA toolkit 13.x** (`nvcc`) | az `audio.cpp` (Drama 3 motor) forrásból fordítása | cmake 4.5.0, ninja 1.13.2, gcc 16.2.1, CUDA 13.5.37 |
| Team Fortress 2 (Steam) | a VO kinyerése és a telepítés | `/game/Steam/steamapps/common/Team Fortress 2` |
| ~300 GB szabad lemez | modellek 45 GB, RVC-checkpointok ~80 GB, adatok/klipek ~20 GB, cache-ek | |
| Elérhető Hugging Face / GitHub | hash-pinelt letöltések | |

Arch: `pacman -S uv git curl ffmpeg rubberband cmake ninja gcc cuda` (a CUDA 13.x a fejlesztéskor 13.5 volt; a `CUDA_HOME` alapértéke `/opt/cuda`).

## Lépések

| # | Lépés | Mit csinál | Idő |
|---|---|---|---|
| 0 | `check` | csak olvas: eszközök, GPU, TF2 megtalálása, lemez | 1 perc |
| 1 | `init` | adatkönyvtárak, TF2-felfedezés, projekt-venv (Python 3.13, `requirements/base.txt`) | 2 perc |
| 2 | `envs` | `rvc_env` (+RVC-checkout), `gate_env` (ECAPA), `isolator_env` | ~10 perc |
| 3 | `audiocpp` | `run/build_audiocpp.sh`: audio.cpp v0.9.7 (b913f2e) fordítása CUDA-val, kitelepítés, **`pins.json`** | ~30 perc |
| 4 | `download` | `run.bootstrap --download`: hash-pinelt modellek (Drama 3 GGUF 25,6 GB, Whisper large-v3 és -hu, RVC előtanított, voice-isolator, ECAPA, BuzzASR, Canary) | 1–3 óra |
| 5 | `data` | a VO kinyerése bájtra azonosan, per-sor tábla, angol Whisper-átirat, RVC-tanítóadat | ~1 óra |
| 6 | `rvc` | 17 RVC-modell betanítása (`run/rvc_all.sh`) | 25–30 óra GPU |
| 7 | `tts` | Drama 3 szintézis + Whisper-kapu (`run/tts_all.sh`) | ~12 óra GPU |
| 8 | `convert` | RVC paraméter-sweep + konverzió (a kapu a 2026-11-27-i owner döntés óta kikapcsolva; `RVC_GATE=1` visszakapcsolja). A `rebuild.sh --only convert` az egyszerű, soros változat | 3–4 óra GPU |
| 9 | `isolate` | voice isolator (opcionális, `ISOLATE=1`) | ~1 óra |
| 10 | `master` | hangerő + gyorsítás (≤ +20 %) az eredeti hosszra + Whisper-ellenőrzés | ~1 óra CPU |
| 11 | `package` | kódolás az eredeti formátumra és útvonalra (`pack/`) | ~30 perc |
| 12 | `install` | a csomag másolása a `tf/custom/tf2hu_hungarian_vo` alá (csak `--install`) | ~5 perc |

Az alapértelmezett futás a 7. lépésig tart (`--through tts`); a 8–12. lépés külön kérésre fut. **A review v2 fázis** (a sor-átnézés után a 3 változatos újragenerálás, az új RVC-modellek, a mastering) nem része ennek a szkriptnek: azt a `run/gpu_queue.sh` végzi (`./gpu.sh status|pause|resume`). A régi F5-javító lánc és a `to_rvc` lánc törölve (2026-12-08).

## Ami NEM garantált (őszinte korlátok)

* **Nincs végigfuttatva nulláról.** A lépések a fejlesztés közben a mostani gépen futottak le, a `rebuild.sh` ezek rögzítése. A `check`, a `--list` és a `--dry-run` tesztelt; maga a teljes újraépítés még soha nem futott végig.
* **Az `audio.cpp` fordítása új gépen tesztelés nélküli** (a fejlesztési build kézzel készült pontosan ezekkel a kapcsolókkal). A bináris hash-e gépenként más, ezért a `build_audiocpp.sh` a `thirdparty/audio.cpp-drama3/pins.json`-ba rögzíti az új build hash-eit, és a `bootstrap` meg a Drama 3-adapter ezt részesíti előnyben.
* **Nem bitre azonos eredmény.** Az RVC-tanítás, a Drama 3-szintézis és a Whisper GPU-s, nem determinisztikus számítások, a seedek ellenére is. Ugyanazt a *folyamatot* és *szabályokat* kapjuk, de a konkrét klipek és a minőségi számok (pl. a kapun átmenő klipek aránya) kicsit eltérnek.
* **A 9–13. lépés (RVC-konverzió, kapu, mastering, kódolás, telepítés) kódja kész és egységtesztelt, de valódi adaton még nem futott.**
* A telepítés előtt mindig emberi jóváhagyás kell (`--install`, megerősítés), és a végső szúrópróbát (kb. 20 klip) ember hallgatja meg.

## Hibaelhárítás

* **OOM a Drama 3-nál:** a `LAYERS` (CPU-ra kiszervezett szakértő réteg) alapértéke 14 (a BF16 embed/fej profil, mért ~20,5–21 GB); kevesebb réteg (8) az OOM határán van, több réteg lassabb de kisebb. Egy folyamat fut egyszerre.
* **Elakadt/leállított futás:** a futtatók folytathatók; a félbehagyott retake után `python -m run.restore_missing --all`.
* **Monitor:** `watch -n 15 .../venv/bin/python -m run.tts_status` (lánc, minőség, javítási halmazok).
* **`bootstrap --check` hash-eltérés az audiocpp-nél:** futtasd a `python -m run.audiocpp_pins --write` parancsot a build után (a `build_audiocpp.sh` ezt maga is megteszi).
