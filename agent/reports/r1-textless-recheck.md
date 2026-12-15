# r1 textless recheck (27 ids)

Method: authored row from `translation/repair_r1/<speaker>.NN.tsv` vs `state/repair/r1/dossier/<speaker>.tsv`
(`en_asr`, `hu`, `path`, `dur`). Syllable budget = dur x 4.5 vowels, shown as `v1/limit`.
Judgement is on meaning only (Whisper slips tolerated, cross-checked against `path` and `hu`).

| id | en_asr (short) | v1 | verdict | reason | suggested v1 |
|---|---|---|---|---|---|
| ENGIN-0013 | My 11th PhD is in applied ass kicking. | Páholásból doktoráltam! | UNSURE | doctorate-in-beating core kept, but the joke detail "11th" and "applied" are gone; 8/12.2 | Tizenegyedik doktorim a verésből (12) |
| ENGIN-0017 | Go Bee Cave Tech! Go Fightin' Cows! | Hajrá, méhbarlangi műszaki! Hajrá, tehenek! | OK | school cheer + cows kept, "fightin'" dropped; 14/17.5 | – |
| ENGIN-0025 | We won the match, boys! | Miénk a meccs, fiúk! | OK | same claim, present-tense "ours" reads as won; 6/7.1 | – |
| ENGIN-0027 | You bet your ass we won! | Persze, hogy megnyertük! | OK | "of course we won" = the cocky assertion; 6/8.5 | – |
| ENGIN-0031 | Let's raise a ruckus. | Zűrt csinálunk! | OK | ruckus/turmoil; 4/5.6 | – |
| ENGIN-0036 | Let's get to it. | Kezdjük el! | OK | "let's start"; 3/3.9 | – |
| ENGIN-0040 | Saddle up, boys! | Fegyverbe, fiúk! | OK | "to arms" = mount-up/get-ready call, horse word unavailable ('nyeregbe' SWAP); 5/6.2 | – |
| ENGIN-0041 | Giddy up, boys! | Lássuk, fiúk! | OK | generic go-call like "giddy up"; note claims v1 "Mutassuk meg" (stale note); 4/5.9 | – |
| ENGIN-0043 | Come on! These Yankees are all hat and no battle. | Mozgás! Ezek az északiak pipogyák! | OK | "they're no fighters" taunt kept, "all hat" (show-off) nuance lost; 12/14.1 | – |
| ENGIN-0046 | enough boot to kick six asses | Féltucat fenékre jut csizma! | OK | boots for six backs, same joke; 9/12.7 | – |
| ENGIN-0047 | Six Yankees against one of my sentries? numbers in my favor | Féltucat északi egy őrszem ellen? Nekem tetszenek az esélyek. | UNSURE | sentry -> őrszem (a person) while `hu`/glossary use őrgépágyú, "one of my" dropped; 20/21.9 | Féltucat északi egy őrgépágyú ellen? Nekem jók az esélyek. (20) |
| ENGIN-0050 | This ain't no scrim, boys. | Most komoly lesz, fiúk! | OK | "now it gets serious" = not practice; 6/7.5 | – |
| ENGIN-0051 | kick some ass and take some games | Tapossuk el őket! | OK | beat-them threat kept, "take games" (win) not said; 6/9.9 | – |
| ENGIN-0057 | 900 lbs of precision steel over a little fella that runs fast | Élő ember vagy közel fél tonna precíziós fém? Én a fémre fogadok! | OK | man vs half-ton steel, bets on steel; the fast little guy dropped, 900 lb rounded; 22/31.9 | – |
| ENGIN-0059 | they won't know what hit them... bullets, statistically | Nahát! Fogalmuk sincs, mi találja el őket! Golyók. Statisztikailag. | OK | exact, deadpan ending kept; 21/26.7 | – |
| ENGIN-0090 | I love beer, barbecue, and ranking up. | Hideg korsó, szaftos marha, előléptetés! Imádom! | OK | beer -> cold mug, BBQ -> beef, promotion; 16/16.9 (tight) | – |
| ENGIN-0101 | a cool breeze on a hot day | Friss szellő a texasi nyárban! | OK | image kept; "hot day" -> Texas summer (Texas is an addition); 9/11.3 | – |
| ENGIN-0111 | We are riding high. | Remekül állunk, fiúk! | OK | idiom rendered as "doing great"; 7/7.2 | – |
| SCOUT-0039 | raise your hand if you like winning. My hand's up. | Ki akar nyerni? Kezet fel! Az enyém már fent! | OK | cheer + "mine's already up" joke kept; 13/12.7 (slightly over) | – |
| SCOUT-0048 | six guys in the desert killing each other, normal around here | Fél tucat fazon a sivatagban egymást akarja kinyírni. Mi ebben a furcsa? Nem tudom, hol nőttél fel, de nálunk ez mindennapos. | OK | meaning kept, closing "In the desert." repeat dropped; 39/37.6 (over) | – |
| SCOUT-0051 | Go team! six killers, best friends, the friendship | Ez az, csapat! Fél tucat vérprofi gyilkos! És a legjobb haverok! ... A barátságot, érted? | OK | cheer + embarrassed sincerity kept, "best of the best" merged; 43/55.5 | – |
| SCOUT-0068 | Yeah! Comp stuff! | Ja! Éles meccs, haver! | OK | comp = competitive/éles match, cheer kept; 6/8.5 | – |
| SCOUT-0074 | just a scrim, nobody counting points, fooling around | Csak gyakorlás! Nem számít a pontszám, oké? Csak szórakozunk. Poénkodunk. Ennyi. | OK | all clauses kept; 23/24.7 | – |
| SCOUT-0075 | ready to scrim? I'm ready! just a scrim, right? | Kész vagytok? Én igen! Ugye ez csak gyakorlás? Ugye? | OK | question + nervous hope kept; 15/23.4 | – |
| SCOUT-0093 | turning the ship around, SS we're done sucking, Mach 12 | Megfordítjuk ezt a hajót! A Soha Többé Lúzer kifut a kikötőből! Én vagyok a kapitány! Kapaszkodjatok, mert tucatszor gyorsabb a hangnál! | OK | ship name, captain, Mach 12 (tucatszor) kept; 43/39.6 (over) | – |
| SCOUT-0103 | I am in the zone. | Megy ez, haver! | MEANING DIFFERS | "we've got this" (team confidence) instead of personal peak form; written generic before en_asr; 4/4.5 | Csúcsformában! (4) |
| SCOUT-0965 | Hey, I'm flying! | Nézzétek, repülök! | OK | same, "look" added; 6/6.4 | – |

Counts: 24 OK, 1 MEANING DIFFERS, 2 UNSURE.

Notes for the author:
- Over-budget v1s (timing risk, meaning fine): SCOUT-0039 (13/12.7), SCOUT-0048 (39/37.6), SCOUT-0093 (43/39.6).
- Stale authoring notes: ENGIN-0041 note cites v1 "Mutassuk meg" (file has "Lássuk"); ENGIN-0047 note claims the glossary term őrgépágyú was kept (it was not).
