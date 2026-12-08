# Kutatási jelentés: a tf2hu pipeline összevetése a 2026. decemberi nyílt, helyben futtatható állapottal

Készült: 2026-12-08. Módszer: öt témánként külön webes kutatás (HF/GitHub/arXiv elsődleges források, a kulcsállításokat kézzel is ellenőriztem) + Reddit (anekdotikus).
**Semmit nem módosítottunk és nem teszteltünk helyben**: ez irodalmi és verzióellenőrzés, a minőségi állítások mérés nélküliek. Részletes jegyzetek: `agent/notes/research-{tts,vc,metrics,audio-post}.md` (nem commitolt).
Feltétel: csak ingyenes, nyílt súlyú, egy 24 GB-os kártyán helyben futtatható megoldás számít.

## 1. Röviden: mit érdemes tenni (hatás × kockázat szerint)

| # | Javaslat | Miért | Kockázat / megjegyzés |
|---|---|---|---|
| 1 | **A hosszprobléma célzott kezelése: hosszvezérelt TTS vagy a felvétel végének igazítása** a sima +20 %-os nyújtás helyett | Magyar klipjeink 52 %-a hosszabb az angolnál. Az OmniVoice a `duration=<mp>` paraméterrel **pontos kimeneti hosszt** ad; az IndexTTS-2.5 `duration_factor` 0,5–2,0 (de nincs magyar). A `dub-anything` projekt a sort a színész idejére méretezi, és a felvételt oda igazítja, ahol az eredeti elhallgat | OmniVoice-nál nincs érzelem-tag, a tömörítés minősége 0,6–0,9× aránynál mérendő |
| 2 | **Drama 3 V2 + audio.cpp v0.9.7 A/B** a makacs sorokon (`generation_limit_reached`) | Mindkettő ingyenes frissítés; a V2 a fishaudio 2026-10-29-i csere-checkpointja | A hangok sorról sorra eltérhetnek: csak a hibás sorokra, nem tömegesen, és csak a sor lefutása után |
| 3 | ~~RVC 2.3.260718 FCPE f0-val~~ **elesett: nincs frissítés** (2026-12-08 helyesbítés) | A mi `81eed5e` checkoutunk (2026-08-04) **újabb** a 2.3.260718 címkénél (2026-07-20), az `origin/main` csúcsa; a címke a mi commitunk őse, 15 commit van köztünk | az FCPE kód már benne van, a `torchfcpe` telepítve a `rvc_env`-ben; a használatához csak az adapter (`pipeline/rvc_convert.py`, ma csak `pm`/`rmvpe`) kellene |
| 4 | **Seed-VC (v2) beszélőnkénti finomhangolás** mint RVC-alternatíva A/B-ben | Nincs TTS→RVC kaszkád-kettősség; 1 klipből is finomhangolható | **GPL-3.0**; kiabált beszédre nincs bizonyíték; `convert-style` kikapcsolva (csak hangszín) a biztonságos mód |
| 5 | **Mérők cseréje/bővítése:** magyar ASR (Canary-1b-v2, BuzzASR/hungarian), beszélő-hasonlóság (ReDimNet2), MOS (UTMOSv2) | A mostani kapu gyenge (Whisper hu WER ~17,5 %, ECAPA EER 22,9 %) | A MOS-becslők kiabált/stilizált beszéden torzítanak; a végső ítélet emberi marad |
| 6 | **Az eredeti előadás átvitele** (a TTS-t a színész saját előadásával promptolni, prozódia-vezérlés) | A `dub-anything` ezt teszi (a kiabálás kiabálás marad); nálunk csak tag + referencia | Nincs nyílt, magyarra használható kész megoldás; Vevo2 súlyai nem elérhetők |
| 7 | Hangutómunka: **nincs mit cserélni**: Rubber Band 4.0.0 a legújabb, az Inworld izolátornak nincs újabb verziója | Az izolátor a tiszta forráson amúgy sem csinál semmit | A generatív restaurálók (DIAMOND, Sidon, Resemble Enhance) szavakat módosíthatnak |

## 2. Verziótábla: amit használunk és ami azóta megjelent

