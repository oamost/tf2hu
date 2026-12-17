# Döntések, szabályok, tanulságok

A projekt stratégiája és az owner döntései egy helyen. A feladatlista és az aktuális állás: `../README.md`.

## Owner döntések (érvényesek)
* **Egyszerre egy pipeline-lépéssor fut**; az adott lépésen belüli párhuzamosítás (több beszélő, több folyamat) kötelező, ha a hardver bírja (README "Futtatási szabályok").
* **Nincs kézi meghallgatás** a láncban: minden lépést automatikus mérés (kapu) minősít; egyetlen végső szúrópróba (kb. 20 klip) emberi. **Nincs pilot/részhalmaz-benchmark**: a teljes halmazon dolgozunk.
* **RVC-tanítás:** a legjobb minőség a cél (idő nem szempont), minden beszélőre, előtanított v2 48 kHz súlyokból finomhangolva, ~15 000 lépés beszélőnként (`--target-steps`).
* **Nincs RVC-modell** a Horsemannek (hhh), a Monoculusnak, a robotoknak (bot_worker) és az sfx-nek: az eredeti klip változatlanul települ (`rule=copy`). A 913 nem-beszéd `rvc_only` klip (nevetés, kántorálás, fájdalomhang) a karakter saját RVC-modelljén megy át.
* **A Pyro-nak nincs külön kezelés** (II.5 megszűnt), nincs külön RVC-modell-ellenőrzés (II.4 megszűnt): a modell valódi próbája a magyar klip konverziója (IV.3).
* **mann_brothers:** a két hangú sorok `<|speaker:0/1|>` jelöléssel, két referenciával készülnek; Zepheniah (MB-0027/28) a sor saját hangján.
* **Kiejtési hiba** = egy magyar szó **angolos közelítéssel** kimondva, egy-két hangban torzítva (`siker` → `sziker`, `céltábla` → `széltábla`): a Drama 3 korlátja, seed-cserével nem javítható. **Csak ezekre** megy a fallback (**F5-TTS**).
* **Üres közök** (belső csend ≥ 0,5 s): determinisztikus vágás (0,35 s-ra), és a csendvágott klipekre **tilos az F5**.
* **Minden más hiba** (hallucináció, hurok, lenyelt/extra szó, két ASR nem ért egyet, más szó): normál Drama 3 újrapróba **friss seeddel, legfeljebb 5 körben**.
* **Hossz (mastering):** az eredetinél hosszabb klip **felgyorsul** az eredeti hosszra, legfeljebb **+20 %-ig** (Rubber Band R3, pitch megtartva); a rövidebb klipekhez nem nyúlunk; a gyorsított klipeket a Whisper újra ellenőrzi, a rontók gyorsítatlanok maradnak.
* **A TF2 hangcsere működik secure hivatalos szervereken is** (az owner tapasztalata): `tf/custom/<név>/sound/vo/…`, az eredeti útvonal és kiterjesztés megtartásával, VPK nem kell.
* **Hardver:** a VRAM-ot ~22–23 GB-ig, a GPU-t ~100 %-ig ki kell használni (több párhuzamos folyamat); az asztal reagálóképessége viszont számít: háttérfutás `nice -n 15`, F5 legfeljebb 8 folyamat, Whisper 3 shard, CPU-terhelés ne menjen a magok száma fölé.
* **Az RVC-minőségkapu ki van kapcsolva** (2026-11-27): az owner meghallgatta a heavy, scout és soldier konvertált klipjeit, mind kiváló; a Whisper-WER-alapú ítéletek hamis elutasítások voltak (a hasonlóság és az f0 jó). A **sweep marad** (8 rácspont × 40 klip + pitch-becslés): a maximális minőség a cél, semmit nem hagyunk el. `RVC_GATE=1` visszakapcsolja a kaput.
* **Mind az 5 Drama 3 újrapróba-kör lefutott** (owner döntés), a jó klipek aránya 76,3 % → 80,6 %.
* **A végső QA emberi, a legvégén, a dashboardon** (`./review.sh`): elfogad / elutasít + megjegyzés, az elutasítottakat javítjuk. A dashboardon nincs billentyűparancs (véletlen módosítás ellen). Backend: ASP.NET Core MVC + SQLite.
* **Véglegesítés (2026-11-27):** az owner elfogadása még nem végleges; a klipet az LLM véglegesíti (zárolja) egy review-hullám lezárása után, az owner jelentésére. A véglegesített klip a dashboardon nem módosítható, a javító folyamat nem nyúl hozzá, a leszállított fájlok SHA-256 lenyomata rögzül (`finals` tábla). Az „angol marad” klipek `rule=copy` (`mapping/keep_original.tsv`).
* **Egy RVC-sáv** egyszerre (a GPU-t nem osztjuk meg): a két párhuzamos sáv CUDA OOM-ot okozott.
* A repó gyökerében csak belépési pontok vannak (nincs `.py`, nincs `.txt`): `common/paths.py`, `requirements/`.
* A helyi Qwen (llama-server) a GPU-t foglalja (~24 GB): a Drama 3, a Whisper és az RVC futásához **nem futhat**; a Qwent csak az owner indítja és állítja le (`llm-control`), az LLM nem. A GPU-sor (`./gpu.sh`) akkor fut, ha a Qwen áll; szüneteltetni és folytatni **csak az owner szavára** lehet.
* **A dashboard-szerver nem indul magától** (2026-12-05): csak az owner kérésére, és csak az LLM indítja (`./review.sh start`); a GPU-sor watchdogja a `./gpu.sh status`-ból olvas, nem a dashboardból.
* **A review v2-ben az F5 megszűnt** (2026-11-30): minden javítókör 3 Drama 3 jelöltet (3 seed) készít; a második elutasításnál az LLM szószintű átfogalmazást ír. A klipid-listák (`bulk_regen*`, `extra_variants`) az első írás után fagyottak; a `rule` oszlopot ilyenkor nem írjuk át.
* **Amit egy újabb modell vagy verzió leváltott, a régi törölhető** (owner, 2026-12-08): az új változat ellenőrzése (A/B, teszt) után a régit töröljük, nem archiváljuk. A TensorBoard-logok és a 2026-12-02-i mentés törölve.
* **UTMOSv2 elvetve, kód és súly törölve** (mérve 2026-12-08, 40 klip): az eredeti angol játékklipek átlag-MOS-a 1,84, a nyers magyar take-eké 2,31 (EN–HU −0,47), a take-szintű Spearman a −WER-rel r = 0,25, a „legjobb take” 65 %-ban eltér az A-tól. A becslő a kiabált/stilizált sort bünteti, a tiszta TTS-t jutalmazza, ezért se kapunak, se rangsorolónak nem jó. Új mérő csak akkor kerül a kapuba, ha a saját klipjeinken egyértelműen jobb.
* **Canary-1b-v2 harmadik ASR-vélemény, nem a kapu cseréje** (mérve 2026-12-08, 40 klip): ítélet-egyezés a Whisperrel 36/40, a BuzzASR-rel 34/40, mindhárom 32/40; az átlag-WER a Drama 3 szöveghez 0,534 (whisper 0,479, buzz 0,457), tehát nem egyértelműen jobb. A Whisper nyelvi modellje elfedhet kiejtési hibát; a 8 nem egyhangú klipet (ADMIN-0199, DEMOM-0784, ENGIN-0101, ENGIN-0541, HEAVY-0253, HEAVY-0704, HEAVY-0957, HEAVY-1336) az owner füllel dönti el.
* **Az `english.tsv` Whisper-átirat, nem hivatalos szöveg** (2026-12-06): fordítást csak a játék `game_sounds_vo_phonemes.txt`-jéből kinyert szöveg (`state/tf2_phonemes_en.tsv`) alapján javítunk.
* **A 3. fázis (`./v3.sh derive`) csak akkor indulhat, ha minden elutasított klip ki van javítva** (0 nyitott elutasítás); hamarabb semmiképpen (owner, 2026-12-14). A parancs kódból visszautasít (`run/v3_derive_db.py: open_rejects`), kerülő út nincs.
* **Visszhang-utófeldolgozás a végén** (owner, 2026-12-14): ha a teljes anyag kész és az elutasítottak száma nulla, az administrator, bombinomicon, blutarch, mann_brothers és redmond klipjeire enyhe visszhang kell (az eredeti angoljuk is visszhangos). A zárolt fájlokat nem módosítjuk, az effekt a kiszállított fájlokra kerül a végső build lépésében; terv: README 4.7, feladat: V3.7.

