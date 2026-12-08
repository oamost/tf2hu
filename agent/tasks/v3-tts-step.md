# v3-tts-step: one engine call per batch that renders 5 takes per line (TDD, runner injected, no GPU)

Context: pipeline v3 plan docs/superpowers/plans/2026-12-08-pipeline-v3.md task 5. A batch = <= 32 lines of one speaker (run/v3_plan.py Batch). Existing helpers in run/tts_batch.py:
`_plan_rows(rows, speaker, attempt, tts_root, input_root, english, table)` returns one plan per row (keys row, target, used, request, problem, ref_rows); `seed_for(line_id, attempt)`;
`drama3_adapter.run_sequence(requests, staging_dir=, cpu_expert_layers=, threads=)` returns {"items":[{"line_id","output_path","audio_duration_ms",...}]}. Follow rule 5c; TDD.
Notes file: agent/notes/v3-tts-step.md.

## Deliverable: run/v3_tts.py + tests/test_v3_tts.py
`def plan_takes(batch_rows: list[dict], speaker: str, takes: list[tuple[str, str]], raw_root: Path, english: dict, input_root: Path | None = None, table=()) -> list[dict]`
- `takes` = [(label, text_field)], e.g. [("A","text_a"),("B","text_a"),...,("F","alt1")]; label A-E = 5 primary takes of the same text, F-H = alternative-text takes.
- For every take and every row make a copy of the row with `id = f"{id}~{label}"` (unique line id => distinct seed via seed_for and a distinct result key) and `tts_text = row[text_field]`,
  call `_plan_rows([that row], speaker, 0, raw_root / label, input_root, english, table)`, and return all plans with extra keys `line_id` (original id) and `label`.
  Targets then land in raw_root/<label>/<speaker>/<rel>.wav (check output_path).
`def synthesize(plans: list[dict], *, runner=None, staging_dir, cpu_expert_layers=None, threads=4) -> dict[str, dict]`
- ONE runner call with all requests (`runner = runner or drama3_adapter.run_sequence`); if it raises, bisect like run_resilient in run/tts_batch.py (halve, retry; a single failing plan is recorded, not raised).
- Returns {f"{line_id}~{label}": {"ok": bool, "path": str, "duration_s": float, "error": str}}; never raises for one bad take.
Tests (fake runner writing nothing): the 5 labels of a line have 5 distinct seeds; same input twice gives identical seeds; targets are under the label dirs; a fake runner that raises
for any chunk containing id "X~C" yields ok=False only for that take after bisecting; alt takes use the alt text.

## Acceptance (paste the tails)
`/data/project/tf2hu/thirdparty/venv/bin/python -m pytest -q tests/test_v3_tts.py` all passed, then the full `-m pytest -q tests` no failures.
Commit run/v3_tts.py + tests/test_v3_tts.py only ("pipeline v3: 5-take TTS step"); do not push. Reply: DONE and the pytest tails.
