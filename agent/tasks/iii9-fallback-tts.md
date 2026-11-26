# Task iii9-fallback-tts: Hungarian pronunciation fallback TTS + benchmark on the bad Drama 3 clips

Notes file: agent/notes/iii9-fallback-tts.md (max 40 lines, not committed). Repo /project/tf2hu, venv python `/data/project/tf2hu/thirdparty/venv/bin/python`. Commit, do NOT push.
Why: Drama 3 mispronounces many short/shouted Hungarian lines (47 % `bad` in the Whisper gate; the owner knows this is a model limit that retakes cannot fix). Owner decision: use the
Hungarian TTS with the best pronunciation as a FALLBACK; emotion and timbre do not matter (RVC replaces the timbre afterwards). The choice must be made by MEASUREMENT with our own gate.

## Engine (owner has hands-on experience with F5-TTS and chose it; no model comparison needed)
1. F5-TTS Hungarian (PRIMARY): GitHub `Maxdorger/f5-tts-hungarian` (F5-TTS v1 Base fine-tune, ~640 MB checkpoint + 67-token HU vocab, 24 kHz, needs a 5-15 s reference clip + its transcript).
   Reference for a speaker = one of that speaker's `ok` Drama 3 clips (verdict ok in `state/tts_verify/<speaker>.tsv`, 5-12 s, lowest sha256(id)), so the style stays near the Drama 3 voice.
All licences are non-commercial: personal use only; say so in the module docstring.

## Part A: env + adapters
- New env `thirdparty/alt_tts_env` (python 3.12 via uv like `run/rvc_env.py`; pins in `requirements-alt-tts.txt`; torch cu126/cu128). Declare downloaded weights in `run/bootstrap.py` (name, size, sha256, url) or document the HF revision.
- `pipeline/fallback_tts.py`: `clean_text(tts_text)` (drop `[tag]` groups and `<...>`/`<|speaker:N|>` markers, collapse spaces, keep Hungarian letters and punctuation), `synthesize(engine, text, out_wav, *, voice/reference)` for `piper` and `f5`,
  output 48 kHz mono s16 WAV (resample), deterministic (fixed seed for f5). CLI `python -m pipeline.fallback_tts --engine piper --text "..." --out X.wav`.
  Gender map for Piper voices: female characters `administrator`, `pauling` -> `berta` (try `anna` too in the bench); all others -> `imre`.

## Part B (REPLACES the old benchmark; owner decision: NO pilot/subset benchmark, the whole failing set goes through F5): `run/fallback_run.py`
CLI `python -m run.fallback_run --speaker S | --all [--limit N] [--emit-ids FILE] [--dry-run]` (F5 is the only engine; drop Piper entirely, do not build the benchmark).
- Failing set = per speaker, the rows whose NEWEST verdict in `state/tts_verify/<speaker>.tsv` is `bad` (read-only), restricted to lines.tsv rows category speech rule tts, with an existing Drama 3 wav.
- Per clip: reference = the speaker's deterministic Hungarian reference (one `ok` Drama 3 clip of that speaker, 5-12 s, lowest sha256(id), newest verdict ok, wav exists; its text = that row's `hungarian` through `clean_text`);
  target text = `clean_text(tts_text)`; F5 fixed seed; output 48 kHz mono s16. If a speaker has no usable reference, fall back to the `ok` clip with the closest duration to 8 s; report it.
- Placement (so `run/tts_verify.py` keeps the BETTER take automatically): let K = (highest `attempt` in the speaker's verify table) + 1. Move the current wav to `<wav dir>/_takes/<stem>.attempt<K-1>.wav`
  (same naming `run/tts_batch.py` uses), write the F5 wav to the final path, write `state/lineage/<speaker>/<id>.json` with `engine: "f5"`, `attempt: K`, reference id; sidecar `state/fallback_run/<speaker>.tsv`
  (`id engine attempt reference_id seconds orig_seconds`) makes the run resumable. Never delete audio. Update nothing else under state/.
- `--emit-ids FILE`: write the ids that were synthesised (one per line) so the caller can run `python -m run.tts_verify --speaker S --only-ids FILE` (Whisper, rvc_env python) afterwards;
  that verify step must then swap back to the Drama 3 take when F5 is not better (existing `keep_best_take`; check with a test that the F5 take at attempt K is handled the same as a retake).
- Batch efficiently: load F5 once per speaker (or once overall), batch inference if the F5 API supports it. Print progress every 50 clips and a final summary (clips, seconds, peak VRAM).
- GPU is FREE now (the Drama 3 run was stopped): after the tests, run a smoke test on 20 clips of `heavy` (real F5, then real `run.tts_verify --only-ids`) and report the numbers
  (pass rate of those 20). Do NOT start the full run; the parent launches it.

## Tests (tests/test_fallback_tts.py, tests/test_fallback_run.py, no GPU): `clean_text` cases (tags, speaker markers, multiple spaces, accents kept), failing-set selection from verify tables, reference choice determinism, take placement and attempt number K, sidecar resume, swap-back by the verifier. Inject synthesisers.

## Acceptance (agent/reports/iii9-fallback-tts.md <= 25 lines: exact commands, rc, tails)
1. venv `pytest -q tests` rc 0. 2. env built; `python -m pipeline.fallback_tts --engine f5 --text "Szép volt, bajtársak!" --reference-from heavy --out /tmp/x.wav` rc 0 (or your equivalent CLI).
3. `python -m run.fallback_run --speaker heavy --limit 20 --emit-ids /tmp/ids.txt` rc 0, then `rvc_env python -m run.tts_verify --speaker heavy --only-ids /tmp/ids.txt` rc 0 with the ok/bad numbers; report the F5 seconds per clip and peak VRAM.
