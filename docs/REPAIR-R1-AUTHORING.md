# R1 szerzői útmutató (a javítási kör szövegei és tagjei)

Ezt kell követnie annak, aki az elutasított sorok új szövegeit írja (`translation/repair_r1/<beszélő>.<NN>.tsv`). A terv és az indok: [REPAIR-R1.md](REPAIR-R1.md).

## 1. Mit kell csinálni egy sorral

Egy **köteg** (`agent/repair/r1/batches/<beszélő>.<NN>.txt`) azonosítóit kapod. Minden azonosítóhoz a **dosszié** (`$DATA/state/repair/r1/dossier/<beszélő>.tsv`, DATA = `/data/project/tf2hu`) sorából dolgozol: angol (`en`; ha `[Textless]`, a hivatalos felirat nem tartalmazza: ilyenkor az **`en_asr`** oszlop a Whisper-átirat az angol hangból, ez az egyetlen szöveg, amire támaszkodhatsz; a hibás átiratot a fájlnévvel és a magyar szöveggel vesd össze), a mostani magyar (`hu`), a tagek, az eredeti hossza (`dur`), az **elutasított take** és a **kapu** eredménye (`gate_pass`), a Drama 3 által **félrehallott szavak** (`missed`, pl. `nyomás:10` = 10 take-ből 10-ben), a **duplikációk** (`dups`: ugyanezt mondó másik sorok státusszal).

Soronként döntsd el és írd fel (a `kind` oszlopba, szóközzel elválasztva):

| kind | mikor |
|---|---|
| `dup` | a szöveg ismétlődik a beszélő másik sorával (elfogadott/végleges/elutasított) → **új, megkülönböztethető fordítás kell**, ami megőrzi az angol jelentését és a TF2 humorát |
| `pron` | a Drama 3 nem tudja kimondani valamelyik szót (`missed`) → szóváltozatok, amelyek **kerülik** a szót vagy más szót/szerkezetet használnak |
| `emo` | az érzelem-tag rossz/hiányzott (pl. suttogás) → a tagek újragondolása |
| `tr` | gyenge alapfordítás (szóismétlés, hiányos, félrefordított szó/szleng) → új fordítás |
| `name` | karakternév a szövegben |

Egy sorra több is igaz lehet. A `note` oszlopba **egy-két mondat** (magyarul vagy angolul): mi volt a baj, mit választottál és miért.

## 2. A kimeneti fájl

Tabulátorral elválasztott, soronként egy azonosító: `id <TAB> v1 || v2 || … || v10 <TAB> tagek1 <TAB> tagek2 <TAB> kind <TAB> note`. Részletek és példa: `run/repair_format.py` fejléce.

* **10 egyedi változat** (`v1` = a végleges fordítás, a többi azonos jelentésű, **más szavakkal/szerkezettel**: szinonima, szórend, más ige, más kifejezés; nem csak írásjel vagy egy betű). A tisztán csak ragozásban/írásjelben eltérő változat nem egyedi.
* **Két érzelem-tag-készlet** (`tagek1`, `tagek2`), mondatonként ` | `-val elválasztva: a legjobbnak ítélt kettő, **érdemben eltérő** olvasat (nem ugyanaz két szinonim taggel). Minden változat mondatszáma **egyezzen** (a tagek mondatonként illeszkednek).
* Minden változat **mindkét tag-készlettel** lefut (10 × 2 = 20 take).

## 3. Kemény szabályok (a `python -m run.repair_check <fájl>` ellenőrzi)

1. **Hossz:** legfeljebb **4,5 szótag/másodperc** az angol eredeti hosszához mérve (szótag = magánhangzók száma); amelyik sor eddig is REVIEW volt, az a saját tempóját (max 5,5) tarthatja. A rövid sor nem írható hosszúra.
2. **Szavak, amiket a Drama 3 nem mond ki:** nincs bennük olyan szó, amit a régi take-ek ≥ 8/10-ében félrehallott, és olyan sem, amit **a saját take-jeinkből mérve** ≤ 35%-ban hallott meg (≥ 20 take). Ellenőrzés: `python -m run.repair_lookup words szó1 szó2` (mért arány + a régi szótár ítélete). A `SWAP` ítéletű szó tilos, a `RISK` figyelmeztet. A karakternevek kivételek (az ASR gyakran félrehallja őket), de ott is a jóváhagyott alakot használd.
3. **Nincs ütközés:** egyik változat sem egyezhet a beszélő **másik sorának** szövegével (elfogadott/végleges is), és két szerzett sor `v1`-e nem lehet azonos. Ellenőrzés: `python -m run.repair_lookup taken <beszélő> "szöveg"`.
4. **Írásjel/forma:** a szövegben nincs szögletes zárójel, nincs `…`/`...`, nincs csupa nagybetűs szó (kiabálásra `[shouting]` tag való). A kérdő- és felkiáltójel kívánatos (a modell egyetlen megbízható hanglejtés-jele).
5. **Tagek:** csak a `pipeline/drama3_tags.py` szókincséből (érzelmek + események), **csoportonként legfeljebb 3**, jellemzően 1–2; az alapvonaltól való eltérést jelöld, ne tagelj túl. Szó-hatókörű (`<whisper>…</whisper>`) a változat szövegében is lehet, mindig zárva.

