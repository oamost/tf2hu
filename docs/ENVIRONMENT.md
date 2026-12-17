# Környezet, verziók, fájlhelyek

## A fejlesztési gép
Arch Linux (kernel 7.3), NVIDIA RTX 3090 Ti 24 GB (sm_86), driver 620.85.02, CUDA toolkit 13.5.37, gcc 16.2.1, cmake 4.5.0, ninja 1.13.2, ffmpeg 9.0.2, rubberband 4.0.0, uv 0.13.14, 16 CPU mag, 46 GB RAM.

## Python-környezetek (`<TF2HU_DATA>/thirdparty/`)
| Környezet | Python | Mire | Építő | Pinek |
|---|---|---|---|---|
| `venv` | 3.13 | projekt-eszközök, tesztek (srctools, numpy, pytest) | `rebuild.sh init` | `requirements/base.txt` |
| `rvc_env` | 3.12, torch 2.7.1+cu118 | RVC tanítás/inferencia, Whisper large-v3 (transformers) | `python -m run.rvc_env` | sha256-lock a modulban |
| `gate_env` | 3.12, torch 2.9.1+cu128 | ECAPA-TDNN beszélő-hasonlóság (CPU) | `python -m run.gate_env` | `requirements/gate.txt` |
| `isolator_env` | 3.12, torch cu128 | `inworld-voice-isolation` | `python -m run.isolator_env` | `requirements/isolator.txt` |
| `canary_env` | 3.12, torch 2.9.1+cu128, NeMo 3.0 | Canary-1b-v2 harmadik magyar ASR-vélemény (`run/asr_canary.py`) | kézzel (`uv pip install`, ld. a fájl fejléce) | `requirements/canary.txt` |

## Dashboard (nem Python)
| Mi | Verzió | Megjegyzés |
|---|---|---|
| .NET SDK | 10.0 (`dotnet`, pacman `dotnet-sdk-10.0`, `aspnet-runtime-10.0`) | a `dashboard/` ASP.NET Core MVC projekthez; build: `./review.sh build`, kimenet: `<TF2HU_DATA>/dotnet-artifacts` |
| `Microsoft.Data.Sqlite.Core` + `SQLitePCLRaw.bundle_sqlite3` | 10.0.0 / 2.1.11 | a rendszer `libsqlite3`-át használja (a csomagolt `e_sqlite3` 2.1.11-nek biztonsági figyelmeztetése van) |
| Playwright + Chromium (opcionális) | `thirdparty/pw_env`, `thirdparty/pw_browsers` (`PLAYWRIGHT_BROWSERS_PATH`) | a dashboard böngészős tesztjéhez és a README-folyamatábra (`docs/pipeline.mmd` → `docs/img/pipeline.png`, Mermaid 11 a CDN-ről, 2× felbontás) renderelésére |

## Modellek és külső kód (mind a `run/bootstrap.py` `DECLARED_ARTIFACTS`-ban hash-pinelve, kivéve a forrásból épülőket)
| Mi | Honnan | Hová |
|---|---|---|
| Drama 3 GGUF **V2** (Q4_K_S, 25,6 GB; a fishaudio 2026-10-29-i checkpointja, `Jmica/Drama-3-GGUF` @060acc8, 2026-11-05; a korábbi V1 törölve 2026-12-08) | Hugging Face | `drama3-gguf/` |
| audio.cpp v0.9.7 (b913f2e) | GitHub `0xShug0/audio.cpp`, **forrásból fordítva** (`run/build_audiocpp.sh`) | `audio.cpp-drama3/`, `audio.cpp-bin/runtime/` (CUDA libek), `pins.json` |
| RVC (Retrieval-based-Voice-Conversion-WebUI @ 81eed5e) + előtanított v2 48k G/D + rmvpe + hubert | GitHub + HF `lj1995/VoiceConversionWebUI` | `rvc/`, `rvc/assets/` |
| Whisper large-v3 (generikus kapu, angol átirat) | HF `openai/whisper-large-v3` | `whisper-large-v3/` |
| Whisper large-v3 magyar finomhangolás (kiejtés-besorolás) | HF `Trendency/whisper-large-v3-hu` (Apache-2.0) | `whisper-large-v3-hu/` |
| BuzzASR/hungarian (második magyar ASR, Whisper-large-v3 finomhangolás, MIT) | HF `BuzzASR/hungarian` @4c7e9c3 | `buzzasr-hungarian/` |
| Canary-1b-v2 (harmadik magyar ASR, CC-BY-4.0, FLEURS hu WER 12,90) | HF `nvidia/canary-1b-v2` @d455706 | `canary-1b-v2/` |
| ECAPA-TDNN | HF `speechbrain/spkrec-ecapa-voxceleb` @ 0f99f2d | `speechbrain/` |
| voice-isolator | HF `inworld/voice-isolator` @ 9b0285b (Apache-2.0) | `voice-isolator/` |
| audeering érzelemmodell (`audeering/wav2vec2-large-robust-12-ft-emotion-msp-dim`, CC-BY-NC-SA) | HF, `6eba34a` revízió (`emotion_model`, `emotion_config`, `emotion_preprocessor`) | `audeering-emotion/` |
| wav2vec2 XLSR-53 magyar (`jonatasgrosman/wav2vec2-large-xlsr-53-hungarian`) — szó szerinti, nyelvi modell nélküli CTC-hallgató (`run/ctc_literal.py`, a `v3_gate` használja) | HF (kézi letöltés, nincs hash-pin a `bootstrap`-ban) | `wav2vec2-hu-ctc/` |

