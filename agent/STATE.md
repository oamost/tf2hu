# STATE (2026-12-06 ~17:10 CET)

Review v2: az owner csak a legvégén jön (17 beszélő "kész" + végső telepítés). A harness-szabályok (worker-használat, Qwen/DeepSeek,
skillek, MCP) a globális szabályok szerint érvényesek; ez a fájl nem írja őket felül. Részletek: `agent/HANDOFF.md`.

## 2026-12-06: GPU-sor a tanítás végén, fordítás-ellenőrzés, dashboard-szabály
- Sor: `train` fut, 15/18 modell kész; `medic_human`+`pyro_human` zárult/zárul, utána `pyro_robot` (~18:30), majd `models_check` -> `robot_params`
  -> `pitch_tune` -> `round2`. Nincs hiba. A `/tmp/gpu_queue.log` éjjel kiürült, a train 04:48-kor újraindult checkpointból (modell nem veszett el).
- Dashboard-szerver (owner, 12-05): CSAK akkor indul, ha az owner review-zni akar (`./review.sh start`); automatikusan soha. A watchdog
  (`aut_24721ea3d001MB3bNnz9vgfA7B`, 30 perc) a `./gpu.sh status`-ból olvas, dashboard nélkül, és csak a `/tmp/gpu_watchdog_alert.log`-ba ír.
- **Hivatalos angol szöveg**: a TF2 closecaption NEM tartalmaz VO-sorokat; a valódi szöveg a `tf2_misc_dir.vpk` ->
  `scripts/game_sounds_vo_phonemes.txt` `PLAINTEXT` blokkjaiban van. Az `english.tsv` Whisper-átirat, HIBÁZIK: 4 gyanús sorból 2-ben tévedett
  (`soldier_trade_12` = "all mine", nem "Oh, man!"; `soldier_mvm_tank_dead01` = "Tank is DOWN, men!"). A Whisper-angolra "javítani" tilos.
  Új tool: `run/tf2_phonemes.py` -> `state/tf2_phonemes_en.tsv` (5686 sor; a beszédsorok 43 %-a fedett, az MvM/compmode/items hangoknak nincs
  phoneme-bejegyzése). Gépi ellenőrző: `run/tf2_line_audit.py` -> `state/review/line_audit.tsv` (3899 vizsgált sor, 438 jelölt:
  number 70, negation 123, question 159, term 109; a term-jelöltek a hivatalos osztálynevek hiányát mutatják, pl. Heavy -> Gépágyús).
  A jelölteket EGY későbbi, kis javító körben kell átnézni (`--only-ids` + RVC), NEM a futó round2 alatt, mert a kliplista fagyott.
- Javítva: SOLDI-0873 ("Visszatér a nagy sas-ostor, hippik!", a féreg-témájú sor helyett). SOLDI-0994 és SOLDI-1349 magyarja HELYES.
  SPY-0261 nyitott: angolul tiszta sikoly, magyarul szarkasztikus mondat; helyes megoldás `rule=rvc_only`, de a fagyott kliplisták miatt később.
- `state/lines.tsv` 25 sorban elavult volt (a `translation/*.tsv` tag-módosításai nem voltak levezetve). `python -m mapping.lines` újraépítette,
  `--check` OK, 26 sor változott (25 + SOLDI-0873), id nem. Kliplisták 16:55-kor lefagytak: a SZÖVEG javítható (futásidőben olvassuk), a
  `rule` oszlopot TILOS átírni.

## 2026-12-02: CPU-s munka (GPU nélkül) - tag-átnézés, hosszillesztés, mérők
- A GPU-sor ÁLL (`./gpu.sh status` = paused, done_steps üres): a helyi Qwen `llama-server` (PID 2166) 23,7 GB-ot foglal, ezért a `resume` nem indul.
  Qwen leállítása (`llm-control stop`) csak az owner jelére; addig a GPU-s lépések nem haladnak.
- Kész: hivatalos TF2-szószedet `mapping/tf2_glossary_hu.tsv` (`run.tf2_glossary`, a játék tf_hungarian.txt-jéből, d3_safe oszloppal); a chunkok új
  `tempo` oszlopot kapnak (HU take / EN hossz, `run.emotion_tags prep`; a régi chunkok mentve: `state/review/emotion/chunks.bak_20261202`).
