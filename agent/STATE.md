# STATE (2026-12-08 ~06:30 CET)

## 2026-12-12 01:50 - PAUSED at owner request (system update)
- Pipeline stopped (`./v3.sh pause`): 135/247 normal batches, Pauling was running when paused. Dashboard stopped (`./review.sh stop`), GPU is free (809 MiB).
- Resume ONLY on the owner's word: `./v3.sh start --stop-qwen` and `./review.sh start`.

## 2026-12-12 ~08:30 - fix queue + locked list prepared (owner request)
- Frozen batch plan: `state/v3/plan.json` (`run/v3_fixplan.py`; `python -m run.v3_main fixplan --fixplan freeze|show|add-fixes`). The chain runs the FROZEN plan and halts on drift (`drift()`), so reassigning rows can never reshuffle finished batches.
- Bombinomicon fix READY: `mapping/speaker_overrides.tsv` (72 `halloween_merasmus/sf12_bcon_*` -> bombinomicon, hooked into `roster.classify`), lines.tsv rebuilt (exactly 72 speaker cells changed), 3 fix batches (`fix-bombinomicon-000..002`, 32/32/8) prepended to the plan; they run first on `./v3.sh start`.
- Locked list: `run/finalize_v3.py` (`--all [--dry-run|--check]`) writes `finals` rows (accepted take = `változat:` tag else installed; owner keeps = keep_original.tsv owner notes + `angol maradjon` tag; machine suggestions never locked). Dashboard: read-only "Végleges (locked)" view + K-O takes playable (`6e3892d`, `17ef604`).
- Mann Brothers (28 two-voice clips) READY: `run/v3_two_voice_fix.py` renders every segment on its own (own reference + own RVC model per voice, crossfaded concat), 9 tests with a fake engine; `fix-mann_brothers-000` is in the frozen plan and the run chain runs it before everything else. GPU-verified only after the owner's first run.
- ONE command for the owner (after he stops this session, because it stops the Qwen server): `./v3.sh start --stop-qwen` - it locks the finals (finalize_v3), runs the mann_brothers two-voice fix, then the bombinomicon fix batches, then the normal run resumes at pauling; the dashboard starts with it.

Review v2: az owner csak a legvégén jön (17 beszélő "kész" + végső telepítés). A harness-szabályok (worker-használat, Qwen/DeepSeek,
skillek, MCP) a globális szabályok szerint érvényesek; ez a fájl nem írja felül. Régebbi bejegyzések: `git log -p agent/STATE.md` (és a törölt `agent/HANDOFF.md`).

## 2026-12-08 késő: szöveg-audit az indítás előtt (docs/AUDIT-2026-12-08.md)
- Az owner kérése: alapos audit, nincs pilot. Kész: hangerő-címkék az angol hang szerint (kiabálás 53 -> 23 %), "!" -> "." halk/közepes eredetinél (3765 sor), mastering 0 dB, 12 valódi félrefordítás javítva, címkepárok összevonva.
- A pipeline NEM fut, a törlés megtörtént, indítás csak az owner szavára (`./v3.sh start --stop-qwen`; előtte a `check_text` újra lefut).
- Nyitott: humor-audit füllel (DeepSeek nem volt elérhető), rövid felkiáltások (Ja!, Igen igen igen!) -> `keep_original` döntés az ownerrel.

- **Sorrend (owner, 12-09): fix ábécé (administrator..wheatley, mint a dashboard), 3 fázis: 1. normál beszéd, 2. a saját szövegű MvM robot-sorok (947 sor, 750 szöveg, `<sp>-mvm-NNN`), 3. az owner által elfogadott normál take-ekből származtatott MvM sorok (2591 sor, `<sp>-mvmdup-NNN`, `./v3.sh derive`); a köteg-számokat a `./v3.sh status` mutatja.**

