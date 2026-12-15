# Javítási kör R1: az elutasított klipek újragyártása (terv, 2026-12-14)

Állapot: **előkészítés** (a futó pipeline-hoz nem nyúlunk; az R1 futás csak az owner szavára indul, a 3. fázis előtt vagy után az owner dönt, de a 3. fázis csak 0 elutasított után indulhat).

## 1. Az owner négy generikus pontja (2026-12-14)

| # | Hiba | Mit kell tenni |
|---|---|---|
| 1 | **Ismétlődő fordítás** egy beszélőnél („Nyomás már!” × 4): a legjobb take lett elfogadva, a többi elutasítva | Az elutasított sorok csoportjai beszélőnként **ne ismételjék egymást és az elfogadott sorokat sem**, de őrizzék a TF2 humorát, és ugyanabba az időzítési korlátba férjenek, mint az eredetik. |
| 2 | **A Drama 3 nem tudja kimondani a szót** („nojomás”, „szegitsz”, „mikszoda”, „dzsobra”) | Minden elutasított sort mélyen elemezni; **legalább 10 egyedi szóváltozat** (azonos jelentés, más szavak/szórend/szinonima) újragyártáshoz. |
| 3 | **Rossz érzelem-tag** (a sniper suttogása normál hangon, hibás tagek) | Minden szóváltozathoz **2 külön, legjobbnak ítélt érzelem-tag készlet**: **10 × 2 = 20 take** soronként. |
| 4 | **Gyenge alapfordítás** (szóismétlés, hiányos, „flippin” → „pörgés”) | Minden elutasított sor fordítását újragondolni (megtartani vagy cserélni a megfelelő indokkal). |

Kiegészítések (javaslat): a) a **névmondás** (Blutarch, Redmond, Merasmus, Pauling, Bombinomicon) külön kiejtési átírásokkal; b) **akusztikus jelzők az angol eredetiből** (suttogás/kiabálás: hangerő, zöngés arány, spektrális laposság) az érzelem-tagek megalapozásához, az LLM ellenőrzésével; c) a **tanult szócserék** és a mérési statisztika (mit ejtett jól a Drama 3 az elfogadott klipekben) felhasználása; d) **kötelező ellenőrzők** (ld. 4.): hossz, kockázatos szavak, duplikáció; e) a jellemző hibák **sorrendje**: előbb a generikus csoportok (duplikáció, névmondás, ismétlődően félrehallott szavak), utána a sor-specifikus indokok (a szövegmezőbe az owner ír).

## 2. Mért kiindulás (az 1 194 nyitott elutasítás)

* Mind a címke „újra kell generálni”; 1 sornak van megjegyzése (a többit az owner most a generikus pontokban írta le).
* **527 / 1 194** elutasított sor magyar szövege megegyezik ugyanazon beszélő egy másik sorával (**93 csoport, 213 sor** csak az elutasítottak közt ismétlődik; a többi elfogadott sorral ütközik).
* Beszélőnként: sniper 180, merasmus 138, scout 123, soldier 123, engineer 121, spy 92, demoman 89, administrator 73, medic 65, heavy 58, pauling 37, wheatley 35, bombinomicon 28, blutarch 9, pyro 8, redmond 8, mann_brothers 7.
* A leggyakrabban **félrehallott szavak** a 11 940 elemzett take-ben: nyomás (417), micsoda (193), blutarch (193), sikeres (166), segíts (103), mesterlövész (98), jobbra (95), redmond (90), merasmus (89), segítség (84), pauling (73), bamm (70), balra (67), egyszarvú (63), bombafej (60), sosem (58).
* A suttogás a sniper sorainál nem a fordítás-tagekben, hanem az angol hangban van: az `emotion_cues.tsv` hangerő-adatai önmagukban nem elég jelzők (8 nagyon halk sor, de a zöngés arányuk magas) → külön akusztikus mérés kell.
* **GPU-költség**: 1 194 × 20 = 23 880 take; a mért ~28 take/perc (köteg: 17 perc / 480 take) alapján **kb. 14–15 óra** (TTS + kapu + RVC + izolátor + mastering).

## 3. Architektúra (a futó pipeline védelme)

**Szabály:** amíg a v3 futás tart, a `run/`, `pipeline/`, `common/` meglévő moduljai **nem módosíthatók** (a lánc alfolyamatai minden lépésnél újra beolvassák őket). Az R1 gépezet **új modulokban** készül (`run/repair_*.py`), a meglévőket csak futás nélküli időben bővítjük, tesztekkel.

