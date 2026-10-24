# `output/` — finalized Hungarian dub

This directory holds the finished Hungarian voice lines, ready to be pulled back
into the game.

Rules:

- Structure is equivalent to `input/`: one finalized Hungarian counterpart for
  every original voice line, at the same relative path.
- Finished audio only. No mapping logic, temporary renders, QA reports or
  pipeline bookkeeping.
- A file may only appear here after it passed QA (`qa/`).
- The layout must remain directly installable by the packaging step without
  per-file manual fixes.