| Komponens | Nálunk (beállítva 2026-11-24/26) | Legújabb ellenőrzött | Dátum | Érdemes? |
|---|---|---|---|---|
| Drama 3 GGUF (Jmica) | a 2026-10-16-i V1 (`17a5b40`, a 10-13-i eredeti csomag) | **V2** a `main`-en (`060acc8`) | 2026-11-05 (a fishaudio 10-29-i checkpointjából) | igen, A/B |
| audio.cpp | v0.9.6 (`04a37f2`) | **v0.9.7** | 2026-11-30 | igen (új modellcsaládok, KittenTTS 2, Rumble-2-Flash) |
| F5-TTS upstream | az `alt_tts_env` verziója | **1.2.0** | 2026-11-26 (hosszabb kontextus, rope-javítások) | fallbackhez, alacsony |
| Maxdorger29/f5-tts-hungarian | `b3770be` | ugyanaz (nincs újabb) | 2026-07-23 | nincs teendő |
| RVC WebUI | `81eed5e` (2026-08-04, az `origin/main` csúcsa) | a 2.3.260718 címke (2026-07-20) **régebbi**, tehát nincs újabb | 2026-08-04 | nincs teendő (helyesbítés: a korábbi „2.3.260718 újabb” állítás téves volt) |
| Applio | – | 3.7.2 | 2026-11-19 | ONNX-export, minőségben nem jobb |
| Whisper large-v3 + Trendency hu | large-v3 + `Trendency/whisper-large-v3-hu` | `BuzzASR/hungarian` (Whisper-large-v3 FT, MIT): FLEURS hu WER 14,7, CV25 10,45 | 2026-09 | igen, második ASR-nek |
| – | – | `nvidia/canary-1b-v2` (CC-BY-4.0): **FLEURS hu WER 12,9** | – | igen, legjobb ellenőrzött magyar szám |
| ECAPA-TDNN (2020) | `speechbrain/spkrec-ecapa-voxceleb` | **ReDimNet2/2+** (Interspeech 2026): 0,287 % EER (Vox1-O) | 2026 | igen; rövid, kiabált klipekre csak a stressz-teszt analóg |
| audeering A/V/D érzelem | `wav2vec2-large-robust-12-ft-emotion-msp-dim` | nincs bizonyított utód (emotion2vec+ osztályalapú, nem A/V/D) | – | marad |
| Inworld voice-isolator | `9b0285b` | nincs újabb (v1; a v2 restaurálás tervben) | ~2026-11 | marad |
| Rubber Band | 4.0.0 | 4.0.0 | 2024-10-25 | marad |
| MOS-becslő | nincs | UTMOSv2 (SLT 2024), DNSMOS-Pro, NISQA, SQUIM | – | kiegészítésnek, torzítási figyelmeztetéssel |

## 3. Szakaszonként

### 3.1 TTS (magyar, nyílt, helyben)
- **OmniVoice** (k2-fsa, Apache-2.0, 612M, Qwen3-0.6B alap, 600+ nyelv): **a magyar megerősített** (`hu`, 255,8 óra tanítóadat), RTF 0,025 (H100), a közösség szerint 4–5 GB VRAM (anekdotikus). Egyetlen nyílt modell, ami **pontos hosszt** ad. Gyenge pont: érzelem csak `[laughter] [sigh]`-szerű jelekkel, nincs a Drama 3-hoz mérhető érzelemtag-rendszer. Magyar finomhangolását nem találtuk.
- **Drama 3 (fishaudio, MoE, 35B/3B aktív):** a reddites közvélemény szerint a legjobb nyílt TTS (r/LocalLLaMA, 39 pont). A magyar minőségéről nincs forrás (csak „83 nyelv” címke); a saját mérésünk szerint angolos közelítéssel ejt egyes magyar szavakat. Licenc: Fish Audio kutatási/community licenc, **nem kereskedelmi**.
- **Kizárva magyar hiányában:** IndexTTS-2/2.5 (zh/en/ja/es/ar; viszont van `duration_factor`), Chatterbox Multilingual (23 nyelv, magyar nincs; 2026-08-ban visszavonták), CosyVoice 3, VibeVoice, Higgs Audio, VoxCPM, Kokoro, Dia, Orpheus, MaskGCT/Vevo. **XTTS-v2** tud magyarul, de CPML (nem kereskedelmi) és elhagyott. A BME Profivox DNN-nek nincs nyílt súlya.
- **Nem ellenőrzött:** Fish S2 Pro (5B, 2026-03) magyar támogatása és VRAM-igénye; VoXtream2/3 (állítólag változtatható beszédtempó), Sidon.