* **Külön adatgyökér:** `<DATA>/v3r1/` (ugyanaz az elrendezés: `raw|converted|final|mastered/<címke>/`, `batches/`), saját terv (`state/v3r1/plan.json`), saját `candidates_r1.json`. A régi take-ek és fordítások **érintetlenek**.
* **Címkék:** az R1 take-ei `A`–`T` (20 db); a `K`–`O` itt valódi take (az „eredeti 1–5” szemantika csak a régi gyökérre igaz). A dashboard a `Clip.Repair = "r1"` jelző alapján választ.
* **Bemenet (szerzői fájl):** `translation/repair_r1/<beszélő>.tsv` (git-ben, tehát visszagörgethető): `id | új_magyar_alap | v1…v10 (||-val) | tagek1 | tagek2 | indok`. A tagek mondatonként (`|`) vannak megadva, minden szóváltozat mondatszáma egyezik az alapéval (az `emotion_tags` chunkolásával összhangban).
* **Szerzői ellenőrző** (`run/repair_check.py`): 10 egyedi változat, ≥1 különbség szóban (nem csak írásjel), azonos mondatszám, kötelező tagek érvényessége (`pipeline/drama3_tags.VOCABULARY`), **hossz-korlát** (az eredeti hossza és a becsült magyar hossz aránya a meglévő `timing_risk` szabály szerint), a `mapping/tts_lexicon.tsv` kockázatos szavai nélkül, **nincs ütközés** a beszélő más soraival (elfogadott/végleges is) és a saját csoportjával.
* **Futás:** új, külön lánc (`run/repair_main.py`, `./v3.sh repair-start`), amely a `v3_chain`/`v3_steps` lépéseit a 20 címkével használja; csak az owner szavára indul, a v3 hurok futása közben nem.
* **Dashboard:** az új take-ekkel rendelkező klip **szürkén** jelenik meg az adott beszélő normál listájában (A–T take-ek), és **eltűnik az „Elutasitott (open)” listából** (az új verdikt nélküli állapot miatt a `reject_v3 --all` prune kiveszi).

## 4. Visszagörgethetőség (DB, mintavétel, take)

1. **DB:** a futás előtt `review.db` pillanatkép `state/review/backup/review_pre_r1_<idő>.db`; a verdikt-törlés a `verdict_log`-ba kerül (a napló append-only); a `rejects`/`fix_requests` sorok a pillanatképben.
2. **Mintavétel/szöveg:** az R1 szövegei és tagjei csak a `translation/repair_r1/` és `state/v3r1/` alatt élnek; a régi `candidates.json`, `plan.json`, `variants.json` nem íródik.
3. **Take:** külön gyökér (`v3r1`), a régi fájlok nem kerülnek felülírásra.
4. **Visszagörgetés:** `python -m run.repair_rollback r1` (új modul): visszaállítja a verdiktsorokat a pillanatképből az érintett klipekre, kikapcsolja a kört a `state/v3r1/active.json`-ban (a dashboard a régi take-eket mutatja), és a `reject_v3 --all` újra besorolja az elutasításokat. Az új take-ek a lemezen maradnak (törlés csak az owner szavára).

## 5. Lépések (feladatok)

