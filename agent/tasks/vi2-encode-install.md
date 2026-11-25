# Task vi2-encode-install: encode to the original format + install/uninstall overlay (README VI.2 / VI.3)

Notes file: agent/notes/vi2-encode-install.md (max 40 lines, not committed). Repo /project/tf2hu, venv python. Commit, do NOT push. CPU only. NEVER write into the game's stock files; only the overlay folder below.

## Facts
- Original formats (12 728 files; measured with ffprobe): mp3 44.1 kHz mono 128 kbps CBR (9168), mp3 44.1 kHz mono VBR ~80-90 kbps (~80), mp3 22.05 kHz mono 32 kbps (9), pcm_s16le 44.1 kHz mono wav (53), pcm_s16le 44.1 kHz STEREO wav (7).
- Source engine reads mp3/wav, max 2 channels; loose files in `<game>/tf/custom/<name>/sound/vo/...` override the stock VO (Valve `tf/custom/readme.txt`, TF2 wiki); no VPK needed;
  the path inside the overlay must equal the original `sound/vo/...` path INCLUDING its extension (the soundscripts reference e.g. `vo/heavy_no01.mp3`).
- sv_pure: the OWNER has run replaced TF2 voice lines from `tf/custom` on secure official servers before; it works. Do NOT print any sv_pure warning and do not claim it is blocked.
- Game root: `paths.game_root()` (Steam libraryfolders). Overlay name: `tf2hu_hungarian_vo`.

## Goal 1: `pipeline/encode_final.py`, CLI `python -m pipeline.encode_final --speaker S|--all [--src-root paths.MASTERED] [--jobs 8]`
For every row of `lines.tsv` (all categories) produce `paths.FINAL_PACK/<original path>` (`paths.PACK` = `/data/project/tf2hu/pack`, already defined in `paths.py`; also `paths.MASTERED`; do not edit `paths.py`):
- speech/tts and nonspeech/rvc_only rows: take the mastered wav (or `--src-root` per category) and encode to the ORIGINAL file's format: codec by extension (mp3 -> libmp3lame CBR 128 kbps for the VBR ones too,
  22.05 kHz originals -> 22.05 kHz 32 kbps; wav originals -> pcm_s16le at the original's rate/channels; a stereo original gets the mono clip duplicated to 2 channels), sample rate = the original's.
- nonspeech/copy rows: copy the original byte-for-byte (sha256 identical).
- Rows without a produced clip yet (not converted/mastered): NOT written, listed in `state/pack_missing.tsv` (`speaker id path reason`), never substituted silently.
- `state/pack.tsv`: `path codec rate channels bytes sha256 source(copy|dub)`. Verify with ffprobe that every produced file matches the original's codec/rate/channels (`--check`, rc != 0 on mismatch).

## Goal 2: `run/install_dub.py`, CLI `python -m run.install_dub --install|--remove|--status [--game PATH] [--dry-run]`
- `--install`: copy (hardlink if same filesystem is NOT possible across /data and the game library: copy) every file of the pack into `<game>/tf/custom/tf2hu_hungarian_vo/sound/vo/<rel>`;
  write `<overlay>/tf2hu_manifest.json` (file list + sha256 + date + pack hash). Refuse if the game process is running (`pgrep -x hl2_linux|tf_linux64`) unless `--force`.
  Never touch anything outside the overlay folder.
- `--remove`: delete only files listed in the manifest, then the overlay folder if empty. `--status`: installed? how many files, manifest hash vs pack.
- `--dry-run` prints the plan only. Everything idempotent.

## Tests (tests/test_pack.py, tests/test_install_dub.py; fake game dir under tmp_path, small synthetic wavs, real ffmpeg for the encode test)
Format mapping table (all five original classes), copy rows byte-identical, missing clips listed not faked, install/remove symmetry (stock files untouched, outside-overlay write refused), dry-run, running-game refusal.

## Acceptance (agent/reports/vi2-encode-install.md <= 25 lines)
1. venv `pytest -q tests` rc 0. 2. `python -m run.install_dub --status` rc 0 and `--install --dry-run` rc 0 against the REAL game path, writing nothing.