### 3.2 Hangkonverzió és prozódia-átvitel
- Az **RVC** 2.3.260718-ban FCPE f0-kivonót kapott (a mi checkoutunk már tartalmazza), de a „v3” előtanított súly még csak beharangozott. A Seed-VC V2 az egyetlen futtatható, szkriptelhető „akcentus/érzelem-konverziós” kapcsoló, de **GPL-3.0**, és kiabált beszédről nincs olvasott bizonyíték.
- kNN-VC (képzés nélkül, a forrás prozódiáját pontosan megtartja, hangszíne az RVC alatt van; karbantartási üzemmód), OpenVoice v2 (2025-04 óta nincs commit, gyengébb hasonlóság): nem versenytárs.
- **Kis adat:** a Seed-VC README 1 klip / ~100 lépés finomhangolást dokumentál; az Applio dokumentációja 30 perc alatt batch 4-et javasol; az RVC `.index` aránya a hangszínhűség és a forrásprozódia szivárgás közti egyensúly. Egy közösségi leírás szerint 6–7 percnyi adaton az ECAPA-hasonlóság 0,81-ről 0,94-re nőtt (anekdotikus).
- **Prozódia-kutatás:** a X-Dubbing (arXiv 2610.32042, 2026-10-23, időkeretes fordító + hang) és a Vevo2 (prozódia-központú, stílusmegtartó VC) a „színészi előadás megtartása” irányba mutat, de **nincs kiadott kód/súly**, ma nem futtatható.

### 3.3 Mérők
- **ASR:** a Canary-1b-v2 (FLEURS hu 12,9 %) és a BuzzASR/hungarian (14,7 % / CV25 10,45 %) jobb az általános Whisper-nél; a Parakeet-tdt-0.6b-v3 (15,7 %) nem hoz előrelépést. Kapunak érdemes **két, eltérő architektúrájú** ASR egyezését kérni (a mostani Whisper + Trendency egy családból való).
- **Beszélő:** ReDimNet2+ a rövid/zajos feltételekre mutat javulást (26 feltételes stressz-teszt 7,21 % → 1,99 % EER).
- **Érzelem:** a mostani delta-megközelítésnek (HU–EN) nincs bizonyított utódja.
- **MOS:** az UTMOSv2 gyakorlati; a 2026-os munkák szerint a MOS-becslők nem olvasott, stilizált beszéden torzítanak, tehát csak rangsorolásra, nem abszolút kapuként.
- **Prozódia-összevetés:** a 2026-os szinkron-értékelések CPS-arányt, ΔDuration-t, AutoPCP-t, f0/ütem/szünet-korrelációt használnak (COMPASS, EMNLP Findings 2026; arXiv 2606.31055); mi csak a hossz- és érzelem-deltát mérjük.

### 3.4 Hang-utómunka
- A generatív restaurálók (DIAMOND 2026, Sidon, Resemble Enhance, VoiceFixer) angol nyelvre mértek, **hiányzó tartalmat generálhatnak** (CER-farok); egyik sem dokumentáltan a metálos RVC-műterméket célozza (nem talált forrást). A ClearerVoice/MossFormer2 zajszűrő, nem restaurátor.
- **Időnyújtás:** a Rubber Band `--timemap` az 1.5-ös verzió óta létezik (kulcspontos időtérkép); van neurális (STSM-FiLM, arXiv 2510.02672). A „1,2× fölött hallható” határra **nem találtunk elsődleges forrást**; a javasolt út a hosszvezérelt szintézis.
- **Hangerő:** az EBU R128 400 ms-os blokkokra és −70 LUFS abszolút kapura épül; a 3 s-nál rövidebb klipeknél az integrált mérték megbízhatatlan, az `ffmpeg loudnorm` lineáris módja ≥ 3 s-ot kíván. A mi aktív-beszéd alapú egyeztetésünk védhető. Játék-dialógus célszintekre nem találtunk forrást.
- **Kodek:** a TF2 VO tényleges mp3-beállítása nem ellenőrzött.

