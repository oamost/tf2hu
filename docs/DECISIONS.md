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
* A Qwen (helyi LLM) leállítva marad, a VRAM kell a Drama 3-nak, Whispernek, F5-nek.

## Mérések és tanulságok (miért van így)
* **A Whisper-kapu hosszfüggő** (1 szó CER ≤ 0,2; 2–3 szó WER ≤ 0,34; 4–8 szó ≤ 0,25; 9+ szó WER ≤ 0,2 és CER ≤ 0,15), mert a klipenkénti WER rövid szövegen kvantált, és a Whisper large-v3 magyar saját hibája ~17,5 % (FLEURS). Azonos betűk eltérő szóelválasztással (`ellenőrzőpont`/`ellenőrző pont`) jók (`nospace`).
* **A kapu átenged egyetlen torzult szót** (`siker`→`sziker`: CER 0,2 = a határ; három szóból egy rossz: WER 0,33 ≤ 0,34). Ezért a kiejtés-besorolás (két ASR: generikus + magyar finomhangolt Whisper, `pron_class`) a **jó** klipekre is lefut (`pron_check --scan-ok`), és konszenzus esetén (mindkét ASR ugyanazt a szót hallja torzultnak) F5-re megy.
* **Az F5 a referencia akcentusát is klónozza.** Egy Drama 3 klip referenciával az F5 örökölte a torzítást (a rejtett halmazon csak ~6 % javult); ezért a referencia **anyanyelvi magyar** (Piper `imre`/`berta`), a hangszínt az RVC úgyis cseréli. Az F5 így is a hibás halmaz ~25–40 %-át javítja; klipenként a jobb take marad.
* **A Drama 3 újrapróba körönként a hibás klipek ~15–25 %-át javítja** (a nehezebbek fogynak), ezért drága, de az egyetlen eszköz a nem kiejtési hibákra.
* **A hossz:** a magyar TTS klipek 52 %-a hosszabb az eredetinél, 22 %-a ≥ 15 %-kal rövidebb (medián arány 1,02, de nagy szórás). A rövidebb klip nem gond; a hosszabbakat +20 %-ig gyorsítjuk (kb. 2900 klip illeszkedik teljesen, a maradék átnyúlás mediánja 0,34 s).
* **Beszélő-hasonlóság (ECAPA):** az EER a 17 karakter között 22,9 % (rövid, kiabált játékklipek), ezért a hasonlóság **beszélői átlagkapu** (z-norma, kalibrált), nem klipenkénti kemény küszöb.
* **Drama 3 futtatás:** 10 CPU-ra kiszervezett réteg ~21 GB, ~0,85× valós idő; 8 réteg ~24 GB (OOM-határ, a batch-ek fele elbukott); egy folyamat fér a kártyára. Egy hibás sor (`Drama 3 ended before producing an audio frame`) a batch többi sorát is vitte: a futtató felezéssel újrapróbálja, így csak a hibás sor marad ki.
* **A verifier „jobb take marad” logikája** a take-ek archív nevére épül (`_takes/<klip>.attempt<N>.wav`): ugyanaz a hang több sorban szerepelhet, ezért a keresés a *létező* archívumok közül választ (a visszacserélt `swapped=1` sorok kimaradnak a jelöltekből). Egy korábbi hiba emiatt ~350 jó klipet rontott el; javítva és tesztelve.

## Gyakori buktatók
* `pgrep`/`pkill -f` mintája a saját shell parancssorát is eltalálja: `[r]vc_train` alakot használj, külön hívásban.
* Egy leállított F5/retake menet után előbb a klipeket ellenőrizni kell (`run/native_f5.sh` 0. lépése), különben az új menet az archív név ütközése miatt kihagyja őket.
* Az `rvc_env` torch 2.7.1+cu118, az F5/gate torch 2.9.1+cu128: külön környezetek, ne keverd.
* A `tts_batch` a hibás sorokat a retake előtt félreteszi (`_takes/`): megszakítás után `python -m run.restore_missing --all`.
