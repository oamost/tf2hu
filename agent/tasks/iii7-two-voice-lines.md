# Task iii7-two-voice-lines: two-speaker TTS for the 28 mann_brothers lines (README III.3, owner chose "two-speaker TTS")

Notes file: agent/notes/iii7-two-voice-lines.md (max 40 lines, not committed). Repo /project/tf2hu, python `/data/project/tf2hu/thirdparty/venv/bin/python`.
Commit, do NOT push. NO GPU use (RVC training / owner gaming): tests with fake runners only. Never read big TSVs whole.

## Problem
`translation/mann_brothers.tsv` (28 rows, ids MB-xxxx) has two voices in ONE clip, marked `<redmond>` and `<blutarch>` in `hungarian`/`tts_text`, e.g.
`<redmond> [worried][shouting] Varazslatok! ... <blutarch> [angry][shouting] Ne higgyenek ...`. `pipeline/synthesis_request.Request.problems()` rejects them
("unclosed scoped tag"), so `run/tts_batch.py` lists all 28 in `state/tts_rejected.tsv`. Drama 3's own multi-speaker syntax is the slot marker `<|speaker:N|>`
(N = index into the ordered `references` list, see `pipeline/synthesis_request.py` `_SPEAKER_SLOT`, `pipeline/drama3_binding.py` `multi_reference_cond`).

## Goal (change `run/tts_batch.py` + a small helper, tests)
1. For rows whose `tts_text` contains `<redmond>` / `<blutarch>` markers: rewrite them to `<|speaker:0|>` (redmond) and `<|speaker:1|>` (blutarch), keep the
   `[tag]` groups that follow each marker exactly as they are. If a clip has only one of the two names, still use the slot of that name and give BOTH references.
   Any other `<...>` marker stays untouched (and the row is rejected as before).
2. References for those rows = exactly two clean single-voice clips, in slot order [redmond, blutarch]: for each name choose deterministically ONE clip of that
   speaker from `state/lines.tsv` (speaker == redmond / blutarch, category speech, 4.0 <= original_duration_sec <= 10.0, ASR text from `state/english.tsv`
   passes the existing reference rules, no "Subtitles"); pick the one with the lowest `sha256(id)` among those. Record both in `state/refs/mann_brothers.tsv`.
3. Output path and seed rules stay as in the other rows (output from the MB row's own path). Timing report as usual.
4. Everything else in the runner is unchanged; ordinary rows must behave bit-identically (existing tests stay green).

## Tests (tests/test_tts_batch.py additions or tests/test_two_voice.py): marker rewrite incl. whitespace/tags, unknown marker still rejected,
reference choice deterministic and from the right speakers, MB row becomes a valid `Request` (`problems() == []`) with 2 references, dry-run counts rejected=0 for them.

## Acceptance (agent/reports/iii7-two-voice-lines.md, <= 25 lines)
1. project-venv `pytest -q tests` rc 0.
2. `... -m run.tts_batch --speaker mann_brothers --dry-run` rc 0 and the tail shows `rejected=0 pending=28`.
(No real synthesis now; the parent runs one MB line later to check that the engine accepts `<|speaker:N|>` followed by `[tag]` groups.)