### 3.5 Szinkron-gyakorlatok
- **Hosszvezérelt fordítás:** Won és mtsai (EMNLP 2025 demo): a forráshang időtartamából **fonémaszámot** jósolnak, és az LLM-et addig promptolják újra, míg a fordítás belefér; 24 % relatív átfedés-javulás a korlátlan fordításhoz képest (EN/ES/KO). Ez az, amit mi kézzel/LLM-mel tettünk a rövidítéskörben; egy iteratív, automatikus ellenőrzéssel (fonémaszám vs. klip hossz) zárt hurokká tehető.
- **dub-anything (swax) tanulságai:** (a) hossz előrejelzése szintézis előtt; (b) minden felvétel a színész elhallgatásához igazítva, nem egyenletesen nyújtva; (c) a TTS a színész saját előadásával promptolva; (d) ASR-visszaellenőrzés legfeljebb 3 újrapróbával. Ára: 90 perc videó ~4,1 óra egy RTX 4090-en.
- **Nem ellenőrizhető** (a keresések romlottak, CAPTCHA): magyar szövegnormalizálás (huspacy, num2words-hu, espeak-ng hu), G2P-erőforrások (BME/SZTAKI), játéklokalizációs időzítési gyakorlat, hivatalos magyar TF2-névlista állapota. TF2-re készült AI-szinkron rajongói projektet nem találtunk.

## 4. Reddit (anekdotikus, nem elsődleges)
| Szál | Pont / komment | Mit mond |
|---|---|---|
| r/LocalLLaMA „open-source dubber that keeps each actor’s own voice, fully local (OmniVoice + Whisper)” | 41 pont (95,6 %), 20 komment, 2026-10-14 | a dub-anything leírása; OmniVoice-szal egy 2 órás film ~10 óra; Mel-Band Roformer + Silero VAD + Whisper large-v3 |
| r/LocalLLaMA „What is currently best open source TTS model…” | 39 pont / 44 komment | a legfelső komment: „Fish Audio Drama 3 is the best IMO” |
| r/LocalLLM „Mimvox” | 12 pont, 2026-11-20 | OmniVoice 4–5 GB; IndexTTS-ről váltott: „ugyanolyan érthető, közelebbi, 4× gyorsabb”; RVC 6–7 perc adaton hasonlóság 0,81→0,94 |
| r/tf2 „Medic voice actor started selling AI slop?” | **2788 pont / 281 komment**, 2026-11-21 | a TF2-közösség erősen ellenséges a mesterséges hangokkal szemben (a legfelső komment a hangszínész tagadása): ha a projekt nyilvános lesz, az **átláthatóság és a keretezés** számít |

## 5. Licencek röviden (mind személyes használatra, terjesztés külön mérlegelendő)
Drama 3: Fish Audio kutatási/community licenc (nem kereskedelmi). F5 hu: CC-BY-NC-4.0. audeering érzelemmodell: CC-BY-NC-SA. Seed-VC: GPL-3.0. OmniVoice: Apache-2.0 (Xiaomi). IndexTTS: egyedi „bilibili Model Use License” (visszavonható, korlátozásokkal). XTTS-v2: CPML. Inworld izolátor: Apache-2.0. Vevo2 súlyok: nem ellenőrizhető.

## 6. Javasolt kísérletsor (a GPU-sor lefutása UTÁN, mérés nélkül semmit nem cserélünk)
1. **Hossz-A/B (legnagyobb nyereség):** a legrosszabb 100 klipen (mann_brothers, wheatley, pauling, scout) OmniVoice `duration=` az eredeti hosszra vs. a mostani Drama 3 + nyújtás; mérőszám: whisper+Canary egyezés, érzelem-delta, vékonyság, owner hallgatás (A/B/C dashboard).
2. **Drama 3 V2 + audio.cpp v0.9.7** a `generation_limit_reached` soron (a `verify` hiánylistáján).
3. ~~FCPE vs rmvpe~~ elesett: az A/B-ket elengedtük, és az RVC már a legfrissebb (`81eed5e`).
4. **Seed-VC fine-tune** két beszélőn (egy nagy: heavy; egy kicsi: pyro), `convert-style` ki, kiabált mintákon külön meghallgatva.
5. **Mérő-csere:** ReDimNet2 az ECAPA helyett, második ASR (Canary), UTMOSv2 csak rangsorolásra; a mostani kapuval való egyezés mérése.

