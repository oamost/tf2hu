# emotion-tags-01: line review of every translation - emotion tags + Drama 3-friendly wording (LLM, CPU only)

Notes file: agent/notes/emotion-tags-01.md (your memory: glossary status, which chunks are done; re-read after compaction).
Repo /project/tf2hu. Python /data/project/tf2hu/thirdparty/venv/bin/python. Read AGENTS.md first. No GPU, no review.db writes.

## Why (owner 2026-11-30)
1. The Hungarian takes carry ~65 % of the original's emotion: tags are often too weak / single, and the emotion often
   changes INSIDE a line (inline tags are supported everywhere: `[calm] Rendben. [angry][shouting] De most már elég!`).
2. Drama 3 keeps mispronouncing some words on every seed (szanitéc -> szaniték, harminc -> harmink, s read as sz:
   "meg is" -> "meg isz", gy -> g, őrtorony -> őrtoroni). Reword those lines so they can be generated cleanly.

## Step 1 (once): TF2 glossary
Build `mapping/tf2_glossary_hu.tsv` (english, hungarian, d3_safe, note) from the Hungarian TF2 wiki
(wiki.teamfortress.com, `/hu` pages: classes, weapons, buildings, game modes, items). Use searxng / webfetch.
d3_safe = no if the word appears in a chunk's `risk` column with a low ok% (e.g. szanitéc): then give a safe alternative
in note (owner: "doki" for szanitéc). Commit it.

## Step 2: chunks
Input `state/review/emotion/chunks/<speaker>_NN.tsv` (build once: `python -m run.emotion_tags prep` after
`/data/project/tf2hu/out/preview/emotion_cues.log` says "done"). Columns: id, english (original), hungarian, tts_text
(current Drama 3 input), cue ("EN kiabál/csúcsos" = original shouts; "HU laposabb" = Hungarian take flatter), risk
(words with P(Drama 3 right) < 60 % from `state/review/d3_pronunciation.tsv`, 8024 words: `word p% ->what the ASR heard`;
look up any replacement word there too and prefer words with p >= 0.8).
Output `state/review/emotion/proposals/<same name>.tsv`, header `id	new_tts_text	new_hungarian	reason`, ONLY changed lines
(header-only file when none change):
- new_tts_text = the full Drama 3 input: a tag group at the start and a new group wherever the emotion changes; 1..3 tags
  per group, ONLY from pipeline/drama3_tags.py (VOCABULARY + EVENTS); its words must equal the (new) Hungarian line.
- new_hungarian = the plain new line, only when the wording changes; reason = a few English words.

## Rules
- Match the ORIGINAL delivery (English text, character, cue). Cue "EN kiabál/csúcsos" without [shouting]/[screaming] ->
  add it; laughs -> [laughing]/[chuckling]/[laughs]; pain/effort -> [groaning]/[gasping]/[panting]; strengthen weak emotions.
- Reword when `risk` lists a word below ~50 %, or the line has a known trap: final -c (harminc, perc, harc, tánc, franc),
  s/sz/gy/ny heavy words, long compounds (őrgépágyú, őrtorony). Prefer a natural Hungarian alternative with the same
  meaning and roughly the same length: "harminc másodperc" -> "fél perc", "szanitéc" -> "doki". Use the glossary terms
  unless d3_safe = no.
- Keep TF2's spirit, humour and each character's voice (Heavy's broken pride, Spy's elegance, Soldier's bluster,
  Administrator's cold precision); natural Hungarian, no anglicisms unless the character uses them.
- Never touch lines that already fit; expect ~1/3 tag changes and far fewer rewordings.

## Process / acceptance
Work speaker by speaker (heavy, soldier, scout, demoman first), update the notes file after each chunk, commit small
(English), never push. `python -m run.emotion_tags apply --dry-run` must exit 0. Report (<= 25 lines) to
agent/reports/emotion-tags-01.md: glossary rows, chunks done, proposals per speaker (tags / wording), dry-run tail.