- FUT: 12 `general` részfeladat (spec `agent/tasks/emotion-tags-02.md`) a tag-átnézésre + rövidítésre; kimenet
  `state/review/emotion/proposals/manual_full_<chunk>.tsv`. Az 1-2. hullám chunkjai: administrator 01-04, blutarch, bombinomicon, redmond,
  mann_brothers, pyro, demoman 01-04, wheatley, engineer 01-04, pauling 01-02, heavy_06, merasmus_04, spy_01, scout 01-07, sniper_01.
- MÉG KIOSZTANI (3. hullám): sniper_02-05, soldier_01-06, spy_02-04. Utána: heavy 01-05, medic 01-03, merasmus 01-03 már átnézett, de a `tempo`-s
  soraikra külön RÖVIDÍTŐ kör kell (heavy 301, medic 145, merasmus 132 jelölt sor).
- Lezárás: `python -m run.emotion_tags apply --dry-run` (nincs SKIP), majd `apply` + `touch state/review/emotion/FULL_REVIEW_DONE` (a GPU-sor round2 erre vár).
- Terv: CPU-s érzelemmérő (audeering wav2vec2 arousal/valence/dominance, EN vs HU delta; modell letöltve `thirdparty/audeering-emotion/`,
  sha256 model.safetensors efa5ac1a..., rev 6eba34a, CC-BY-NC-SA; még NINCS a bootstrapben deklarálva, NINCS mérő-szkript), MOS-becslő, időtérképes tempó.
- Mérés: 2807 klip (22 %) HU take > 1,2x az EN-nél, 1068 > 1,5x; a legrosszabbak: mann_brothers, wheatley, pauling, scout.

## 2026-12-01: EGYETLEN GPU-SOR
- 12-04: train fut (13:24-tól; hiba volt: symlink-adatkészlet -> hardlink, db23e5a). Éles pause/resume teszt tréning közben OK: checkpoint ep. 80 -> folytatás ep. 81-től, epoch-szám változatlan. Tréning-napló: state/log.txt + rvc/logs/tf2hu_<m>/train.log.
- `run/gpu_queue.sh`, vezérlés CSAK `./gpu.sh status|pause|resume` (log `/tmp/gpu_queue.log`, jelzők `state/gpu_queue/`).
- Lépések: bulk1 (heavy-től) -> train (18 modell) -> robot_params -> pitch_tune -> vár FULL_REVIEW_DONE -> round2 -> extra -> rvc/iso mind a 17 -> candidates
  (round 30) -> master src_v11 (pakk NINCS) -> measure -> verify. Watchdog automation 30 percenként (/api/pipeline).
- Mondatonkénti tagek: `pipeline/sentence_tags.fill`; 2836 sor, `changed_ids_full.txt` 3067.

## 2026-11-30: preview v7 telepítve, dashboard, kiejtési szótár
- v7: klipenként EN +3 dB cél; régi -> `out/preview/installed_backup_v5`. Hangmagasság: `run/pitch_plan.py` (RMVPE) -> `state/rvc_params/*.json` (.prev megmaradt).
- Dashboard = v1 kinézet + v2 viselkedés (auto-lejátszás EN->HU, Space = következő, hibagombok, 3 változat A/B/C, hangerő/vékonyság/szó-mérők).
- Kiejtési szótár: `run/d3_lexicon.py` -> `state/review/d3_pronunciation.tsv` (8024 szó, P(helyes)); `mapping/tts_lexicon.tsv` (jelöltek, még nem approved).
- Gépi "maradjon angol" javaslat: 621 klip (`fixes.status='suggested'`, sárga), `revert-keep` lépés visszaállítja az elutasítottat.

## Szabályok (owner)
- Egy klip véglegesítése csak az owner "<beszélő> kész" jelére; tesztek hermetikusak; kis commitok; STATE <= 80 sor.
- Régebbi bejegyzések (preview v1-v6, wave 1-8, F5-szabályok): `git log -p agent/STATE.md`.
