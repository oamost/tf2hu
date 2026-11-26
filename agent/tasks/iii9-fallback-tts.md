# Task iii9-fallback-tts: Hungarian pronunciation fallback TTS + benchmark on the bad Drama 3 clips

Notes file: agent/notes/iii9-fallback-tts.md (max 40 lines, not committed). Repo /project/tf2hu, venv python `/data/project/tf2hu/thirdparty/venv/bin/python`. Commit, do NOT push.
Why: Drama 3 mispronounces many short/shouted Hungarian lines (47 % `bad` in the Whisper gate; the owner knows this is a model limit that retakes cannot fix). Owner decision: use the
Hungarian TTS with the best pronunciation as a FALLBACK; emotion and timbre do not matter (RVC replaces the timbre afterwards). The choice must be made by MEASUREMENT with our own gate.

## Candidates (owner has hands-on experience with F5-TTS and expects it to be the best: F5 is the PRIMARY engine, Piper is the cheap CPU baseline)
2. Piper (baseline) `hu_HU-berta-medium`, `hu_HU-anna-medium`, `hu_HU-imre-medium` (VITS ONNX, ~64 MB each, CPU, no reference clip). HF repo `rhasspy/piper-voices` (path `hu/hu_HU/<voice>/medium/`), `pip install piper-tts`.
1. F5-TTS Hungarian (PRIMARY): GitHub `Maxdorger/f5-tts-hungarian` (F5-TTS v1 Base fine-tune, ~640 MB checkpoint + 67-token HU vocab, 24 kHz, needs a 5-15 s reference clip + its transcript).
   Reference for a speaker = one of that speaker's `ok` Drama 3 clips (verdict ok in `state/tts_verify/<speaker>.tsv`, 5-12 s, lowest sha256(id)), so the style stays near the Drama 3 voice.
3. (optional, only if F5 and Piper pass < 60 % of the bad clips) `Cseti/VibeVoice_7B_hun_v2` (7B, ~14 GB bf16, research licence).
All licences are non-commercial: personal use only; say so in the module docstring.

## Part A: env + adapters
- New env `thirdparty/alt_tts_env` (python 3.12 via uv like `run/rvc_env.py`; pins in `requirements-alt-tts.txt`; torch cu126/cu128). Declare downloaded weights in `run/bootstrap.py` (name, size, sha256, url) or document the HF revision.
- `pipeline/fallback_tts.py`: `clean_text(tts_text)` (drop `[tag]` groups and `<...>`/`<|speaker:N|>` markers, collapse spaces, keep Hungarian letters and punctuation), `synthesize(engine, text, out_wav, *, voice/reference)` for `piper` and `f5`,
  output 48 kHz mono s16 WAV (resample), deterministic (fixed seed for f5). CLI `python -m pipeline.fallback_tts --engine piper --text "..." --out X.wav`.
  Gender map for Piper voices: female characters `administrator`, `pauling` -> `berta` (try `anna` too in the bench); all others -> `imre`.

## Part B: benchmark `run/fallback_bench.py` (`python -m run.fallback_bench --n 200 [--engines piper f5] [--speakers ...]`)
- Sample N clips deterministically (lowest sha256(id), spread over speakers proportionally) among ids whose NEWEST verdict in `state/tts_verify/*.tsv` is `bad` (read the tables only, read-only).
- For each engine synthesise into `paths.TMP/fallback_bench/<engine>/<id>.wav`, transcribe with the Whisper gate (`run.tts_verify.whisper_transcriber`, rvc_env python, same length-aware limits `evaluate`), and write
  `state/fallback_bench/<engine>.tsv`: `id speaker ref_text hyp_text wer metric verdict seconds orig_seconds`. Print per engine: pass rate (ok share), median WER, duration ratio median, and the per-speaker pass rates.
- RULE: GPU use only while `nvidia-smi --query-gpu=memory.used --format=csv,noheader` is < 8000 MiB (the Drama 3 retake run uses ~21 GB; Piper runs on CPU anyway, run that regardless, with `nice -n 10`).

## Tests (tests/test_fallback_tts.py, no GPU): `clean_text` cases (tags, speaker markers, multiple spaces, accents kept), sampling determinism and proportionality, bench table format, gender map. Inject synthesisers/transcribers.

## Acceptance (agent/reports/iii9-fallback-tts.md <= 25 lines: exact commands, rc, tails)
1. venv `pytest -q tests` rc 0. 2. env built; `python -m pipeline.fallback_tts --engine piper --text "Szép volt, bajtársak!" --out /tmp/x.wav` rc 0 (CPU).
3. `python -m run.fallback_bench --n 200 --engines f5 piper` rc 0 with both pass rates printed. F5 needs ~8 GB VRAM and Whisper ~8 GB: run them only when `nvidia-smi` shows < 8000 MiB used (a Drama 3 retake run may hold ~21 GB; check, and if busy report 'GPU busy, F5 bench not run' and run only Piper with Whisper on CPU, --n 60). Build the F5 pieces so that the bench can be started later with one command.
