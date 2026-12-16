# R2 authoring, round 4: demoman (16) + heavy (9)

Goal: fresh Hungarian repair texts for 25 clips the owner rejected, following his
verbatim comments in `agent/repair/r2/requests4.tsv` (authoritative).

## Clips and owner comments
DEMOM-0077 "túl vékony a hangja" · 0088 same · 0115 (no comment: regenerate) ·
0199 "túl vékony" · 0238 "túl vékony" · 0239 "túl vékony" · 0267 "maradjon 'őrgépágyú'" ·
0278 "túl vékony" · 0280 "ahh no ... illő magyar megfelelő variáns és nem kell a groaning" ·
0287/0288/0289 "őrgépágyú csak és vékony a hangja" · 0291 "túl vékony" · 0292 "túl vékony" ·
0910 "chuckling nem kell bele és maradjon 'Kő, papír, olló!'" · 0924 (no comment).
HEAVY-0184 "legyen 'ott egy kém!'" · 0237 (no comment) · 0249 (no comment) ·
0334 "túl vékony" · 0393 "heavy helyett gépágyús" · 0468 "maradjon szalámi" ·
0471 "maradjon őrgépágyú" · 0577 "ez cry some more maradjon" · 1342 (no comment).

"túl vékony a hangja" = the rendered voice is too thin (timbre, not wording): keep the
meaning, prefer fuller short phrases the `dur` allows, chest-voice tags
([determined]/[confident]/[emphasis]/[shouting]/[angry]); no [whispering], [tired],
[scared], [screaming].

## Rules (same as R1; see docs/REPAIR-R1-AUTHORING.md)
Header `id<TAB>variants<TAB>tags1<TAB>tags2<TAB>kind<TAB>note`, TAB separated.
10 variants per row separated by ` || `; sentences inside a variant by a plain space;
tag groups per sentence separated by ` | `; same sentence count in every variant;
tags only from pipeline/drama3_tags.py; two clearly different tag sets per row.
Same meaning as the English (dossier `en`) or the owner's phrase. <= 4.5 syllables
per second of `dur` unless the owner's phrase needs more. v1 unique among the
speaker's authored lines (translation/repair_r1/, repair_u1/, repair_r2/).
If an owner phrase collides with a sibling clip's text, put the exact phrase as v2+
and a close variant as v1, and report it.

## Files
- `translation/repair_r2/demoman.00.tsv` (16 rows, id order)
- `translation/repair_r2/heavy.00.tsv` (9 rows, id order)
Dossier: `/data/project/tf2hu/state/repair/r2/dossier/{demoman,heavy}.tsv`.
Examples: `translation/repair_r2/pyro.00.tsv`, `pauling.00.tsv`,
`translation/repair_r1/demoman.00.tsv`, `heavy.00.tsv`.

## Acceptance
```
nice -n 19 /data/project/tf2hu/thirdparty/venv/bin/python -m run.repair_check \
  translation/repair_r2/<speaker>.00.tsv --dossier /data/project/tf2hu/state/repair/r2/dossier \
  --max-rate 7 --allow őrgépágyú,őrgépágyút,kém,kémet,szalámi,gépágyús,gépágyúst,sírj,még,bébi,kő,papír,olló,ott,ne,már,ide,jaj
```
must print `0 errors` for both files. Then `git add` + commit `r2: demoman.00` /
`r2: heavy.00` (never push; the repair loop only uses committed files).
Do not edit run/, pipeline/, common/, mapping/, dashboard/; no GPU; notes in
`agent/notes/r2-author-round4.md`.
