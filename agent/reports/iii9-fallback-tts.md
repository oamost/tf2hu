# iii9-fallback-tts report (F5-TTS Hungarian fallback), 2026-11-26

Commits (not pushed): env+pins+bootstrap, `pipeline/fallback_tts.py`, `run/fallback_run.py` + tests.

1. `venv/bin/python -m pytest -q tests` -> rc 0, `270 passed`.
2. `alt_tts_env/bin/python -m pipeline.fallback_tts --engine f5 --text "Szép volt, bajtársak!" --reference-from heavy --out /tmp/x.wav`
   -> rc 0, 48000 Hz mono PCM_16, 2.59 s, peak VRAM 1352 MiB.
   Fix needed: torchaudio 2.9.1 loads via torchcodec 0.17 (`undefined symbol: torch_list_size`); `fallback_tts._patch_torchaudio_load` routes `torchaudio.load` to soundfile.
3. Owner correction applied: failing set = `state/pron_check/<speaker>.f5.txt` (or `--ids-file FILE`) INTERSECT newest verdict bad, not in
   `state/gap_compact/<speaker>.tsv`, wav exists. List missing and no `--ids-file` -> rc 2 "REFUSED" (checked: `run.fallback_run --speaker heavy --limit 20` -> rc 2).
4. Smoke, 20 heavy ids from /tmp/pron_smoke_heavy.txt:
   `alt_tts_env/bin/python -m run.fallback_run --speaker heavy --ids-file /tmp/pron_smoke_heavy.txt --emit-ids /tmp/ids.txt` -> rc 0
   `clips=20 audio_seconds=39.5 wall_seconds=23.7 peak_vram_mib=1352` (~1.2 s/clip incl. model load).
   `rvc_env/bin/python -m run.tts_verify --speaker heavy --only-ids /tmp/ids.txt --max-attempts 5 --batch-size 16` -> rc 0
   `clips=20 ok=3 bad=17 mean_wer=0.493 attempt=2`, `swapped=11` (Drama 3 take restored; the new row carries the restored take's verdict).
   Per clip (Drama wer -> final): ok after F5: HEAVY-0263 (0.60->0.00), HEAVY-0950 (0.40->0.20), HEAVY-1077 (0.50->0.25); better but still bad: HEAVY-0820 (1.00->0.50);
   F5 kept on ties (no worse): 0944, 0986, 1249, 0125, 0525; 11 swapped back (F5 worse): e.g. 0323, 0214, 0199, 1145.
   Duration F5/original: mean 1.09, min 0.97, max 1.45.
   Net: only 4 of 20 improved at the whisper gate; F5 is no clear win for these near-miss lines (small sample).
5. Full run NOT started. Resume sidecar: `state/fallback_run/heavy.tsv` (20 rows), lineage under `state/lineage/heavy/`.
   Note: the 20 smoke clips are now at attempt 2 in the verify table; a later `--all` skips them (sidecar).
