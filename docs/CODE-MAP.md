# Kód-térkép és adatelrendezés

## A repó gyökere

A gyökér csak belépési pontokat tartalmaz:

| Fájl | Mire való |
|---|---|
| `rebuild.sh` | az egész újraépítése lépésenként ([REBUILD.md](REBUILD.md)) |
| `v3.sh` | a generálás vezérlése: `start`, `pause`, `resume`, `status`, `derive` |
| `repair.sh` | a javító körök vezérlése (R1, R2, U1) |
| `gpu.sh` | a GPU-sor vezérlése: `./gpu.sh status`, `pause`, `resume` (a `run/gpu_queue.sh` köré) |
| `review.sh`, `review.html` | a review dashboard indítása és a felülete |
| `AGENTS.md` | az AI-ügynökök (a fejlesztés nagy részét ők végzik) szabályai |

## Könyvtárak

| Könyvtár | Tartalom |
|---|---|
| `common/` | közös modulok: minden útvonal (`paths.py`), kiejtés (`hu_phon.py`), `tts_lexicon.py` |
| `mapping/` | az adatok és szabályok: extrakció, a per-sor tábla (`lines.py`), kiejtési szótár, szócserék, érzelem-alternatívák, a „marad angol” lista, az utófeldolgozás paraméterei (`gen2_*.json`) |
| `translation/` | a magyar fordítás beszélőnként (`*.tsv`), a javító körök szövegei (`repair_r1/`, `repair_r2/`, `repair_u1/`) |
| `pipeline/` | a hangfeldolgozó lépések: Drama 3 adapter, RVC, hangleválasztás, mastering, kódolás |
| `run/` | a futtatók és eszközök (a lenti táblázat) |
| `dashboard/` | a review dashboard (ASP.NET Core MVC + SQLite) |
| `tests/` | az egységtesztek (`pytest`, hermetikusak) |
| `requirements/` | a pinelt függőséglisták |
| `docs/` | a dokumentáció |
| `agent/` | az ügynökök munkaállapota és jelentései |

## A `run/` és `pipeline/` modulok szerepek szerint

| Szerep | Modulok |
|---|---|
| Alap, letöltések | `run/bootstrap.py` (hash-pinelt letöltések), `run/audiocpp_pins.py`, `run/{rvc,gate,isolator}_env.py`, `run/build_audiocpp.sh` |
| Extrakció, adat | `mapping/{extract_audio,roster,lines,asr_english,rvc_dataset}.py` |
| RVC-tanítás | `run/{rvc_step,rvc_train,rvc_split_datasets,robot_params,pitch_plan,pitch_tune}.py`, `run/rvc_all.sh` |
| TTS | `pipeline/{drama3_adapter,drama3_binding,drama3_tags,sentence_tags,synthesis_request,take_lineage,two_voice}.py`, `run/{tts_batch,tts_verify,tts_missing,tts_inputs}.py` |
| **Generálás (v3)** | `run/v3_main.py` (`./v3.sh`), `v3_autopilot` (szakaszgép), `v3_plan` (kötegek, változatok), `v3_chain` (jelzők, folytatás), `v3_steps`, `v3_tts`, `v3_gate` + `ctc_literal` (két hallgató), `v3_swaps` (csere-tanulás), `v3_rank`, `v3_two_voice_fix`, `v3_derive` + `v3_derive_db` (származtatott MvM), `v3_fixplan` |
| Review, véglegesítés | `run/finalize_v3.py`, `run/reject_v3.py`, `dashboard/` |
| **Javító körök** | `run/repair_main.py` (`./repair.sh`), `repair_plan`, `repair_batches`, `repair_roots`, `repair_rollback`, `repair_tts`, `repair_steps`, `repair_dupcheck`, `repair_check`, `repair_dossier`, `repair_two_voice`, `repair_u_select`, `accepted_audit` |
| Hangfeldolgozás | `pipeline/{rvc_convert,rvc_batch,rvc_sweep,rvc_seed,rvc_gate,speaker_sim,voice_isolator,mastering,master_gate,encode_final}.py` |
| Utófeldolgozás, csomag | `run/boost_finals.py` (hangerő, basszus, echo), `run/preview_finals.py` (csomag és telepítés), `run/install_dub.py` |
| Mérők, ellenőrzők | `run/{emotion_tags,emotion_meter,word_flags,voice_metrics,pron_check,pron_refresh,pron_dictionary,tf2_glossary,tf2_phonemes,tf2_line_audit,asr_alt,asr_canary}.py` |
| Docs-eszközök | `docs/render_pipeline.py` (folyamatábra), `docs/render_status.py` (állapot-kép és -táblák) |

Régi, leváltott (review v2) eszközök, csak történeti okból maradtak: `run/gpu_queue.*` (`gpu.sh`), `run/apply_review.*`, `run/reconvert_candidates.py`, `run/review_ready.py`, `run/review_en.py`, `run/preview_master.py`.

## Az adatok helye

Minden letöltött, kinyert, tanított vagy generált adat a repón **kívül** van: `TF2HU_DATA` alatt (alapértelmezés `/data/project/tf2hu`, itt `$DATA`).

| Könyvtár | Tartalom |
|---|---|
| `thirdparty/` | a Python-környezetek, a modellek, az audio.cpp build, cache-ek |
| `input/` | az eredeti angol hangok (12 728 fájl, bájtra azonos a játékéval) |
| `rvc/` | beszélőnkénti tanítóadat és a 26 kész RVC-modell |
| `v3/` | a generálás hangja: `raw/`, `converted/`, `final/`, `mastered/<take>/<beszélő>/`, `batches/<köteg>/` |
| `v3r1/`, `v3r2/`, `v3u1/` | a javító körök hangja, ugyanilyen felépítéssel |
| `preview/` | `boosted/` = az utófeldolgozott (2. generációs) hangok, `finals/` = a próba-csomag |
| `pack/` | a release csomag fájlfája (`sound/vo/...`) |
| `release/` | a kész 7z és a telepítési útmutató |
| `state/` | a gépi állapot: `lines.tsv` (per-sor tábla), `v3/` (terv, állapot), `repair/` (javító körök), `review/` (`review.db`, `candidates.json`) |
| `dotnet-artifacts/` | a dashboard build-kimenete |

A játék helyét a kód a Steam `libraryfolders.vdf` fájljából találja meg (`TF2HU_GAME`, `TF2HU_STEAM_VDF` felülírja); a játék fájljait nem módosítja, csak a `tf/custom` alá telepít overlay-t.