- **Take-szám (owner, 12-09): soronként 15 take.** A–J a tíz változat (A–E eredeti szó, F–J csere), K–O öt *eredeti* take: sima szöveg, szócsere és alternatív tag nélkül, ugyanaz a mintavételi létra új seedekkel; a dashboardon a K–O az első öt („Eredeti 1-5"), utána A–J, a döntés továbbra is `változat:<label>`. A D/I az első, az E/J a második alternatív érzelem-tag készletet viszi (`mapping/emotion_alts.tsv`, `python -m run.emotion_alts prep|apply`, ~8 078 szöveg), a csere-tanulás csak A–J. Költség: ~128 850 take, ~118 óra GPU, +50 % lemez.

## Hol tartunk (2026-12-08 ~06:40): PIPELINE V3 (tiszta lap), az owner teljes felhatalmazásával
- Owner (12-08): folyamatos munka; a Qwen addig dolgozik, amíg a pipeline el nem indulhat; **a pipeline magától indul** (autopilot: Qwen leállítása -> pilot 100 sor x 5 take -> régi hang törlése -> teljes generálás). Terv: `docs/superpowers/specs/2026-12-08-pipeline-v3-clean-slate-design.md`, feladatok: `docs/superpowers/plans/2026-12-08-pipeline-v3.md`.
- Szöveg-fázis 1 (minden egyedi szó verdiktje): `run/pron_v3_chunks.py` -> `state/review/pron_v3/in/chunk_NNN.tsv` (81 db); Qwen-vezérlő `run/pron_v3_qwen.py` (előlről, `reasoning_effort: low`, ~10x gyorsabb), DeepSeek a hátsó darabokat (`agent/tasks/pron-v3-words.md`); összefésülés `run/pron_v3_words.py`. Kalibráció (238 mért szó, vak): HIGH 90 % pontos, MEDIUM+HIGH recall 78 % (puszta megérzés: 54 %).
- Szöveg-fázis 2 (soronként átnézett szöveg + 3 tartalék): `run/pron_v3_lines.py` (segédek kész, Qwen-vezérlő hátra).
- Kész kód (tesztelt): `run/v3_plan.py`, `run/v3_autopilot.py` (állapotgép, pilot-kapu), `run/pron_v3_words.py`; dashboard + `LABELS` A-H. Kiadva: `run/v3_chain.py` (Qwen worker), spec kész: `agent/tasks/v3-gate-tolerant.md`, `agent/tasks/v3-tts-step.md` (DeepSeek, ha szabad).
- **Terv (owner, 12-08 késő): soronként 10 klip** (A-E az eredeti szöveg, F-J a szócserés szöveg, mind kötelező), **nincs pilot és nincs külön tesztfutás**: minden élesben megy. Autopilot (`./v3.sh start|status|pause|resume|variants`, setsid, log /tmp/v3_autopilot.log, állapot state/v3/autopilot.json, `state/v3/ALERT` ha leáll): wait_text -> stop_qwen (várja a GPU-t, ha a játék fut) -> preflight -> reset (régi hang törlése, review.db mentés, git tag) -> run (361 köteg x <=32 sor x 10 klip, 2 menet) -> verify. A csere-minőséget az éles futás méri (`run/v3_swaps.py`: A-E az eredeti szó, F-J a csere, két hallgató: Whisper + a nyelvi modell nélküli CTC `run/ctc_literal.py`; a bizonyíthatóan nem jobb csere a következő kötegektől kiesik, a következő jelölt jön). Szótár: `mapping/pron_dictionary.tsv` (8020 szó), jóváhagyott cserék: `mapping/pron_swaps.tsv` (több jelölt/szó, kézzel mondatban ellenőrizve, mért adaton előszűrve).
- **Felülvizsgálat (Opus, 12-08 délután, `31f591a`, `d84aa0b`):** javítva: a 28 kétszereplős sor hivatkozás nélkül ment volna; hangtani összevetés (`common/hu_phon.py`: tolja = tojja, de kém != kem) a kapuban és a csere-tanulásban; a cseretábla újraírva (79 sor, csak mért bizonyítékkal, `unless` kivétel-oszlop, NAGYBETŰ megőrzés; kivéve: tol->nyom (helyesírási műtermék), Australium->Arany, jippí, nesze, telibe, he/eh, győz->nyer; új: nyer-*->győz-* (owner füle), gyerünk->mozgás); a klón-hivatkozás szövege a hivatalos angol (3071 sor); mastering csak a kötegen, rögzített EQ-val (`state/v3`.. `$DATA/v3/eq`); TTS 48-as darabokban, folytatható; `./v3.sh pause` azonnal leállítja a GPU-munkát; szótár újraépítve (`run/pron_dictionary.py`, bizonyíték-oszloppal); a dashboard kiírja a szócserés take szövegét.
- **Owner-kör 2 (12-08 este):** természetellenes cserék kivéve (kém->spion, piró->tűzbolond, doki->doktor, mesterlövész->orvlövész, "a jobb oldalra"), a csere a névelőt is igazítja (a/az); 72 csere, 889 sor. Tagek az angol eredetihez igazítva (emotion_meter + emotion_cues): halk angol -> nincs [shouting] (Sniper-fenyegetés [calm]), hangos angol + lapos V1 magyar -> [shouting]; 187 sor, max 3 tag/csoport, mind a szókészletből (`2b72375`).
- **NINCS AUTOSTART (owner, 12-08 este):** a pipeline csak `./v3.sh start [--stop-qwen]`-re indul, amit az agent CSAK az owner utasítására ad ki; `./v3.sh pause` azonnal leállít mindent; `status` megmondja: fut-e, élesítve-e, szakasz, kész kötegek, megállás oka. ARMED-jelző nélkül a hurok azonnal kilép; foglalt GPU / futó Qwen esetén a start visszautasít (nem vár). Figyelő-automatizmus nincs. Lépések emberi nyelven: `docs/PIPELINE-V3.md`. Javítva (`3c8027f`): Drama 3 `cpu_expert_layers=None` (OOM lett volna), dashboard üres lett volna a reset után, rendszerhiba-megállás.
- **Tiszta lap KÉSZ (12-08 11:12, owner döntés):** 140 897 régi fájl törölve, mentés `state/v3/backup` (review.db, candidates.json, tts_verify), címke `pre-v3-reset-20261208`, jelző `state/v3/reset.done` (az első start nem törli újra). A `./v3.sh start` a dashboardot is indítja; a klip-oldal tetején zöld „Rendben" + elutasító gombok. Profi pipeline-összevetés: `docs/RESEARCH-2026-12.md`.
- Szavak: kész (8020; 3100 a mért szomszédokból automatikusan `run/pron_v3_auto.py`, a többi Qwen/DeepSeek). A Qwen és a DeepSeek a szöveg-fázishoz már nem kell. Figyelem: a `state/lines.tsv` 07:46-kor 0 bájtos lett (ok ismeretlen), `python -m mapping.lines` újraépíti; mentés `lines.tsv.bak-20261208`, a preflight ellenőrzi.
- A régi GPU-sor (`run/gpu_queue.sh`) szünetel a `round2_merasmus` lépésnél; a v3 reset törli a régi hangot (RVC modellek, `rvc/dataset`, `input` marad).
- GPU: a v3 autopilot használhatja (owner engedélye 12-08); egyébként csak az owner szavára. Dashboard-szerver csak kérésre (`./review.sh start`).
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
- **Hangulat-alternatívák (12-09): kész, 8078 szöveg** (`mapping/emotion_alts.tsv`, 100 % fedés, az indítás előtti ellenőrzés kéri). Administrator..Medic kézzel írva, Merasmus..Wheatley gyúrt szomszéd-hangulat táblával (`auto.py`, a scratchpadben) és átnézve. Nyitott owner-döntés: -c végű szavak (francba, franc, harc…) csere/átírás.
