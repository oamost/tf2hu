# emotion-tags-03-short: length-fit pass for lines that run long (heavy, medic, merasmus). CPU only.

Repo /project/tf2hu. Python /data/project/tf2hu/thirdparty/venv/bin/python. Follow rule 5c. Write only your proposal files; no git.
These speakers' tags and risky words were already reviewed (the chunk `tts_text`/`hungarian` columns are the CURRENT applied text).
Input: /data/project/tf2hu/state/review/emotion/chunks/short_<speaker>.tsv (columns id english hungarian tts_text cue risk tempo;
every row has tempo = HU take is Nx longer than the English clip). Output:
/data/project/tf2hu/state/review/emotion/proposals/manual_short_<speaker>.tsv, header `id<TAB>new_tts_text<TAB>new_hungarian<TAB>reason`, ONLY lines you shorten.
Rule: shorten only when a natural Hungarian line with the SAME meaning, joke and voice exists that is clearly shorter (fewer syllables:
drop fillers, contract clauses, shorter synonyms), aiming at the English clip's length; prioritise tempo >= 1.4. Keep the tag groups
(tags may move with the words; 1..3 distinct tags per group, only valid project tags; `panicked, speaking fast` is ONE tag), keep official
class names (mapping/tf2_glossary_hu.tsv), keep number jokes, keep each character's voice (Heavy: broken-Russian pride, simple sentences;
Medic: German doctor, gleeful; Merasmus: pompous theatrical wizard). Prefer words with p >= 0.8 in state/review/d3_pronunciation.tsv; avoid
words listed in `risk`. Never drop story information; short interjections stay. new_tts_text words must equal new_hungarian.
Acceptance: `python -m run.emotion_tags apply --dry-run` prints no `SKIP manual_short_*`. Final reply <= 8 lines: per speaker rows shortened.
