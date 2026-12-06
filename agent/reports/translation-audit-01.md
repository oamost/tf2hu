# Translation audit 01 - 4 suspect EN/HU pairs (read-only, no data changed)

EN from state/english.tsv (path-keyed), HU from state/lines.tsv. Neighbour rows (SOLDI-0862..0872, 0993/0995, 1348/1350, SPY-0259/0260/0262) are
correctly paired, so these 4 are genuine translation errors, not path misalignment.

## SOLDI-0873 - sound/vo/soldier_item_birdhead_uber02.mp3 - soldier
EN: "The great eagle scourge returns, hippies!" | HU: "[excited][shouting] Megmentett a féreg! [angry][shouting] Pedig kinyírnám!"
Verdict: WRONG - EN announces the eagle's return; HU says "a worm saved me, though I'd kill it" (a maggot-themed line; every other birdhead line uses "sas"). Fix (10 syll, EN ~11): "[excited][shouting] Visszatér a nagy sas-csapás, [angry][shouting] hippik!"
Term: eagle = sas (no glossary row; consistent with SOLDI-0862..0870).

## SOLDI-0994 - sound/vo/soldier_mvm_tank_dead01.mp3 - soldier - REVIEW
EN: "TAKE US DOWN, MEN!" | HU: "[determined][shouting] Tank megsemmisítve, fiúk!"
Verdict: WRONG - different speech act: EN is a shouted imperative to his men, HU a completed-action report ("tank destroyed"). The EN transcript is itself suspect ("us" is probably "it"/"'em"). Fix (6 syll, current 8): "[determined][shouting] Szedjétek szét, fiúk!"; strict literal: "Vigyetek le minket, fiúk!" (8).
Term: no "Tank" row in tf2_glossary_hu.tsv; "neutralized" = "semlegesítettük" (SOLDI-0995), so "megsemmisítve" is at least consistent.

## SOLDI-1349 - sound/vo/taunts/soldier/soldier_trade_12.mp3 - soldier
EN: "Oh, man!" | HU: "[excited][shouting] Csak az enyém!"
Verdict: WRONG - EN is an admiring/dismayed exclamation, HU a possessive claim ("only mine"), apparently copied from the "This is mine" family (SOLDI-1348). Fix (3 syll, current 4): "[excited][shouting] Hú, ember!" (dismay: "Jaj, ember!").

## SPY-0261 - sound/vo/mvm/norm/spy_mvm_negativevocalization09.mp3 - spy
EN: "AHHHHH!" | HU: "[disappointed][sarcastic][emphasis] Hát ez szép!"
Verdict: SHIFTED - EN is a wordless cry of pain (1.4 s), HU a sarcastic sentence ("well, that's just great"), a comment instead of a scream. Fix (2 syll, current 3): "[disappointed][sarcastic][emphasis] Áááááá!" - or "Ááá, nem!" (3); keep as-is only if the sarcastic read is deliberate.

Verdicts: SOLDI-0873 WRONG, SOLDI-0994 WRONG, SOLDI-1349 WRONG, SPY-0261 SHIFTED.