* **A végleges 2. generációs baseline: gain 1,80, bass +9,4 dB @ 110 Hz, limiter 0,97, echo az 5 beszélőn** (owner, 2026-12-17): először a 2026-12-17-i preview build paraméterei (1,75 / +9,2 dB; előtte 1,40 / +8,0 dB) lettek a baseline, majd a végső érték 1,80 / +9,4 dB (`mapping/gen2_baseline.json`, a korábbi a `previous` mezőben). Minden véglegesített magyar klipre vonatkozik, a származtatott MvM-sorokra is; az echo (`mapping/gen2_effects.json`) csak az administrator, blutarch, bombinomicon, mann_brothers és redmond hangján. Minden további kísérlet innen indul és az 1. generációs masterekből renderelődik. **Release-verzió: 0,95**, készítő: Teket Dávid (`mapping/release.json`, ebből készül a 7z neve és a `TELEPITES.txt`).

## Mérések és tanulságok (miért van így)
* **A Whisper-kapu hosszfüggő** (1 szó CER ≤ 0,2; 2–3 szó WER ≤ 0,34; 4–8 szó ≤ 0,25; 9+ szó WER ≤ 0,2 és CER ≤ 0,15), mert a klipenkénti WER rövid szövegen kvantált, és a Whisper large-v3 magyar saját hibája ~17,5 % (FLEURS). Azonos betűk eltérő szóelválasztással (`ellenőrzőpont`/`ellenőrző pont`) jók (`nospace`).
* **A kapu átenged egyetlen torzult szót** (`siker`→`sziker`: CER 0,2 = a határ; három szóból egy rossz: WER 0,33 ≤ 0,34). Ezért a kiejtés-besorolás (két ASR: generikus + magyar finomhangolt Whisper, `pron_class`) a **jó** klipekre is lefut (`pron_check --scan-ok`), és konszenzus esetén (mindkét ASR ugyanazt a szót hallja torzultnak) F5-re megy.
* **Az F5 a referencia akcentusát is klónozza.** Egy Drama 3 klip referenciával az F5 örökölte a torzítást (a rejtett halmazon csak ~6 % javult); ezért a referencia **anyanyelvi magyar** (Piper `imre`/`berta`), a hangszínt az RVC úgyis cseréli. Az F5 így is a hibás halmaz ~25–40 %-át javítja; klipenként a jobb take marad.
* **A Drama 3 újrapróba körönként a hibás klipek ~15–25 %-át javítja** (a nehezebbek fogynak), ezért drága, de az egyetlen eszköz a nem kiejtési hibákra.
* **A hossz:** a magyar TTS klipek 52 %-a hosszabb az eredetinél, 22 %-a ≥ 15 %-kal rövidebb (medián arány 1,02, de nagy szórás). A rövidebb klip nem gond; a hosszabbakat +20 %-ig gyorsítjuk (kb. 2900 klip illeszkedik teljesen, a maradék átnyúlás mediánja 0,34 s).
* **Beszélő-hasonlóság (ECAPA):** az EER a 17 karakter között 22,9 % (rövid, kiabált játékklipek), ezért a hasonlóság **beszélői átlagkapu** (z-norma, kalibrált), nem klipenkénti kemény küszöb.
* **Drama 3 futtatás:** 10 CPU-ra kiszervezett réteg ~21 GB, ~0,85× valós idő; 8 réteg ~24 GB (OOM-határ, a batch-ek fele elbukott); egy folyamat fér a kártyára. Egy hibás sor (`Drama 3 ended before producing an audio frame`) a batch többi sorát is vitte: a futtató felezéssel újrapróbálja, így csak a hibás sor marad ki.
* **A verifier „jobb take marad” logikája** a take-ek archív nevére épül (`_takes/<klip>.attempt<N>.wav`): ugyanaz a hang több sorban szerepelhet, ezért a keresés a *létező* archívumok közül választ (a visszacserélt `swapped=1` sorok kimaradnak a jelöltekből). Egy korábbi hiba emiatt ~350 jó klipet rontott el; javítva és tesztelve.