| # | Mit | Státusz |
|---|---|---|
| R1.1 | Adatgyűjtő (dosszié): `python -m run.repair_dossier` → `$DATA/state/repair/r1/dossier/<beszélő>.tsv` (1 194 sor, 17 fájl): angol, magyar, tagek, elutasított take, kapu-átmenet, félrehallott szavak, duplikációk státusszal, akusztikus jelzők | **kész** (6 teszt) |
| R1.2 | Az angol eredeti hangja: **a te füled** a kemény igazság (a kártyán 4 gomb: 🤫 suttogó, 😶 motyogó, 💬 normál, 📣 kiabáló; `original_style` tábla, `/api/style`, lista-jelvény, szűrő „Nincs megjelölve”); mellette gyenge segédjelző `run/repair_whisper.py` (numpy: zöngésség, spektrum, halkság, audeering arousal; a **feliratban jelölt 11 suttogó soron mérve csak 1-et talált meg**, mert a játék suttogása „hangos súgás”, ezért csak jelzés, nem döntés) | **kész** (a jelölés az owner dolga) |
| R1.3 | Szerzői formátum + ellenőrzők: `run/repair_format.py`, `repair_check.py` (kemény szabályok), `repair_lookup.py` (szó-ítélet, foglalt szöveg, hangvétel-minták), `repair_wordstats.py` (a saját 512 ezer szó-előfordulásból mért kimondhatóság, 7 585 szó), `repair_batches.py` (56 köteg, a duplikációs csoportok együtt); útmutató: [REPAIR-R1-AUTHORING.md](REPAIR-R1-AUTHORING.md) | **kész** (31 teszt) |
| R1.4 | **Szerzés (LLM):** 56 köteg (≤25 sor, a duplikációs csoportok együtt), sorban egy Claude-alügynökkel (`agent/repair/r1/queue.md`; a sniper utolsó, hogy előbb megjelölhesd az eredeti hangját). Mért tempó: ~28 perc/köteg → összesen ~26 óra; az `engineer.00` kész (25 sor, 0 hiba), az `engineer.01` fut | **folyamatban (1/56)** |
| R1.5 | `repair_*` lánc: `repair_plan` (kötegek ≤24 klip, 20 szöveg), `repair_tts` (azonos alap mintavétel), `repair_steps` (a v3 lépések A–T címkével, külön `$DATA/v3r1` gyökér), `repair_roots` (`active.json`: melyik klip takejei hol vannak; a `finalize_v3`/`reject_v3`/`preview_finals` ezen át oldja fel), `repair_main` + `repair.sh` (autopilot: `start [--after-v3]`, `pause`, `resume`, `status`, `plan`, `rollback`; halt 3 hibás köteg után / lemez / GPU foglalt; `--after-v3`: megvárja a v3 loop végét, és csak `done` állapot után indul) | kész (tesztek) |
| R1.6 | Dashboard: `Clip.Repair`, A–T take-ek („Javított – K (1. szöveg, 2. hangulat)”), 🔧 jelvény, „Csak javított” szűrő; a kész köteg törli a klip elutasítását és verdiktjét (szürke, kikerül az „Elutasitott” listából) | kész (Playwright-teszt a teszt-példányon) |
| R1.7 | `repair_rollback` + tesztek: a köteg előtt klipenként elmenti a régi dashboard-bejegyzést / `rejects` / `verdicts` sort (`rollback.json`), a kör előtt teljes DB- és candidates-másolat (`backup/`); `./repair.sh rollback [--ids …]` visszaállít (végleges klipet sosem érint), a kört kikapcsolja | kész (tesztek) |
| R1.8 | Szimulált (GPU nélküli) próbafutás: `tests/test_repair_steps.py` (hamis motorral és hamis alfolyamatokkal egy teljes köteg: 20 szöveg, 1 motorhívás, candidates + review-állapot csere, rollback), `tests/test_repair_main.py` (prepare, after-v3 kapu, haladás) | kész (818 teszt) |
| R1.9 | Az owner jóváhagyása, majd az éles R1 futás (~14–15 óra GPU) | owner szavára |

## Kiegészítések (owner, 2026-12-15)
- **Duplikált mondat elleni védelem:** a gate után (`repair_steps.step_gate` → `run/repair_dupcheck.py`) minden take hallott szövegét (`hyp`) összeveti a kért szöveggel: ha egy kifejezés (≥3 szó, vagy ≥2 szó hosszabb szövegben) többször szerepel, mint kértük, ha az egész sor ismétlődik, vagy ha a take sokkal hosszabb szöveg és idő, mint az eredeti, a verdikt `dup`. Ilyen take nem kap RVC-t, nem kerül mastering-be, nem látszik a dashboardon és nem lehet „legjobb”. A záró jelentés (`report.json`) megszámolja őket. A szándékos ismétlés (pl. „Ha ha ha”) nem számít, mert az összevetés a kért szöveghez viszonyít.
- **A régi (elutasított) szöveg is újra készül, kétféleképpen:** U = a klip jelenlegi Drama 3 szövege (ugyanazok a szavak és tagek, új seed), V = ugyanez a szöveg az `emotion_alts` első eltérő alternatív tag-készletével (ha nincs, a V kimarad). Így a „kétszer hangzott el ugyanaz” hibájú sorok szöveghiba nélkül is új esélyt kapnak. Take-ek klipenként: A–J, K–T (új változatok × 2 tag-készlet) + U, V = legfeljebb 22.
