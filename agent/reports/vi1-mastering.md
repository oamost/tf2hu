# Report vi1-mastering (VI.1 loudness + duration fit)
Files: pipeline/mastering.py, tests/test_mastering.py (committed). Notes: agent/notes/vi1-mastering.md. DeepSeek predecessor left nothing; built from scratch. CPU only.
Tools: rubberband CLI + ffmpeg rubberband filter present (no OWNER need); fallback chain rubberband -3 -D -> ffmpeg rubberband -> atempo (row class gets "+atempo").
Design: core (speech between its own -50 dB/20 ms edges) stretched to the original's core length; lead/trail rebuilt to the original's (total length = original);
 pure gain to the original's LUFS (ebur128, clamp 24 dB, silent clip: 0 dB), alimiter + final scale only if true peak > -1 dBTP. Core stretch > +-20 % => retake.
 Extra CLI option `--lines` (default state/lines.tsv; pilot uses state/pilot/lines.tsv). Rows: speech/tts + nonspeech/rvc_only, copy skipped. Output 48 kHz mono s16.
1. `nice -n 10 venv/python -m pytest -q tests` -> 190 passed, rc 0 (tests/test_mastering.py: 28 tests incl. real rubberband, pitch kept 220 Hz).
2. `nice -n 10 venv/python -m pipeline.mastering --speaker heavy --lines state/pilot/lines.tsv --src-root /data/project/tf2hu/tts --limit 10 --jobs 4` -> rc 0.
   Only 6 of the 10 pilot clips have a TTS take in tts/heavy (4 missing: dosi_end_03, sandwichtaunt11, sf12_attack04, sf12_badmagic09), so selected=6 missing=4.
id ratio class lufs_orig/in/out gain lead_o/out trail_o/out retake
HEAVY-0060 0.838 retake -15.6/-17.3/-15.9 +1.7 61/63 45/61 1
HEAVY-0196 1.287 retake -13.2/-14.1/-13.3 +0.9 37/39 384/382 1
HEAVY-0235 1.516 retake -15.0/-15.3/-15.0 +0.3 126/128 39/37 1
HEAVY-0317 0.620 retake -14.3/-12.5/-14.3 -1.8 48/48 47/54 1
HEAVY-0360 1.010 fit -13.5/-18.3/-14.1 +4.8 57/59 46/45 0
HEAVY-0362 0.942 fit -12.7/-16.4/-13.1 +3.7 83/86 64/63 0
Output durations (ffprobe) 4.4147 s vs 4.4227 s original mp3 container (HEAVY-0360), 3.5004 vs 3.5084 (0362): the 8 ms gap is the mp3 container/encoder delay; decoded lengths are identical.
Observations: 4 of 6 TTS takes are retake (0.62..1.52), only 2 fit; lufs_out is up to 0.6 LU below target where the -1 dBTP ceiling bit (within +-1 LU). Retake ids: state/mastering/heavy.retake.txt.
Mastered wavs: /data/project/tf2hu/mastered/heavy/. Not pushed.
