# HANDOFF emotion-tags-02 / tagreview-sniper-2-4 (chunks sniper_02, sniper_03, sniper_04)

## State
- DONE: read spec, all three chunks (sniper_02 = SNIPE-0254..0517, sniper_03 = 0518..0768, sniper_04 = 0769..0902),
  d3_pronunciation.tsv lookups, glossary d3_safe check. Decisions + safe/risky word table in `agent/notes/tagreview-sniper-2-4.md` (re-read it first).
- NOT DONE: no proposal file written yet. Nothing else touched (no commit, no apply).

## Files
- Input: `/data/project/tf2hu/state/review/emotion/chunks/sniper_0{2,3,4}.tsv` (7 cols, header `id english hungarian tts_text cue risk tempo`).
- Output to write: `/data/project/tf2hu/state/review/emotion/proposals/manual_full_sniper_0{2,3,4}.tsv`,
  header `id<TAB>new_tts_text<TAB>new_hungarian<TAB>reason`, only changed lines, reason `full review: tags|reworded|shortened`.
- Reference style: `proposals/manual_full_sniper_01.tsv` (87 changed rows).

## Decisions (consistent across all three chunks)
- "Mesterlövész" (p .39) -> "Lövész"; "Gépágyús" (.36) -> "nagy ember" (glossary d3_safe=no for both). Keep Piró (.43), Doki (.54), Robbantós (.57), Kém, Mérnök (official/no better alternative).
- "Kapd be" (kapd .07) -> "Megvagy"/"Ezt vidd" (vidd .91); "Lealázva" (.24) -> "Megalázva"; "mulya" (.15) -> "tökfej" (.77); "korcs" (.32) -> "féreg" (.81); "a fene" (.30) -> "A mindenit"/"Ördögbe" (.98) with variety; "Piskóta" (.08) -> "Szia" (.84); "szevasz" (.20) -> "Szia"; "nyisszantás" (.24) -> "vágás" (.86); "gyanítom" (.47) -> "Sejtem" (.81); "kerüld" (.31) -> "hárítsd".
- Shorten ONLY where tempo >= 1.5x (RÖVIDÍTENI) and a natural shorter wording exists; never touch lines that fit (<1.2x). Add/repair tags where cue says EN kiabál (shouting), laughs (laughing/chuckling), screams (screaming), and in-line emotion changes; max 3 distinct tags per group; `[panicked, speaking fast]` is ONE tag.
- Do not reword just because a word appears in `risk` if it is >= ~50 % or a class name with no safe alternative (the help lines "Segítség/Segíts" .36/.38 stay).

## Commands already run
- `awk -F'\t' ...` dumps of the three chunk files (readable), `grep -P '^word\t' state/review/d3_pronunciation.tsv` (p_correct = col 5),
  `grep -P '^(Sniper|Heavy|...)\t' mapping/tf2_glossary_hu.tsv` (d3_safe column).

## Next step (exact)
1. Write the three proposal TSVs with real TABs (verify: `awk -F'\t' 'NF!=4{print NR": "$0}' <file>` prints nothing).
2. Run from /project/tf2hu: `/data/project/tf2hu/thirdparty/venv/bin/python -m run.emotion_tags apply --dry-run`
   -> must print no `SKIP manual_full_sniper_0[2-4]` line (SKIPs of other chunks are fine). `validate_tts` needs the words of
   new_tts_text to equal `new_hungarian` (or be >=0.85 similar), so always fill new_hungarian when the wording changes.
3. Reply per spec: per chunk `<name>: <lines changed> (tags N, reworded N, shortened N)` + anything odd. No commit.