* **RVC-sweep VRAM:** a sweep egy pontja ~13 GB-ot használ (Whisper + RVC-hívás együtt), a konverzió ≤ ~11 GB; két sáv ~24 GB → CUDA OOM, és a sweep az összes pontot 0/40-nel zárta, ráadásul „nyertest” írt. Ezért: egy sáv, és a sweep csak ≥ 90 %-ban sikeres pontból választ.
* **Üres azonosítójú sorok:** 584 / 913 nem-beszéd `rvc_only` sornak nincs id-ja a `lines.tsv`-ben; az id-re épülő lépések csendben kihagyták (az `rvc_batch` és a `mastering`). Azóta `NS-<sha1(út)[:10]>` (`row_key`).
* **Nem hermetikus teszt:** egy teszt a valódi `state/rvc_params/heavy.json`-t olvasta, és elbukott, amint a sweep megírta. A tesztek soha nem olvashatják a valódi `state/`-et.

## Gyakori buktatók
* `pgrep`/`pkill -f` mintája a saját shell parancssorát is eltalálja: `[r]vc_train` alakot használj, külön hívásban.
* Egy leállított F5/retake menet után előbb a klipeket ellenőrizni kell (a törölt `run/native_f5.sh` 0. lépése), különben az új menet az archív név ütközése miatt kihagyja őket.
* Az `rvc_env` torch 2.7.1+cu118, az F5/gate torch 2.9.1+cu128: külön környezetek, ne keverd.
* Futó bash-scriptet nem szerkesztünk (a bash menet közben olvassa): előbb leállítjuk, javítjuk, újraindítjuk (a lánc jelzőfájlokkal folytatható).
* A `tts_batch` a hibás sorokat a retake előtt félreteszi (`_takes/`): megszakítás után `python -m run.restore_missing --all`.
