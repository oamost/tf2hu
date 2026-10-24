# `pipeline/` — reusable, game-agnostic components

This is the core engineering of the project. Each subdirectory is an independent,
composable component with an explicit input/output contract.

Hard rules:

- **No Team Fortress 2 knowledge.** No game paths, class names, voice-file
  naming conventions, engine details or TF2-specific dictionaries. Anything that
  needs that knowledge lives in `mapping/`.
- Components consume and emit generic, documented data structures. A component
  must be runnable on any conforming dataset and testable with synthetic
  fixtures.
- Prefer small, single-purpose components over one monolith. Every component
  should be replaceable without rewriting the others.
- Determinism where possible; explicit caching and resume for expensive work.
- Each component documents its contract (inputs, outputs, parameters, failure
  modes) in a visible Markdown file next to its code.

Expected shape as research lands (names are provisional until decided):

```
pipeline/
  text/           normalization, segmentation, SSML/phoneme prep
  translate/      pluggable translation backends
  synthesize/     TTS / voice cloning adapters
  align/          timing, duration fitting
  master/         loudness, EQ, format conversion
  package/        target-layout emitter (layout supplied by mapping)
  orchestrate/    end-to-end runs, resume, caching
```
