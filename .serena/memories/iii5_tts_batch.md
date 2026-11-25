tf2hu III.5 TTS batch runner (2026-11-25)
- run/tts_batch.py: resumable Drama 3 batch run, one speaker at a time, fake-injectable run_sequence.
- take_lineage has NO file store; the runner persists per-line JSON at paths.STATE/lineage/<speaker>/<id>.json
  (attempts + stages dicts, accepted flag) and a resume lookup (lineage_accepted) that re-hashes the WAV.
- Resume rule: skip only when attempt==0 and a selected complete attempt + complete stage match the on-disk bytes;
  replaced audio is MOVED to <wav dir>/_takes/<stem>.attempt<K-1>.wav (K>0) or .stale.wav.
- Pilot lines.tsv has no category/rule columns -> missing/empty means speech/tts.
- Staging under paths.TMP/tts_staging/<speaker>; logs go to paths.LOG with the [TTS] tag (rvc_train.emit shape).
- Tests: tests/test_tts_batch.py (8, no GPU). Acceptance: pytest rc 0, dry-run rc 0; the real GPU run is left
  to the parent because the card is busy with RVC training.
