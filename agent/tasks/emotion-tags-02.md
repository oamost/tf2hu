# emotion-tags-02: full line review of the remaining chunks (tags + Drama 3-safe wording + length fit). CPU only, no GPU.

Repo /project/tf2hu. Python: /data/project/tf2hu/thirdparty/venv/bin/python. You may ONLY write your proposal files
(below); no git, no other file, no `apply` without `--dry-run`, no GPU. Follows rule 5c: use serena/shell for lookups.

## Why (owner 2026-11-30)
The Hungarian TTS carries ~65 % of the original's emotion (tags too weak/single; emotion changes INSIDE lines), Drama 3
mispronounces some words on every seed, and 22 % of the takes run > 1.2x longer than the English original (the
mastering can only speed up to 1.35x). One pass per line fixes all three.

## Input / output
Input: `/data/project/tf2hu/state/review/emotion/chunks/<name>.tsv`, columns `id english hungarian tts_text cue risk tempo`
(cue: how the original sounds vs the Hungarian take; risk: words with P(Drama 3 right) < 60 %, `word p% ->heard`;
tempo: `HU 1.37x hosszabb` = the Hungarian take is that much longer than the English clip, `(RÖVIDÍTENI)` >= 1.5x).
Output: `/data/project/tf2hu/state/review/emotion/proposals/manual_full_<name>.tsv`, header
`id<TAB>new_tts_text<TAB>new_hungarian<TAB>reason`, ONLY the lines that change (header-only file if none). Examples:
`MEDIC-0007<TAB>[mocking] Micsoda szégyen! [disdainful] Egy tudós meglépett az iratokkal!<TAB><TAB>full review`.
- new_tts_text = the FULL Drama 3 input: a tag group at the start AND a new group at every sentence / where the emotion
  changes; 1..3 distinct tags per group, only from: angry, anxious, bored, calm, chuckling, clear throat, confident,
  confused, contemptuous, curious, delighted, determined, disappointed, disdainful, disgusted, doubtful, embarrassed,
  empathetic, emphasis, excited, frustrated, gasping, grateful, groaning, happy, hopeful, hysterical, in a hurry tone,
  indifferent, jealous, laughing, laughs, mocking, moved, nervous, nostalgic, optimistic, "panicked, speaking fast" (ONE tag: [panicked, speaking fast]),
  panting, proud, regretful, relaxed, resigned, sad, sarcastic, satisfied, scared, screaming, shaky breath, shouting,
  sighing, sighs, singing, sobbing, surprised, sympathetic, tired, uncertain, upset, whispering, worried.
  Two-voice lines (`<redmond>` ...) keep their markers. Its words must equal new_hungarian (or the current line).
- new_hungarian = the plain new line, only when the wording changes (leave the cell empty otherwise).

## Rules
1. Match the ORIGINAL delivery (read `english` + `cue` + the character). "EN kiabál/csúcsos" -> add [shouting]/[screaming];
   laughs -> [laughing]/[chuckling]; pain/effort -> [groaning]/[gasping]/[panting]; strengthen weak or single emotions.
2. Wording safety: reword when `risk` lists a word below ~50 % or the line has a trap (final -c: harminc, perc, harc, tánc,
   franc; s/sz/gy/ny-heavy words; long compounds: őrgépágyú, őrtorony). Look replacement words up in
   `state/review/d3_pronunciation.tsv` (`grep -P '^word\t'`, p_correct column; prefer >= 0.8). Official game terms:
   `mapping/tf2_glossary_hu.tsv` (e.g. Medic = Szanitéc, Heavy = Gépágyús, Demoman = Robbantós, Pyro = Piró, Dispenser =
   Adagoló, Sentry = Őrtorony); keep them unless d3_safe = no, then use a natural safe alternative ("szanitéc" -> "doki",
   "harminc másodperc" -> "fél perc"). Pronunciation respellings live in `mapping/tts_lexicon.tsv`; do not duplicate them.
3. Length fit: when `tempo` is set, shorten the wording ONLY if a natural Hungarian line with the SAME meaning, joke
   and voice exists that is clearly shorter (fewer syllables: drop fillers such as "hát/na/bizony/tehát", contract
   clauses, shorter synonyms). Aim at the length of the English line. Never drop story information; never shorten
   when nothing natural exists (short interjections stay). Say "shortened" in the reason.
4. Keep each character's voice: Heavy's broken pride, Spy's elegance, Soldier's bluster, Administrator's cold precision,
   Scout's brashness, Sniper's dry Aussie, Demoman's drunk Scot, Engineer's Texan calm, Medic's German doctor, Pauling's
   brisk professionalism. Natural Hungarian, no anglicisms unless the character uses them. Never touch lines that fit.
5. Expect ~1/3 tag changes, few rewordings, ~10 % shortenings. Do not invent content; do not change names.

## Acceptance
`cd /project/tf2hu && /data/project/tf2hu/thirdparty/venv/bin/python -m run.emotion_tags apply --dry-run` prints no
`SKIP manual_full_<your names>` line (fix those first; it is read-only with --dry-run). Final reply <= 12 lines:
per chunk `<name>: <lines changed> (tags N, reworded N, shortened N)`, plus anything odd. Never ask questions; decide.
