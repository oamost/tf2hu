"""Extract the authoritative English voice line of every VO sound from the game.

``english.tsv`` is a Whisper transcript and it is wrong on real lines (it heard
"Oh, man!" where the game says "all mine").  ``scripts/game_sounds_vo_phonemes.txt``
inside ``tf/tf2_misc_dir.vpk`` carries the game's own text per sound, so it is the
source of truth.

    python -m run.tf2_phonemes [--vpk PATH] [--out PATH]

The default VPK comes from ``TF2_VPK``, else the discovered Steam install, else the
known absolute path.  The TSV (``path<TAB>english``, sorted by path) goes to
``<state>/tf2_phonemes_en.tsv``.
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from common import paths  # noqa: E402

PHONEMES_ENTRY = "scripts/game_sounds_vo_phonemes.txt"
DEFAULT_VPK = Path("/game/Steam/steamapps/common/Team Fortress 2/tf/tf2_misc_dir.vpk")
KEYWORDS = {"VERSION", "PLAINTEXT", "WORDS", "EMPHASIS", "OPTIONS"}


def parse(text: str) -> dict[str, str]:
    """Map ``sound/vo/...`` sound paths to their first PLAINTEXT line.

    The file is a sequence of blocks: a key line such as
    ``vo\\soldier_mvm_tank_dead01.mp3`` (relative to ``sound/``), then a braced
    body holding ``VERSION``, ``PLAINTEXT { ... }``, ``WORDS { ... }`` and so on.
    Only the first PLAINTEXT line is kept.  Blocks without PLAINTEXT and
    malformed blocks are skipped, never raised on.
    """
    result: dict[str, str] = {}
    lines = text.splitlines()
    count = len(lines)
    key: str | None = None
    index = 0
    while index < count:
        line = lines[index].strip()
        index += 1
        if not line or line in ("{", "}"):
            continue
        if line.endswith(".mp3") and line not in KEYWORDS:
            sound = line.replace("\\", "/").lstrip("/")
            if not sound.startswith("sound/"):
                sound = "sound/" + sound
            key = sound
            continue
        if line != "PLAINTEXT":
            continue
        # Expect `{` then the first non-empty line inside the block.
        while index < count and not lines[index].strip():
            index += 1
        if index >= count or lines[index].strip() != "{":
            continue
        index += 1
        while index < count and not lines[index].strip():
            index += 1
        if index >= count:
            break
        spoken = lines[index].strip()
        index += 1
        if spoken == "}":
            continue
        if key is not None:
            result.setdefault(key, spoken)
    return result


def extract(vpk_path: Path) -> dict[str, str]:
    """Read the phoneme file out of the given VPK and parse it."""
    import srctools.vpk  # lazy: the test suite runs without srctools

    vpk = srctools.vpk.VPK(str(vpk_path))
    try:
        for entry in vpk:
            if entry.name == PHONEMES_ENTRY:
                return parse(bytes(entry.read()).decode("utf-8", errors="replace"))
        raise FileNotFoundError(f"{PHONEMES_ENTRY} not found in {vpk_path}")
    finally:
        close = getattr(vpk, "close", None)
        if close is not None:
            close()


def default_vpk() -> Path:
    override = os.environ.get("TF2_VPK")
    if override:
        return Path(override)
    try:
        discovered = paths.game_root() / "tf" / "tf2_misc_dir.vpk"
    except (FileNotFoundError, RuntimeError):
        return DEFAULT_VPK
    return discovered if discovered.is_file() else DEFAULT_VPK


def write_tsv(mapping: dict[str, str], out: Path) -> int:
    out.parent.mkdir(parents=True, exist_ok=True)
    ordered = sorted(mapping.items())
    with out.open("w", encoding="utf-8", newline="") as handle:
        handle.write("path\tenglish\n")
        for sound, spoken in ordered:
            handle.write(f"{sound}\t{spoken}\n")
    return len(ordered)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--vpk", type=Path, default=None, help="tf2_misc_dir.vpk")
    parser.add_argument("--out", type=Path, default=None, help="output TSV")
    args = parser.parse_args(argv)
    vpk = args.vpk or default_vpk()
    out = args.out or paths.STATE / "tf2_phonemes_en.tsv"
    rows = write_tsv(extract(vpk), out)
    print(f"rows={rows}")
    print(out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