Licenc: a Drama 3 (Fish Audio kutatási/community licenc) és az audeering érzelemmodell (CC-BY-NC-SA) nem kereskedelmi: **személyes használat**, a modellek és a belőlük készült anyag terjesztése külön mérlegelendő.

## A `audio.cpp` build pontosan
`git clone --depth 1 --branch v0.9.7` (commit `b913f2e4cfc731eb97712af5545d80f3dbd68cad`), `external/ggml` submodule; CMake: Ninja, Release, `AUDIOCPP_MODEL_SET=full`, `ENGINE_ENABLE_CUDA=ON`,
`ENGINE_ENABLE_CUDA_GRAPHS=ON`, `ENGINE_ENABLE_OPENMP=ON`, `ENGINE_ENABLE_VULKAN=OFF`, tesztek/példák OFF, `AUDIOCPP_BUILD_NATIVE_MODEL_MANAGER=OFF`, `CMAKE_CUDA_ARCHITECTURES=86` (a `CUDA_ARCH` felülírja).
A kimenet: `build/bin/audiocpp_cli` és `audiocpp_server` -> `audio.cpp-drama3/app/`; a `model_specs/fish_drama3.json` **az `app/` mellett kell maradjon** (nincs beágyazva); a CUDA futásidejű libek
(`libcudart.so.13`, `libcublas.so.13`, `libcublasLt.so.13`, `libcufft.so.12`) az `audio.cpp-bin/runtime/` alá másolva (a `libcuda.so.1` a driveré). Az NCCL hiánya csak figyelmeztetés.

## Az adatkönyvtár (`<TF2HU_DATA>`, alapértelmezés `/data/project/tf2hu`)
| Könyvtár | Tartalom |
|---|---|
| `thirdparty/` | környezetek, modellek, cache-ek, `tmp/` (TMPDIR) |
| `input/` | az eredeti angol VO, bájtra azonos a VPK-val (12 728 fájl) |
| `rvc/dataset/`, `rvc/models/` | beszélőnkénti tanítóadat; a 26 aktív modell (`model.pth`, `index.faiss`, `provenance.txt`) |
| `tts/<beszélő>/` | a magyar klipek; a régebbi take-ek a `_takes/` mappában (név: `<klip>.attempt<N>.wav`) |
| `converted/`, `final/`, `mastered/`, `pack/` | RVC-kimenet; isolator-kimenet; masterelt klipek; az eredeti formátumú telepíthető csomag |
| `state/` | gépi állapot: `lines.tsv`, `english.tsv`, `tts_verify/`, `gap_compact/`, `pron_check/`, `fallback_run/`, `fallback_ref/`, `lineage/`, `mastering/`, `master_gate/`, `rvc_*`, `log.txt` |

A `state/` az eredmények és döntések nyoma; a repóban csak a kód, a fordítási korpusz (`translation/*.tsv`) és a szabályok (`mapping/nonspeech_rules.tsv`, `mapping/roster.py`) vannak.
