# STATE (2026-12-08 ~06:30 CET)

Review v2: az owner csak a legvégén jön (17 beszélő "kész" + végső telepítés). A harness-szabályok (worker-használat, Qwen/DeepSeek,
skillek, MCP) a globális szabályok szerint érvényesek; ez a fájl nem írja felül. Régebbi bejegyzések: `git log -p agent/STATE.md` (és a törölt `agent/HANDOFF.md`).

## Hol tartunk
- GPU-sor (`run/gpu_queue.sh`, `./gpu.sh status|pause|resume`): **szünetel** a `round2_merasmus` lépésnél (48 félbemaradt klip visszaállítva). Kész: bulk1 17/17,
  RVC-tanítás 26 modell + pitch-hangolás, `round2` 8/17 beszélő (administrator, blutarch, bombinomicon, demoman, engineer, heavy, mann_brothers, medic: 2626/5497 klip).
  Hátra: `round2` a többi 9 beszélőre, `extra` (3679 klip), RVC + izolátor mind a 17-re, `candidates`, `master` (src_v11, csomag nélkül), `measure`, `verify`. ~35-40 óra.
- **Szünet/folytatás CSAK az owner szavára** (`./gpu.sh pause|resume`); GPU-t magam nem használok (teszt, A/B, build sem). Dashboard-szerver csak az owner kérésére (`./review.sh start`).
- Watchdog (`aut_24721ea3d001MB3bNnz9vgfA7B`, 30 perc): `./gpu.sh status`-ból olvas, csak a `/tmp/gpu_watchdog_alert.log`-ba ír.

## 2026-12-08: frissítések (a legfrissebbre állítva, a régiek törölve)
- Drama 3 GGUF **V2** (`drama3-gguf/`, sha 415e20ee…, a V1 törölve), audio.cpp **v0.9.7** (`b913f2e`, éles könyvtárban, pinek frissítve), RVC `81eed5e` = origin/main (a 2.3.260718 címkénél újabb).
  Az `drama3_adapter` pinjét a V2 méretére/sha-jára állítottuk (a régi pin minden szintézist megbuktatott volna). **A V2 és a v0.9.7 még nem futott GPU-n**: a sor indulásakor derül ki.
- Mérők: `run/asr_alt.py` (BuzzASR, 85 % ítélet-egyezés a Whisper-hu-val 40 klipen), `run/asr_canary.py` (Canary-1b-v2, `thirdparty/canary_env`, nem egyértelműen jobb; a 8 nem egyhangú klipet az owner füllel dönti el),
  a ReDimNet2+ kiértékelés nélkül eltávolítva (az ECAPA marad a kapu). UTMOSv2 elvetve (EN 1,84 vs HU 2,31, r=0,25), törölve.
- Hibatanulságok: `speaker_sim.embed(cache_dir=None)` az ECAPA-gyorsítótárra esik vissza (két modell azonos számokat adott); `nice VAR=x cmd` hibás, `nice -n 15 env VAR=x cmd` kell;
  DeepSeek ingyenes korlát több worker-t megállított: lépésenként commitolni.
- Hivatalos angol szöveg: `run/tf2_phonemes.py` -> `state/tf2_phonemes_en.tsv` (a `english.tsv` Whisper-átirat, hibázik). Gépi ellenőrző: `run/tf2_line_audit.py` -> `state/review/line_audit.tsv` (438 jelölt).
- Eszközök: `run/round2_listen.py` (beszélőnként N klip: EN + A/B/C). Kutatási jelentés: `docs/RESEARCH-2026-12.md`.
- Lemez (nagy takarítás után): `/data` ~276 GB szabad (51 %), `/project` ~336 GB. Törölve (owner jóváhagyásával): RVC logok/checkpointok + köztes epoch-súlyok + régi közös zsoldosmodellek (~132 GB), régi `out/preview` verziók (~19 GB), `tts_staging` (pending), `fix_work/cands` (kész beszélők), `tts/*/_takes` (~18 GB), mind a merasmus kivételével. A `/` fájlrendszer 54 GB szabad (45 %): az előző 94 % lecsökkent (a snapper-snapshotok takarítása nem tőlem).

## Nyitott tételek
- A sor végén: `verify` hiánylista (ENGIN-0483 és a kimondhatatlan sorok), SPY-0261 -> `rule=rvc_only`, a `line_audit.tsv` jelöltjeinek javítása (`--only-ids` + RVC), a 8 nem egyhangú ASR-klip meghallgatása.
- Végén: owner-QA a dashboardon, véglegesítés (`run.apply_review finalize`), mastering a teljes anyagon, kódolás, telepítés (csak jóváhagyással).
- Megmaradt takarítási tétel: `converted_v1` (2,5 GB, hardlinkes pre-review-v2 mentés) és a `merasmus` munkafájljai (staging, cands, `_takes`) a sor lefutása után; a `out/preview/src_v8` a `src_v11` után.

## Szabályok (owner)
- Egy klip véglegesítése csak az owner "<beszélő> kész" jelére; tesztek hermetikusak; kis commitok; STATE <= 80 sor.
- A `rule` oszlopot a fagyott kliplisták (`state/bulk_regen*`, `state/extra_variants`) miatt nem írjuk át; a szöveg futásidőben olvasódik.
- Amit egy újabb modell/verzió leváltott, azt töröljük (nem archiváljuk). Új mérő csak akkor kapu, ha a saját klipjeinken egyértelműen jobb.