## 4. Minőség (ezt nem ellenőrzi program)

* **Hangvétel és humor:** a beszélő hangja szerint. Előbb nézd meg: `python -m run.repair_lookup voice <beszélő> 25` (az elfogadott sorai) és a szószedetet (`mapping/tf2_glossary_hu.tsv`, a játék magyar elnevezései, pl. nehézfiú, ellenőrzőpont). Karakterek röviden: **Engineer** (texasi, bölcs-szerelő, nyugodt); **Sniper** (ausztrál, száraz, szarkasztikus, suttogós vadász); **Soldier** (kiabálós, patrióta, bombasztikus); **Spy** (kifinomult, gunyoros, hűvös); **Heavy** (egyszerű, kerek mondatok, a „nehézfiú”); **Demoman** (skót, ittas-vidám, robbanós); **Medic** (nagyképű, doktoros, kissé ijesztő); **Scout** (bostoni, pimasz, szleng); **Administrator** (hűvös, hivatalos bejelentő); **Merasmus** (hatásvadász varázsló); **Pauling** (hivatalos, ideges asszisztens); **Wheatley** (szétszórt, fecsegő).
* **Jelentés:** minden változat ugyanazt jelentse, mint az angol; a poént megőrizve (ne szó szerint). A többször előforduló angol sorok (pl. ugyanaz 4×) kapjanak **különböző** magyar hangulatot (más kifejezés, más hangsúly), hogy a sorozat ne unalmas.
* **Kimondhatóság:** a rövid, gyakori, jól mért szavakat részesítsd előnyben (`words` parancs). Névmondásnál a jóváhagyott alakot használd. Kerüld a nehéz mássalhangzó-torlódásokat.
* **Az angol eredeti hangja (`style` a dosszién, az owner füle: `whisper`, `mutter`, `normal`, `shout`) KEMÉNY bemenet:** `whisper` → a `[whispering]` **minden mondaton** legyen az egyik tag-készletben (a másik a halk/intim érzelem, pl. `[sarcastic]`-kal vagy `[confident]`-tel); `mutter` → `[whispering]` vagy `[tired]`/`[disdainful]` halk olvasat; `shout` → `[shouting]` az egyik készletben; `normal` → ne használj `[whispering]`-et. Üres `style`-nál az angol szöveg, a felirat jelölései (`[whispered]`, `<muttering>`, `[hushed whisper]` az `en` mezőben) és a `whisper` oszlop (gyenge akusztikus segédjelző, pontszám/osztály) alapján dönts.
* **Suttogás/érzelem:** ahol az angol eredeti suttog vagy halk, a `[whispering]` (a teljes mondatra) kell; ahol az `en_lufs`/`en_mmax` jelzők és az angol szöveg kiabálást sugallnak, `[shouting]`. A `whisper_cues.tsv` (ha már elkészült: `$DATA/state/repair/r1/whisper_cues.tsv`) az angol hangból mért suttogás-pontszámot ad: a magas pontszámú sorokra a `[whispering]` az egyik tag-készlet legyen.

## 5. Munkamenet (egy köteg)

1. Olvasd a köteg azonosítóit és a dosszié sorait (a duplikációs csoportok **együtt** vannak a kötegben).
2. Írd meg a `translation/repair_r1/<beszélő>.<NN>.tsv` fájlt (a köteg neve szerint, ugyanaz a `<NN>`).
3. Futtasd: `python -m run.repair_check translation/repair_r1/<beszélő>.<NN>.tsv`; **javítsd, amíg 0 hiba**; a figyelmeztetéseket mérlegeld (a `RISK`/„unreliable” szavakat cseréld, ha tudsz jobbat).
4. Commit: `git add translation/repair_r1/<fájl> && git commit -m "repair r1: <beszélő>.<NN>"` (**ne** pushold, ne nyúlj a `run/`, `pipeline/`, `common/` fájlokhoz: a futó pipeline-t nem zavarhatjuk).
5. Rövid jelentés: hány sor, hány új fordítás (`tr`/`dup`), mik a kérdéses esetek.
