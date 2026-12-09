# Pipeline v3: szövegtől a meghallgatandó anyagig

Nincs automatikus indulás. A pipeline csak akkor fut, ha az owner utasítására az agent kiadja a `./v3.sh start` parancsot; `./v3.sh pause` azonnal leállít mindent (GPU-munkával együtt), a következő `start` onnan folytatja.

1. **Bemenet:** a játék 12 728 angol hangfájlja és a magyar fordítás (`translation/*.tsv`). Ebből készül a sortábla (`state/lines.tsv`).
2. **Szétválogatás:** 11 181 beszédsor magyar lesz; 1481 sor (nem-beszéd, sfx, és amit az owner angolul hagyott) változatlanul angol marad; 66 hangsor (pl. Pyro mormogás) az eredeti hangból, magyar hangszínnel készül.
3. **Szöveg előkészítése (kész):** minden sor magyar szövege érzelem-tagekkel (`[angry][shouting]` stb.), a tagek az angol eredeti hangerejéhez és hangulatához igazítva.
4. **Kiejtési szótár (kész):** mind a 8375 szóra verdikt, hogy a Drama 3 jól mondja-e (`mapping/pron_dictionary.tsv`), és kézzel ellenőrzött, természetes cserék a mérten rossz szavakra (`mapping/pron_swaps.tsv`, pl. nyer → győz, gyerünk → mozgás).
5. **Szövegváltozatok soronként (2026-12-09):** mind a 10 take saját változatot kap: az eredeti szöveg, a szócsere-jelöltek egyenként és kombinációik (legkevesebb cserével kezdve), amennyit a tábla ad. Két változat 5/5-re, három 4/3/3-ra oszlik, tíz vagy több esetén minden take más. Ahol a sorban nincs cserélhető szó (a sorok ~92 %-a), a 10 take szövege azonos, a seed és a mintavétel különbözik.
6. **Indítás (owner utasítására):** ellenőrzés: kész-e a szöveg, szabad-e a GPU (fut-e játék vagy a Qwen), van-e elég lemez, megvannak-e a modellek. Bármi hiányzik: nem indul, kiírja az okát.
7. **Tiszta lap (egyszer, az első indításkor):** a régi generált hang törlése; a régi review-adatbázis és mérések mentésbe kerülnek; git-címke.
8. **Kötegek, fix sorrend, két menet (owner, 2026-12-09):** a 11 181 sor 361 kötegben (≤32 sor, egy beszélő) megy. A beszélők sorrendje fix, ábécé szerinti (ugyanaz, mint a dashboard legördülőjében): administrator, blutarch, bombinomicon, demoman, engineer, heavy, mann_brothers, medic, merasmus, pauling, pyro, redmond, scout, sniper, soldier, spy, wheatley. **1. menet** (247 köteg, 7643 sor): mind a 17 beszélő normál beszéde. **2. menet** (114 köteg, 3538 sor): az MvM robot-beszéd (`/mvm/` útvonalú sorok; 9 beszélőnek van), ugyanabban a sorrendben, amikor az 1. menet teljesen kész. Köteg-azonosító: `<beszélő>-NNN` (1. menet), `<beszélő>-mvm-NNN` (2. menet).
9. **Hangkészítés (Drama 3 V2):** soronként 10 take, mind külön seeddel, külön mintavételi profillal és a saját szövegváltozatával (a változat a köteg első használatakor rögzül a `variants.json`-ban, szünet után ugyanaz marad), az angol eredeti hangját klónozva (a hivatalos angol szöveggel).
10. **Gépi meghallgatás:** minden take-et két „fül" hallgat meg: a Whisper (jó, de javítgat) és egy szó szerinti magyar hallgató. Néma takek kiszűrve; a rövid soroknál a hangtanilag azonos eltérés nem hiba.
11. **Csere-tanulás:** minden jelöltre külön számolja, hogyan járt az az eredeti szóval szemben (az eredeti-oldal azok a take-ek, amelyek az adott szót nem cserélték). Ha egy jelölt nem jobb az eredetinél, a következő kötegektől kiesik.
12. **Hangszín (RVC):** mind a 10 take a beszélő saját hangmodelljén megy át (MvM-ben a robot-modellen).
13. **Tisztítás:** hangtisztító (izolátor) mind a 10 take-re.
14. **Mastering:** hangerő és hangszín az angol eredetihez igazítva, beszélőnként azonos beállítással.
15. **Rangsor:** a gép rangsorolja a 10 take-et (átment-e a meghallgatáson, mennyire pontos, mennyire egyezik a hossz az eredetivel); ez csak javaslat.
16. **Dashboard:** a kész köteg azonnal megjelenik: angol eredeti + 10 magyar take, a cserés takeknél a tényleges szöveggel; a megoldatlan sorok is látszanak.
17. **Owner meghallgatás:** kiválasztod a legjobb take-et (vagy „maradjon angol"), a te döntésed számít.
18. **Utána (külön jóváhagyással):** véglegesítés, a kiválasztott takek összeállítása és telepítés a játékba.

Hibavédelem: minden lépés újraindítható ott, ahol abbamaradt; ha a motor nem ad hangot vagy 3 köteg egymás után hibás, a futás megáll és kiírja az okát; kevés lemezhelynél megáll; a már kész hangot soha nem törli.
