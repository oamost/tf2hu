"""Single source of truth for where tf2hu keeps data outside the repository.

The repository holds authored code and the translation corpus only.  Everything
downloaded, extracted, trained or generated lives under ``DATA`` (default
``/data/project/tf2hu``; override with the ``TF2HU_DATA`` environment variable)::

    thirdparty/   upstream tools, venvs, models, caches (and tmp/)
    input/        phase I   raw English voice clips, byte-identical to the VPK
    rvc/dataset/  phase II  per-speaker RVC training slices
    rvc/models/   phase II  per-speaker trained RVC models
    tts/          phase III raw Hungarian Drama 3 clips, per speaker
    converted/    phase IV  RVC-converted Hungarian clips, per speaker
    final/        phase V   voice-isolator cleaned clips
    state/        machine state and the project log

The Team Fortress 2 installation is never hardcoded: it is discovered through
the Steam library metadata (``libraryfolders.vdf``), see ``game_root()``.
"""

from __future__ import annotations

import os
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent   # repository root (this file lives in common/)
DATA = Path(os.environ.get("TF2HU_DATA", "/data/project/tf2hu"))

THIRDPARTY = DATA / "thirdparty"
TMP = THIRDPARTY / "tmp"
INPUT = DATA / "input"
RVC_DATASET = DATA / "rvc" / "dataset"
RVC_MODELS = DATA / "rvc" / "models"
TTS = DATA / "tts"
CONVERTED = DATA / "converted"
FINAL = DATA / "final"
MASTERED = DATA / "mastered"
PACK = DATA / "pack"
STATE = DATA / "state"
LOG = STATE / "log.txt"

DATA_DIRS = (THIRDPARTY, TMP, INPUT, RVC_DATASET, RVC_MODELS, TTS, CONVERTED,
             FINAL, MASTERED, PACK, STATE)

TF2_APPID = "440"
TF2_DIRNAME = "Team Fortress 2"
VO_VPK = "tf/tf2_sound_vo_english_dir.vpk"


def ensure_dirs() -> None:
    """Create the data layout (idempotent)."""
    for directory in DATA_DIRS:
        directory.mkdir(parents=True, exist_ok=True)


def _steam_vdf_candidates() -> list[Path]:
    home = Path.home()
    found = [home / ".local/share/Steam/steamapps/libraryfolders.vdf",
             home / ".steam/steam/steamapps/libraryfolders.vdf"]
    extra = os.environ.get("TF2HU_STEAM_VDF")
    if extra:
        found.append(Path(extra))
    return found


def steam_libraries(vdf_paths: list[Path] | None = None) -> list[Path]:
    """Steam library roots listed by the given (or default) libraryfolders.vdf."""
    libraries: list[Path] = []
    for vdf in vdf_paths if vdf_paths is not None else _steam_vdf_candidates():
        if not vdf.is_file():
            continue
        text = vdf.read_text(encoding="utf-8", errors="replace")
        libraries.extend(Path(value.replace("\\\\", "\\")) for value in
                         re.findall(r'"path"\s*"((?:\\.|[^"\\])*)"', text))
    return libraries


def game_root(vdf_paths: list[Path] | None = None) -> Path:
    """The Team Fortress 2 install directory, discovered via Steam metadata.

    Honours ``TF2HU_GAME`` when set.  Raises if the VO VPK is not found, or if
    the installation is ambiguous.
    """
    override = os.environ.get("TF2HU_GAME")
    candidates = [Path(override)] if override else [
        lib / "steamapps/common" / TF2_DIRNAME for lib in steam_libraries(vdf_paths)]
    valid = {c.resolve() for c in candidates if (c / VO_VPK).is_file()}
    if not valid:
        raise FileNotFoundError(
            "no valid Team Fortress 2 installation found; set TF2HU_GAME or "
            "TF2HU_STEAM_VDF (path to libraryfolders.vdf)")
    if len(valid) > 1:
        raise RuntimeError("ambiguous Team Fortress 2 installations: "
                           + ", ".join(sorted(map(str, valid))))
    return next(iter(valid))


def vo_vpk(vdf_paths: list[Path] | None = None) -> Path:
    return game_root(vdf_paths) / VO_VPK
