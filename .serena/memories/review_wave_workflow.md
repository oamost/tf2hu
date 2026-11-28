# Review wave workflow (2026-11-27) - see agent/HANDOFF.md for the full version

- Owner reviews speaker by speaker in the dashboard (autosave, finals locked). On his report: `run.apply_review finalize --speaker X` (LLM-only), then handle rejects with
  `bash run/apply_review.sh X <round>` (plan/retext/keep/F5/Drama3 candidates/select/rvc/record); text-changing comments need `fix_work/X.r<N>.text_overrides.tsv` (+ also_f5.txt).
- States: grey open, orange note, red rejected, yellow fixed (re-listen), blue accepted, green+lock final. Listening counter = rounds; fix_log = round boundaries.
- Gotchas: F5 is silent for <1 s one-word lines with a forced duration; Whisper gate unreliable on short shouted words; `pkill -f` self-kill; GPU one job at a time (Drama 3 21 GB alone).
- `install_blocked` (every candidate loops): NO fix row is recorded -> the clip stays RED (not yellow) and is absent from the owner's re-listen list: always report it separately with its best ratio.
- Wave runners live in /tmp (GPU-wait + trap EXIT -> llm-control start + .done marker); /tmp wipes on reboot, rebuild from the id lists. Post-wave: rebuild `python -m mapping.lines` (the wave patches lines.tsv live; the diff must stay 0) then `--check`.
- [EN] tag on keep_original clips is derived from mapping/keep_original.tsv by lines.py build() and step_keep; finalize records them with source=keep_original (deliverable = the English original).