## 7. Korlátok
Minden verzió/dátum az elsődleges oldalakról való, de **semmit nem futtattunk helyben**; a VRAM-számok (az enyéinken kívül) gyártói vagy közösségi állítások. A Drama 3 magyar minősége, az OmniVoice magyar prozódiája és tömörítési minősége, a Seed-VC kiabált beszéden mutatott viselkedése és a Fish S2 Pro magyar támogatása **nem ellenőrzött**. A Reddit-szálak felső kommentjei részben nem voltak olvashatók (átirányítás a feedre). A kutatást DeepSeek worker végezte, a kulcsállításokat (Drama 3 V2, audio.cpp v0.9.7) kézzel ellenőriztem.

## Összevetés a profi AI-szinkron pipeline-okkal (2026-12-08)

Források (olvasva): ElevenLabs „Introducing Dubbing v2" (2026-05-28, frissítve 2026-11-03, https://elevenlabs.io/blog/introducing-dubbing-v2);
STEB benchmark (arXiv 2606.25529, 2026-06-24); Reddit (anekdotikus): r/AIToolBench „AI for dubbing a videogame" (2026-11-28, 12 pont, 10 komment),
r/skyrimmods „How far are we from real-time AI voice dubbing…" (2026-10-15, 0 pont, 25 komment). Nem olvasva (403): AK Journals „A human-centered framework for multilingual AI dubbing" (2026-10-22).

| # | Szempont | Profi gyakorlat (2026) | Nálunk |
|---|---|---|---|
| 1 | Forrásszöveg | ASR-átirat, emberi javítással | a játék hivatalos szövege (43 %), máshol Whisper; ez jobb az átiratnál |
| 2 | Előadás átvitele | az élvonal (ElevenLabs Dubbing v2) közvetlenül az eredeti előadásra kondicionál (hanglejtés, tempó, hangsúly) | klónozás az eredeti angol klipből + az angol mért hangerejéhez/aktivációjához igazított tagek; részleges |
| 3 | Időzítés | időzítés-tudatos fordítás (sync-aware), hossz-illesztés | korábbi hosszra illesztett fordítás + mastering-gyorsítás ≤ +20 %; a Drama 3 `[audio tokens: N]` hossz-tippjét nem használjuk |
| 4 | Hang | hangklón | klón + karakterenként, a játék saját hangjain tanított RVC (ember/robot külön): a tipikusnál erősebb karakterhűség |
| 5 | Kiejtés | lexikon / SSML / IPA a saját motorban | a Drama 3-nak nincs fonéma-bemenete: mért szótár + kézzel ellenőrzött szócserék + élő tanulás (kényszermegoldás, de mérésen alapul) |
| 6 | Jelöltek és gépi QA | 1–néhány take, WER, hanghasonlóság, MOS-becslő | 10 take/sor, két hallgató (Whisper + nyelvi modell nélküli CTC), némaszűrő, rangsor; MOS-becslő nincs (az UTMOSv2 a saját klipjeinken elbukott), hanghasonlóság és érzelem-eltérés nincs a rangsorban |
| 7 | Nem-verbális hangok | a STEB szerint a legjobb rendszereknek is gyenge (2,31/5) | a tiszta nem-beszéd angolul marad, a mormogás az eredetiből RVC-vel: helyes döntés |
| 8 | Hangerő | broadcast-szabvány (EBU R128) | klipenként az angol eredeti LUFS-ához igazítva, −1 dBTP |
| 9 | Emberi átnézés | mintavételes QA, nyelvi szakértők | minden sort ember választ ki: a tipikusnál alaposabb |

Ami hiányzik (lehetséges következő lépések, egyik sem blokkolja az indulást): az érzelem-eltérés (EN↔HU aktiváció) és a hossz-egyezés beemelése a rangsorba (CPU, olcsó);
hanghasonlóság (ECAPA) a rangsorban; hossz-tipp a Drama 3-nak a túl hosszú soroknál; közvetlen előadás-átvitel (hanglejtés-görbe) – ez kutatási szint.
