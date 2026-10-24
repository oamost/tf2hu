# `input/` — original game verbatims

This directory holds data extracted **verbatim** from the Team Fortress 2
installation: audio, text, soundscripts, captions and other stock material.

Rules:

- Nothing invented by us goes here. No JSON schemas, no mappings, no annotations,
  no derived metadata, no pipeline bookkeeping.
- Preserve original file paths, names and content so the extraction can be
  verified and reinstalled byte-for-byte.
- Structure mirrors the game's own layout, which makes it directly comparable
  with `output/`.

All annotations, inventories, hashes and interpretations belong in `mapping/`.
