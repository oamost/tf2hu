# word-lexicon-01: global TTS pronunciation lexicon + word-risk badges in the dashboard (CPU only)

Notes file: agent/notes/word-lexicon-01.md (your memory across compactions; keep it current, max 40 lines).
Repo /project/tf2hu. Python: /data/project/tf2hu/thirdparty/venv/bin/python. Read AGENTS.md first. NO GPU work.
Never write to state/review/review.db. Commit (small, English messages); never push.

## Why
Drama 3 mispronounces some Hungarian words on every seed (final "c" -> "k": harminc->harmink, szanitéc->szaniték;
őrtorony->őrtoroni; férgek->fervek; francba->frankba). Owner wants (a) one global list of risky words and their fixes,
(b) to SEE on the dashboard which clips contain a risky word and what the ASR heard.

## 1. `mapping/tts_lexicon.tsv` (new, committed) + `common/tts_lexicon.py` (new)
Columns: `word	kind	tts_forms	status	note`. kind = `respell` (TTS spelling only, text unchanged) | `replace` (synonym,
changes the line: needs the owner's OK) | `watch` (risky, no fix yet). tts_forms = `||`-separated candidates.
status = `candidate` | `approved` | `rejected`. Seed rows (status candidate, kind watch unless given):
 őrtorony / őrtornyot / őrtornyok (respell candidates "őr-torony"||"őrtoroony"), férgek / férgeket ("fér-gek"||"férrgek"),
 francba ("franc-ba"||"frantsba"), őrgépágyú / őrgépágyút ("őr-gépágyú"), szanitéc (kind replace, tts_forms "doki",
 note "owner fixed one clip with doki"), and every word ending in "c" that occurs in state/lines.tsv `hungarian`
 (respell candidates: replace the final c with "ts" || "cc"), e.g. harminc, szanitéc, harc, nyápic.
`common/tts_lexicon.py`: `load(path=None) -> list[Entry]`; `risky_words(text, entries) -> list[str]` (case-insensitive,
whole words incl. Hungarian letters); `apply(text, entries) -> str` replaces ONLY entries with kind respell AND status
approved by their FIRST tts_form, keeping case of the first letter and the punctuation/[tags] untouched.
Hook `apply` into the two synthesis sites, using approved entries only (today: none, so no behaviour change):
`run/tts_batch.py` text_of(row) (~line 150) and `run/apply_review.py` synth(text=...) (~line 470).

## 2. `run/word_flags.py` (new) -> `state/review/word_flags.tsv` (id, words, heard)
For every row of state/lines.tsv (id via run.tts_batch.row_key): risky words of `hungarian` (lexicon) PLUS
"truncated ending" evidence: a word >= 4 letters whose current-take transcript word has the same stem but a different
or missing last 1-2 letters (e.g. harminc->harmink/harmin). Current transcript = best.hyp in
state/review/fix_work/<speaker>.select.json if present, else the last row for the id in state/tts_verify/<speaker>.tsv;
if state/pron_check/<speaker>.tsv has hyp_hu for the id, a truncation counts only when BOTH transcripts show it.
`heard` = "word->asr_word" pairs. Pure functions unit-tested; the CLI only does I/O. Atomic write.

## 3. Dashboard
- `dashboard/Models/Models.cs` Clip record: add `string Wflags` (the "words | heard" text, "" when none).
- `dashboard/Services/CatalogService.cs`: read state/review/word_flags.tsv (if present) once per catalog refresh, fill Wflags.
- `review.html`: in the clip row (near the gate badge, ~line 191) a badge "⚠ szó" with title = the words and heard pairs
  (use textContent, never innerHTML); a filter select next to fGate: "Bármely szó" / "⚠ kockázatos szó"; the clip
  sheet shows the line "Kockázatos szó: …  (ASR: …)". Hungarian UI text, no keyboard shortcuts.
- Build: `./review.sh build` must succeed. Do NOT restart the owner's running server (he is reviewing).

## Tests / acceptance
tests/test_tts_lexicon.py, tests/test_word_flags.py (hermetic: tmp files, never the real state/).
`/data/project/tf2hu/thirdparty/venv/bin/python -m pytest -q tests` all pass (today 340);
`./review.sh build` rc=0; `python -m run.word_flags` runs on the real data and prints counts (clips flagged, by speaker).
Report (<= 25 lines) to agent/reports/word-lexicon-01.md: files, test tail, flagged counts.
