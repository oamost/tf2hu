Authoritative English text of TF2 voice lines (verified 2026-12-06).

`state/english.tsv` is a **Whisper transcript and is wrong on real lines** — never "fix" a Hungarian
translation because the Whisper English looks different. Measured on 4 audited lines, Whisper was wrong in 2:
- `sound/vo/taunts/soldier/soldier_trade_12.mp3`: game says "all mine" (Whisper: "Oh, man!")
- `sound/vo/soldier_mvm_tank_dead01.mp3`: game says "Tank is DOWN, men!" (Whisper: "TAKE US DOWN, MEN!")

Where the real text lives:
- TF2 `closecaption_english.txt` has **no VO entries** (65 lines, only `#commentary` tokens); no closecaption file in any VPK.
- The real strings are in `tf/tf2_misc_dir.vpk` -> `scripts/game_sounds_vo_phonemes.txt`, one block per sound keyed by
  `vo\soldier_mvm_tank_dead01.mp3` (backslashes, .mp3) with a `PLAINTEXT { <line> }` block. It covers `vo\` only,
  so `vo\mvm\norm\...` (MvM) sounds have no entry.
- Read it with the project venv (`srctools` is installed): `srctools.vpk.VPK(path)`, iterate entries, match
  `e.name == "scripts/game_sounds_vo_phonemes.txt"`, `bytes(e.read()).decode("utf-8", "replace")`.
- Tool: `run/tf2_phonemes.py` extracts the whole map into `state/tf2_phonemes_en.tsv` (`path<TAB>english`).

Use it to judge whether a Hungarian line is a translation error, before touching `translation/*.tsv`.
