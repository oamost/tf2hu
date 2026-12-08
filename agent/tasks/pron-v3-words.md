# pron-v3-words: pronunciation verdict for every unique Hungarian word (pipeline v3, phase 1)

Goal: every word of the TF2 Hungarian translation gets a verdict on how safely Fish Audio Drama 3 (English-dominant multilingual TTS)
pronounces it, and risky words get replacement candidates. Design: docs/superpowers/specs/2026-12-08-pipeline-v3-clean-slate-design.md section 4.
Follow rule 5c. No GPU. Do not edit code. Notes file: agent/notes/pron-v3-words-<your chunk range>.md (max 40 lines, progress only).

## Input / output
- Input chunks: /data/project/tf2hu/state/review/pron_v3/in/chunk_NNN.tsv (100 words each; columns id, word, lines, takes, p_measured, neighbours).
  `neighbours` = the most similar words (same ending/beginning) with MEASURED P (share of takes Drama 3 said correctly) and what it said instead ("heard").
  `p_measured` = reliable measured P of THIS word (>= 20 takes) or `-`.
- Output per chunk, written IMMEDIATELY when the chunk is done: /data/project/tf2hu/state/review/pron_v3/out/chunk_NNN.tsv, header
  `id<TAB>word<TAB>predicted_sound<TAB>verdict<TAB>reason<TAB>swaps<TAB>note`. One row per input row, same id and word. Write to `chunk_NNN.tsv.tmp`, then rename.
  Before starting a chunk, skip it if its output file already exists (another worker did it).
- Do NOT open /data/project/tf2hu/state/review/pron_sim/ (hidden calibration answers).

## Rules for the verdict
1. `p_measured` given: P >= 0.70 -> `OK`; 0.45-0.70 -> `RISK`; < 0.45 -> `SWAP`. predicted_sound = what Drama 3 most likely says (use the neighbours' "heard" evidence).
2. `p_measured` = `-`: judge from the neighbours (same ending words mostly wrong -> the word is risky too) and the mechanisms:
   LOAN (loanword/name read English-like), VOWELLEN (long vowel shortened), GEMINATE, FINALDEVOICE (final -d/-j/-c/-ny/-gy/-b/-g changed or lost),
   DIGRAPH (cs dzs gy ny ty ly zs sz), COMPOUND (long compound, syllable dropped), INTERJ, SUFFIX (several suffixes), NONE. Combine with `+`.
   About 1 word in 15 is really bad: do not flag everything; plain short common words with simple letters are `OK`. `SWAP` only with a concrete mechanism or measured evidence.
3. For `RISK` and `SWAP` give up to 3 `swaps` separated by `||`: replacements of the SAME word FORM (same case/suffix/tense, so the sentence stays grammatical), meaning unchanged:
   (a) a common synonym, (b) an in-game nickname, (c) a respelling with Hungarian letters only if you are sure the TTS would then say it right. Prefer words whose neighbours are measured high.
   Never swap official TF2 class/item names unless P is measured < 0.45 (then give the nickname). Empty swaps for `OK`.
4. `reason` = taxonomy code(s) or `MEASURED`; `note` = max 12 words, may be empty.

## Acceptance (you run it before replying)
`wc -l` of every out file = 101, and no out file has an id that is missing from its input. Reply with ONE line: DONE <chunk range> and the OK/RISK/SWAP counts.
