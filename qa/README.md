# `qa/` — quality assurance and feedback

QA decides whether `output/` is fit to be installed, and closes the loop when it
is not.

Responsibilities:

- `qa/preflight.py` — mandatory repository/session preflight (tooling, contracts,
  filesystem hygiene, game source access).
- Automated checks on every output file: existence, format, sample rate,
  channels, duration, silence, clipping, loudness (LUFS), Hungarian ASR
  back-check, structural equivalence with `input/`.
- Coverage checks: every original line has exactly one finalized Hungarian line.
- Scoring/thresholds and a machine-readable QA report.
- Feedback: failed checks map to concrete pipeline parameters, triggering
  re-rendering rather than manual patching.
- Subjective listening rubric and sign-off notes.

Output of QA is evidence. A claim without a re-runnable check is not QA.

Generated preflight report: `qa/preflight_report.md` (gitignored).
