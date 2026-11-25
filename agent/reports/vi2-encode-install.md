# Report vi2-encode-install (README VI.2 / VI.3)

Status: done, committed (not pushed). CPU only, nothing written to the real game or to /data state.

## Files
- `pipeline/encode_final.py`: `--speaker S|--all|--check`, `--src-root` (default MASTERED), `--nonspeech-root`, `--jobs 8`, `--nice 10`
  (also `--input-root --pack-root --lines --state` for tests). Writes `paths.PACK/sound/vo/...`, `state/pack.tsv`, `state/pack_missing.tsv`.
- `run/install_dub.py`: `--install|--remove|--status [--game] [--dry-run] [--force]`, overlay `tf/custom/tf2hu_hungarian_vo`.
- `tests/test_pack.py` (13 cases, real ffmpeg), `tests/test_install_dub.py` (16 cases, fake game dir).

## Design notes
- Mastered clip location assumed `<MASTERED>/<speaker>/<path without sound/vo/ and ext>.wav` (same rule as tts/); matches vi1 spec.
- mp3 -> libmp3lame CBR 128k (VBR originals too), 22.05 kHz -> 32k; wav -> pcm_s16le at original rate/channels (stereo: mono duplicated).
- Missing clips are only listed (`pack_missing.tsv`), a stale pack file of a now-missing clip is deleted; copy rows byte-identical (sha256).
- `--speaker` runs merge into pack.tsv/pack_missing.tsv (other speakers' rows kept). Resume: encode skipped when the output is newer than the source.
- install: atomic copy, idempotent (sha256 compare), stale manifest files removed, manifest has files+sha256+bytes+date+pack_hash.
  Every target is checked to stay inside the overlay (`..`, absolute, symlink escape, tampered manifest refused, rc 2). No sv_pure text anywhere.

## Evidence
1. `/data/project/tf2hu/thirdparty/venv/bin/python -m pytest -q tests` -> rc 0, `162 passed in 26.66s` (29 new).
2. `... -m run.install_dub --status` -> rc 0 (`pack: 0 files (not built yet)`, `installed: no`), real game path /game/Steam/steamapps/common/Team Fortress 2.
3. `... -m run.install_dub --install --dry-run` -> rc 0 (`plan: copy 0 ... dry run: nothing written`); real install with an empty pack is refused (rc 2).
4. Read-only sanity on 200 random real originals: target mapping gave 199x mp3 44.1k mono 128k, 1x wav 44.1k mono.

## Not done / open
- No real encode run yet (no mastered clips exist). First real run: `nice -n 10 ... -m pipeline.encode_final --all --jobs 4`, then `--check`.
