# Pipeline v3: tiszta lap (5 változat/klip, kiejtés-elébemenés, egyben futó lánc)

Állapot: **TERV, jóváhagyásra vár** (2026-12-08). Semmi nem épül és semmi nem törlődik, amíg az owner nem hagyja jóvá. Készítette: LLM-asszisztens az owner kérésére.

## 1. Miért és mit akarunk
- A Drama 3 V1 takek eredménye felemás volt; a V2-re átálltunk. Az owner **tiszta lapot** akar: a már legenerált hang eldobható.
- A kiejtési hibákat **elébe kell menni**: a fordítás minden szavát át kell nézni úgy, mintha mi lennénk a Drama 3, és ahol a kiejtés garantáltan hibás, szót cserélni (pl. „szanitéc" → „doki", „gépágyús" → „nehézfiú").
- **Minden angol megszólaláshoz legalább 5 magyar változat** (külön Drama 3 seedekkel); ha az 5-ből egyik sem jó, **+3 változat más szöveggel**.
- Generálás közben az owner már **kézzel review-zhat a dashboardon**, ezért a lánc kötegenként egyben fut: magyar szöveg → Drama 3 (5 hang) → RVC mind az 5-re → mastering → mérés/ellenőrzés mind az 5-re.
- Maradnak: az RVC-modellek (véglegesek) és a bevált elemek. Minden legyen **failsafe**. Jelentések: egyoszlopos, számozott táblázat.

Nem-célok: az RVC újratanítása; a hosszprobléma kezelése (az owner kihagyta, a mastering mostani szabálya marad); a játékba telepítés a review előtt; gépi „elfogadás" az owner füle helyett.

