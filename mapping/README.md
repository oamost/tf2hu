# `mapping/` — Team Fortress 2 bridge

Everything that knows about TF2 lives here. This directory turns pristine
game data into the generic dataset the pipeline understands, and turns generic
pipeline output back into a game-installable layout.

Responsibilities:

- voice ↔ text ↔ speaker ↔ class associations, with provenance and confidence
- context: when, where and why a line plays (response rules, events, maps)
- per-character voice profiles and reference material
- input → output → install-target path and naming maps
- Hungarian glossary (names, weapons, maps, slang, catchphrases)
- pronunciation lexicon
- inventories, hashes and extraction manifests
- legacy migration data from `/private/tf2datasetgen` (with provenance markers)

Rules:

- Mapping is explicit and inspectable. No hidden heuristics buried in code.
- Every imported legacy artifact records where it came from and how far it was
  verified against the current game build.
- No audio or models here; those belong in `input/`, `output/` or `thirdparty/`.
