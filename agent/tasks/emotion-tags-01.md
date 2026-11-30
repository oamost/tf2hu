# emotion-tags-01: review the Drama 3 emotion tags of every line (LLM judgment, CPU only)

Notes file: agent/notes/emotion-tags-01.md (your memory: which chunks are done; re-read after every compaction).
Repo /project/tf2hu. Python /data/project/tf2hu/thirdparty/venv/bin/python. Read AGENTS.md first. No GPU, no review.db writes.

## Why
Owner: the Hungarian takes carry ~65 % of the original's emotion and delivery. Nearly every line has tags, but often too
weak or only one: e.g. [confident] where the original shouts, or [angry] alone where [angry][shouting] is needed.

## Input
`state/review/emotion/chunks/<speaker>_NN.tsv` (build once: `python -m run.emotion_tags prep` after
`/data/project/tf2hu/out/preview/emotion_cues.log` says "done"). Columns: id, english (the original line), hungarian,
tags (current, as sent to Drama 3), cue (measured from the audio: "EN kiabál/csúcsos" = the original shouts / has a loud
peak; "HU laposabb" = the Hungarian take is flatter than the original; "dallam EN x / HU y" = pitch range).

## Output
For each chunk `state/review/emotion/proposals/<same file name>.tsv` with header `id	new_tags	reason`, ONLY for lines whose
tags should change; an empty file (header only) when nothing changes. new_tags = 1..3 tags like `[angry][shouting]`, chosen
ONLY from `ALLOWED` in run/emotion_tags.py. reason = a few English words.

## Rules
- Goal: the Hungarian take should sound like the ORIGINAL English delivery. Use the English text, the character
  (TF2 mercenary / announcer / Halloween boss) and the cue. Order: emotion first, delivery second ([excited][shouting]).
- Cue "EN kiabál/csúcsos" without a delivery tag -> add [shouting] (or [screaming] for pain / panic / battle cries).
- Laughs -> [laughing] / [chuckling]; pain, effort -> [groaning] / [gasping]; quiet, sneaky (Spy) -> [whispering] only
  when the original is really quiet ("EN visszafogott").
- Strengthen weak emotions when the text and cue say so (confident -> excited/proud; worried -> scared; frustrated -> angry).
- Do NOT touch lines that already fit; do NOT add more than 3 tags; never change the Hungarian text.
- Expect roughly a third of the lines to change; if you change almost all or almost none of a chunk, re-check.

## Process
Work speaker by speaker, chunk by chunk (start with heavy, soldier, scout, demoman). After each chunk update the notes file.
Commit proposals in small commits (English). Never push.

## Acceptance
`python -m run.emotion_tags apply --dry-run` -> exit 0 (no invalid rows), prints the number of proposals.
Report (<= 25 lines) to agent/reports/emotion-tags-01.md: chunks done, proposals per speaker, dry-run output tail.
