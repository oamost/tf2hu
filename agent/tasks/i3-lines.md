# Task i3-lines: per-line table (README I.3 + I.4 + I.5)

Notes file: agent/notes/i3-lines.md (your memory across compactions, max 40 lines, not committed).
Repo: /project/tf2hu. Python: `python3 -I` is NOT needed here (trusted code); run with `python3 -m`.
Data root: `paths.DATA` (/data/project/tf2hu). Original English clips: `paths.INPUT/sound/vo/<path>`.

IMPORTANT: never read the big TSVs whole (12k lines). Use `head -5`, `cut`, `awk`, `sort | uniq -c`. Read only `mapping/roster.py` lines 1-140 and 117-130 (`classify`) plus its docstring.

## Goal
Create `mapping/lines.py` (module + CLI `python3 -m mapping.lines [--check]`) that builds
`paths.STATE/lines.tsv`: ONE row per file of `mapping/manifest_audio.tsv` (12 728 rows, column `path` = `sound/vo/...`).

## Inputs (already in repo)
- `mapping/manifest_audio.tsv`: columns `path bytes crc32`.
- `mapping/roster.py`: `roster.classify(path) -> speaker slug or "sfx"` (read its docstring first).
- `translation/<speaker>.tsv` (tab separated, header row):
  `id path hungarian tags original_duration_sec estimated_hu_syllables required_syllables_per_second timing_risk tts_text suggested_shorter_hungarian suggested_syllables_per_second`
  `path` here is relative to `sound/vo/` (e.g. `compmode/cm_heavy_gamewon_01.mp3`), so the manifest path is `sound/vo/` + it.
  Note: some rows have `timing_risk` in {LOW, REVIEW, UNMEASURABLE}; the file also contains one stray header-like line, check for it.

## Output columns of lines.tsv
`speaker path id hungarian tags original_duration_sec timing_risk tts_text category rule`
- `speaker`: from `roster.classify`. `id`: translation id or empty. Text columns empty when no translation row.
- `original_duration_sec`: take from the translation row; when missing/empty, MEASURE with `ffprobe -v error -show_entries format=duration -of csv=p=0 <file>` (ffprobe is installed). Round to 3 decimals.
- `category`: `speech` | `nonspeech` | `unknown`.
  - `speech`: has a translation row whose `hungarian` contains at least one letter that is not part of a pure vocalisation (see rules file).
  - `nonspeech`: matches the rules in `mapping/nonspeech_rules.tsv` (below) or all sfx-speaker files.
  - `unknown`: no translation row and no rule matched; these must be listed, never silently guessed.
- `rule`: one of `copy` (install the original unchanged), `rvc_only` (convert voice only), `tts` (full TTS + RVC). speech -> `tts`; sfx -> `copy`; nonspeech per the rules file.

## Rules file `mapping/nonspeech_rules.tsv` (you create it)
Columns: `pattern_type pattern rule note`. `pattern_type` in {`hungarian_regex`, `path_glob`, `speaker`}.
Seed rules: `hungarian_regex` for pure laughter/grunt/scream rows (e.g. `^(\[[a-z ]+\]\s*)?((ha|he|hm+|uh+|ah+|oh+|ugh|argh|aaa+)[ !.,?-]*)+$`, case-insensitive) -> `rvc_only`;
`speaker pyro` rows whose hungarian is only `Mm`/`Mmph`/`Hm` style mumbling -> `rvc_only`; `speaker sfx` -> `copy`; `speaker bot_worker` -> `rvc_only`.
Keep it conservative: a line with even one real word stays `speech`. Print per-rule hit counts in the CLI report.

## Reports (CLI prints, rc=0 unless --check finds errors)
- rows per speaker per category; manifest files without a translation row, translation rows whose path is not in the manifest (orphans), duplicate paths, total duration.
- `--check` exits 1 if any orphan/duplicate exists or the TSV is stale/missing.

## Tests
`qa/` was deleted on purpose; put tests in `tests/test_lines.py` (pytest-style, plain asserts, small synthetic fixtures via tmp_path; no GPU, no network).

## Acceptance (report exact commands, exit codes, output tail)
1. `python3 -m mapping.lines` -> rc=0, writes `/data/project/tf2hu/state/lines.tsv` with 12728 data rows.
2. `python3 -m mapping.lines --check` -> rc=0 or a real list of orphans (report it, do not hide it).
3. `python3 -m pytest -q tests/test_lines.py` -> pass (if pytest is missing use `python3 -m unittest`).
Commit to a short English message; do NOT push. Update README rows I.3/I.4/I.5 status to `kész` only if the acceptance passed.