## 2. Amit mértünk és olvastunk (a döntések alapja)
| # | Tény |
|---|---|
| 1 | 12 728 sor: **11 181 TTS-beszédsor** (8,24 óra eredeti hang, medián 2,06 mp), 1481 `copy` (464 beszéd + 871 nem-beszéd az owner „maradjon angol" döntéséből, 146 sfx/roster), 66 `rvc_only`. A TTS-sorokban 46 272 szóelőfordulás, **7773 egyedi szó** (5089 csak 1–2×, 670 szó ≥10×). |
| 2 | A V1-es mérésekben **2083 sorra (18,6 %) egyetlen elfogadható take sem készült** (átlag ~4 take/sor után sem). Ezek 55 %-a 1–2 szavas sor: a rövid sorokon az ASR-kapu zajos (pl. „most doki" → hallott „amost doki" = bukó), tehát a mérés is hibás, nem csak a TTS. |
| 3 | A `d3_pronunciation.tsv` 8024 szót mér (4782 mért, ebből 1459 ≥20 take, 234 ≥100 take): P(helyes) < 0,35 a szavak 6,8 %-a (756 sor), < 0,5: 11,9 % (1800 sor, 16 %), < 0,7: 22,8 % (4810 sor, 43 %). A megoldatlan sorok 19 %-ában van P<0,35 szó, 33 %-ában P<0,5, 64 %-ában P<0,7; 747 megoldatlan sorban nincs P<0,7 szó (rövid indulatszavak, ASR-zaj). **Következtetés: a szócsere sokat segít, de önmagában nem elég; kell a jobb mérés és a több változat.** |
| 4 | A Drama 3 hivatalosan támogatja a magyart (`hu` a nyelvlistán), a riport magyar mérést nem közöl. **Fonéma-/kiejtésjelölés magyarra nincs:** a `<\|phoneme_start\|>` csak a Fish felhős API-jában dokumentált (angol CMU, kínai pinyin, japán romaji), a Drama 3 saját vezérlőszintaxisában (riport, 10. táblázat) nincs. Ami van: pont- és hatókör-tagek, stílus-előtag, rendezői megjegyzés, relatív megjegyzés, **`[language: hu]` nyelvi tipp** (sosem hangzik el, a kimenetet kondicionálja) és **`[audio tokens: N]` hossz-tipp**. A `previous_takes` szerkesztés-folytatás a teljes take-et újragenerálja (hang és stílus marad), szó szerinti javítás nincs dokumentálva. Magyar kiejtési közösségi tipp nem található (HF, GitHub, Reddit). |
| 5 | Nálunk `top_k=30`, `temperature 1,0`, `top_p 0,9`, `max_tokens 512` (a Fish publikált értéke is `top_k 30`); a motor alapértéke és a HF Space `top_k` korlát nélküli. A némaság okát a fejlesztő a `top_k=30`-ban gyanítja: **kis GPU-s mintán eldöntendő, nem feltételezés**. |
| 6 | Mért költség (V1, a 3 változat + RVC + izolátor + mastering együtt): **~4–7 mp/take**. Az 5 változat × 11 181 sor = 55 905 take ≈ **95–110 óra** (+ alternatív take-ek) → **~4–5,5 nap** folyamatos GPU. |
| 7 | A helyi Qwen **fut** és a GPU-t foglalja (23 GB): a szöveges munka (Qwen) és a generálás (Drama 3) **egymás után** lehet, nem egyszerre. |

## 3. Szabályrendszer: mi lesz belőle és hogyan
| # | Anyag | Mi lesz belőle |
|---|---|---|
| 1 | **11 181 beszédsor** (`rule=tts`) | Átnézett magyar szöveg → Drama 3 V2, 5 seed → RVC (a beszélő saját modellje: ember/robot) → izolátor → mastering (LUFS az angolhoz) → mérés → 5 jelölt a dashboardon; az automatikus rangsor csak javaslat, az owner dönt. |
| 2 | MvM robot sorok (3538 a TTS-ben) | ugyanez, de a `_robot` RVC-modellel; a klónreferencia a robot angol klip |
| 3 | `mann_brothers` kétszereplős sorok (28) | `<redmond>`/`<blutarch>` jelölés, két referencia, beszélőcímkék; ugyanaz a lánc |
| 4 | **464 `keep_original` beszédsor** | **angol marad** (bájtazonos másolat), az owner korábbi döntése; újranyitás csak az owner kérésére |
| 5 | 871 nem-beszéd `keep_original` + 146 sfx/hhh/monoculus/bot_worker | **angol marad** (bájtazonos másolat) |
| 6 | 66 `rvc_only` (pl. Pyro mormogás) | az eredeti angol hang megy át a beszélő RVC-modelljén, TTS nincs; mastering |
| 7 | Hivatalos osztályok/fogalmak (`mapping/tf2_glossary_hu.tsv`, 438 szó, `d3_safe`) | marad a hivatalos szó, ha a Drama 3 kimondja; ha mérten/jósoltan nem, **elfogadott becenév** (lásd 9. pont döntés) |
| 8 | Számok, rövidítések | szóval kiírva; a szám-poénok (pl. „négyszázezer") megmaradnak, kiejtés-átírással, ha kell |
| 9 | Ha az 5 + 3 változat egyike sem megy át a kapun | a sor `megoldatlan` jelzéssel a dashboardra kerül, a legjobb jelölttel; javaslat: „maradjon angol" (sárga), az owner dönt |

## 4. Kiejtés-elébemenés (a szöveg rétegei)
1. **Mért alap:** a 8024 szavas P(helyes) tábla (V1). A V2 súlyai mások, ezért a legkockázatosabb és leggyakoribb szavakat a V2-n **újra kell mérni** (szóklinika).
2. **„Légy a Drama 3" jóslás (LLM):** minden egyedi szóra: a várható kiejtés magyar betűkkel + kockázat (HIGH/MEDIUM/LOW) + ok-kód (jövevényszó, hosszú magánhangzó, kettőzött mássalhangzó, szóvégi zöngétlenedés, digráf, összetett szó, indulatszó, toldalékhalmozás). **Először vakon kalibráljuk 285 mért szón** (135 rossz, 150 jó; a találatokat a jósló nem látja), és csak akkor használjuk a nem mért szavakra, ha a pontossága elég (a küszöböt az eredmény alapján rögzítjük).
3. **Szócsere (LLM, sor szinten, nem vak behelyettesítés):** a toldalék és a mondat is igazodik („szanitécet" → „dokit"). Minden kockázatos szóra legfeljebb 3 alternatíva: (a) szinonima, (b) elfogadott becenév, (c) fonetikus átírás/kötőjeles bontás. Az alternatívák is megkapják a jóslást; a **szóklinikán** (V2, 3–4 seed, 3 ASR) csak a bizonyítottan jobbak maradnak.
4. **Teljes fordítás-átnézés (Qwen + minta-ellenőrzés):** mind a 11 181 sor: jelentés a hivatalos angolhoz (`state/tf2_phonemes_en.tsv`, 43 % fedett; a többin a Whisper-angol csak gyanújelzés), kiejtés-kockázat, tagek megtartása, hivatalos nevek szabálya. Kimenet soronként: `elsődleges szöveg` + **3 alternatív szöveg** (más szóválasztás, azonos jelentés és indulat) a tartalék take-ekhez. Az alternatívákat előre meg kell írni, mert a generálás közben a Qwen nem fut.
5. **Motor-oldali eszközök (GPU-kalibráció, Fázis 3):** `[language: hu]` tipp be/ki, `top_k` 30 vs korlátlan; mindkettő olcsó és mérhető. (A `[audio tokens: N]` hossz-tipp a hosszproblémára adna lehetőséget, ez most nem része a tervnek.)
6. **Visszacsatolás a futás közben:** a take-szintű szóhiba-statisztika frissíti a P(helyes) táblát; ez adatgyűjtés, nem újraírás menet közben.

## 5. A futószalag (kötegenként, egyben)
Köteg = ugyanazon beszélő ≤32 sora × 5 seed = ≤160 take (egy Drama 3 modellbetöltés/köteg).
| # | Lépés | Kimenet / jelzés |
|---|---|---|
| 1 | Drama 3 V2: 5 take sorra (seed-névtér 200–204; alternatív szöveg 210–212), beállítások a kalibráció szerint | nyers WAV-ok, `raw/<beszélő>/<id>/t1..t5` |
| 2 | A Drama 3 folyamat kilép (VRAM felszabadul); ASR-kapu: Whisper-hu + BuzzASR (+Canary vitás esetben), **rövid sorra toleráns szabály** (kalibrálva a V1 adaton), szószintű pontszám | take-pontszámok |
| 3 | RVC mind az 5-re (ember/robot modell, a meglévő pitch-paraméterek) | `converted/` |
| 4 | Izolátor (meglévő lépés) → mastering (LUFS) | `final/`, `master/` |
| 5 | Mérés CPU-n: vékonyság, érzelem-delta, ECAPA-hasonlóság, hossz/időzítés | mérőtábla |
| 6 | **Kötegzáró:** manifest-sorok atomikusan, `ready` jelző → a dashboard azonnal mutatja | `candidates` JSON + jelző |
| 7 | Ha egy sorra az 5 mind megbukik: ugyanabban a körben a 3 alternatív szövegű take (1–6. lépés), utána `megoldatlan` | 8 jelölt vagy jelzés |

A dashboard **legfeljebb 8 jelöltet** mutat sorban (5 elsődleges + 3 alternatív szövegű, az alternatíváknál a szöveg látszik), a rangsor az automatikus javaslat; az owner választ. Ez a mostani A/B/C (`LABELS="ABC"`) általánosítását és a `CatalogService`/`review.html` bővítését jelenti.

### 5b. Kódfelmérés: mi általánosítható az 5+3 jelöltre (2026-12-08)
| # | Lelet | Következmény |
|---|---|---|
| 1 | A dashboard front end (`review.html`, `sides`, „N változat" jelvény) már a `takes` tömbön iterál, nem az A/B/C-n. | A front end gyakorlatilag kész a 8 jelöltre; csak az alternatív szöveg megjelenítése és a rangsor-jelvény kell. |
| 2 | A backend (`CatalogService.cs`) a változatokat fix listából engedi (`Variants`: …, `A`, `B`, `C`), a címke 1 betű, a jelölt-fájl a `candidates.json` (20 mp-es gyorsítótár). | A listát D–H-val bővíteni kell (A–H = 8 jelölt); külön mező kell az alternatív szövegnek (`text`) és a pontszámnak. |
| 3 | `run/apply_review.py`: `LABELS = "ABC"`, `run_candidate_pipeline` jelöltenként egy RVC → izolátor → mastering menet (3 külön alfolyamat-indítás jelöltenként). | 8 jelöltnél 8× modellbetöltés kötegenként. Új láncban egy gyökérben, jelölt-alkönyvtárakkal kell egy RVC/izolátor/mastering meghívás kötegenként. |
| 4 | Az owner választása a `változat:X` címke (`chosen_label`), a telepítés a `choose` lépés. | Megmarad; csak a `LABELS` bővül. |
| 5 | A `candidates.json` írása atomikus (tmp + átnevezés), a dashboard hibatűrően olvassa. | Ez a kötegzáró alapja: köteg végén egyetlen atomikus írás. |

## 6. Failsafe elvek
| # | Elv |
|---|---|
| 1 | Minden lépés **atomikus és idempotens** (tmp + átnevezés), kötegenként `done` jelző; megszakítás után onnan folytat, ahol abbamaradt. |
| 2 | A `./gpu.sh pause|resume` mindig biztonságos; a `restore_missing` és a kötegjelzők miatt félkész köteg nem sérül. |
| 3 | **Soha nem írjuk felül** az elfogadott/véglegesített klipeket; az új lánc csak új gyökerekbe ír (`state/v3`, `out/v3`), a telepítés külön, jóváhagyott lépés. |
| 4 | Egy hibás sor/take **nem állítja meg** a sort: karanténba megy (`failed` + ok), a köteg halad tovább; a felezéses újrapróba marad. |
| 5 | Védők: lemezhely (<40 GB szabad → leáll), VRAM/OOM (kisebb köteg vagy több CPU-s expert-réteg), take- és köteg-időkorlát, ASR/RVC kimenet ellenőrzése (nem üres, nem néma, hossz tartományban). |
| 6 | **Pilot kapu:** előbb 100 sor × 5 take teljes lánccal (néhány óra); csak ha a számok rendben vannak (idő/take, VRAM, hibaarány, némaság), indul a teljes futás. |
| 7 | A watchdog `./gpu.sh status`-ból olvas; hiba/elakadás/lemezhiány esetén riaszt (naplófájl), és a jelentésben azonnal látszik. |

## 7. Fázisok
| # | Fázis | Ki / mi kell | Becsült idő |
|---|---|---|---|
| 0 | **Kalibráció (folyamatban):** vak „légy a Drama 3" jóslás 285 mért szón (Qwen) → pontosság | Qwen fut | órák |
| 1 | **MINDEN egyedi szó (7773) kap verdiktet, mintavétel nélkül** (a 285 szó csak a módszer kalibrációja). Forrásonként: mért P (≥20 take: a mérés a verdikt, a Qwen csak csere-javaslatot ad a rosszakra), adatmodell + retrieval-alapú Qwen-jóslás a többire; minden szó végén `OK` / `KOCKÁZAT` / `CSERE` + indok kerül a `state/review/pron_v3/words.tsv`-be. Szó-szintű csere-javaslatok a kockázatosakra. | Qwen (szöveges, kötegelve) | ~1 nap (a Qwen gondolkodási idejétől függ) |
| 2 | Teljes fordítás-átnézés + 3 alternatív szöveg soronként (11 181 sor) + minta-ellenőrzés beszélőnként | Qwen + DeepSeek (ha szabad) + én | ~2–3 nap |
| 3 | A Qwen leállítása (owner), **GPU-s kalibráció:** `[language: hu]`, `top_k`, a szóklinika a V2-n (a javasolt cserékre és a legkockázatosabb szavakra), a 100 soros pilot | owner jelzése, GPU | ~0,5 nap |
| 4 | **Reset („tiszta lap")** a pilot sikere után: régi hang, jelzők, jelölt-gyökerek törlése; a `review.db` szöveges mentése, új indul | owner jóváhagyás | percek |
| 5 | **Teljes generálás** a fenti futószalaggal; közben az owner review-zik a dashboardon | GPU | ~4–5,5 nap |
| 6 | Maradék javítás, véglegesítés, mastering a teljes anyagon, kódolás, telepítés | owner jóváhagyás | a review ütemében |

## 8. Megközelítések és választás
| # | Kérdés | Lehetőségek | Választás |
|---|---|---|---|
| 1 | Lánc felépítése | **(a)** kötegenként egymás után: TTS → kapu → RVC → izolátor → mastering → mérés; **(b)** átfedéssel: a következő köteg TTS-e fut, miközben az előzőé RVC/ASR-t kap (kb. 30 %-kal gyorsabb, de a VRAM szűk és több a hibaforrás); **(c)** lépésenként az egész anyagon (leggyorsabb, de az owner nem tud közben review-zni) | **(a)**; a (b) csak a pilot mérései után, ha az idő indokolja; a (c) az owner kérése miatt kiesik |
| 2 | Kiejtés | **(a)** csak a mért P(helyes) tábla; **(b)** mért tábla + kalibrált LLM-jóslás + szóklinika a V2-n; **(c)** csak seed-csere | **(b)**; a (c) bizonyítottan kevés (V1: 18,6 % megoldatlan sor) |
| 3 | Alternatív szövegek | **(a)** előre megírva minden sorra (3 db); **(b)** csak a kockázatos sorokra, a többi menet közben | **(a)**, mert a generálás alatt a Qwen nem fut |

## 9. Döntés az ownertől (a többit saját döntésként jelzem)
1. **Hivatalos nevek vs. becenevek.** A korábbi szabály szerint a „Az a <osztály> Kém!" típusú kiáltásokban a hivatalos osztálynevek nem cserélhetők. A mostani kérés példái (gépágyús → nehézfiú, szanitéc → doki) ezzel ütköznek. **Javaslatom:** alapból a hivatalos szó marad; csak ha a V2-n a szóklinika vagy a jóslás szerint a Drama 3 nem mondja ki (pl. P<0,35), akkor jön az elfogadott becenév, **a kiáltásokban is**, de csak a hibás szónál.

Saját döntéseim: a Qwen 2–3 napra a GPU-n marad; a törlés a pilot után; az 5 jelölt és az alternatív szöveg-szabály a fentiek szerint; az izolátor és a mastering változatlan marad.

## 10. Kockázatok
| # | Kockázat | Kezelés |
|---|---|---|
| 1 | A Qwen magyar szövegminősége átnézéshez nem elég | minta-ellenőrzés beszélőnként (én), a kalibrációs eredmény, szükség esetén Claude-alvezérek a nehéz soroknál |
| 2 | A V2 és a v0.9.7 még nem futott GPU-n | a 100 soros pilot ezt tisztázza, mielőtt nagy futás indul |
| 3 | ~5 nap GPU, közben az owner játszik | `pause|resume`, a lánc minden lépése folytatható |
| 4 | A jóslás pontatlan | a kalibráció számszerűsíti; a szóklinika és az 5 + 3 változat a háló |
| 5 | A rövid sorokon az ASR-kapu hamis elutasítást ad | rövid sorra toleráns szabály + 3 ASR + az owner füle a végső döntő |
