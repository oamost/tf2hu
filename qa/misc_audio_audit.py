"""Inventory and explicitly classify audio outside TF2's voice archive."""

from __future__ import annotations

import json
from collections import Counter
from pathlib import Path
import re

from srctools import VPK

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_VPK = Path("/private/SteamLibrary/steamapps/common/Team Fortress 2/tf/tf2_sound_misc_dir.vpk")
DEFAULT_REPORT = ROOT / "state/misc_audio_audit.json"
_CATEGORIES = ("non_speech_sfx", "music_or_jingle", "commentary_scope_decision", "other_review")


def _read_text(path: Path) -> str:
    data = path.read_bytes()
    for encoding in ("utf-16", "utf-8-sig", "utf-8"):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    return ""


def _spoken_caption_paths() -> set[str]:
    path = ROOT / "input/resource/closecaption_english.txt"
    if not path.is_file():
        return set()
    text = _read_text(path)
    result = set()
    for match in re.finditer(r"(?im)^\s*([^\s{}]+\.(?:wav|mp3))\s+([^\r\n]+)", text):
        key, value = match.groups()
        if not re.search(r"(?:\[sfx\]|<sfx>)", value, re.IGNORECASE):
            result.add(key.replace("\\", "/").strip('"').lower())
    return result


def _soundscript_paths() -> set[str]:
    paths = set()
    for source in sorted((ROOT / "input/scripts").glob("game_sounds*.txt")):
        paths.update(m.group(0).replace("\\", "/").lower() for m in
                     re.finditer(r"(?i)(?:sound/)?[\w./-]+\.(?:wav|mp3)", _read_text(source)))
    return paths


def _category(path: str, spoken: set[str], scripted: set[str]) -> str:
    lowered = path.lower().replace("\\", "/")
    if lowered.startswith("sound/commentary/"):
        return "commentary_scope_decision"
    if lowered.startswith("sound/vo/"):
        return "other_review"
    if lowered.startswith(("sound/music/", "sound/ui/")):
        return "music_or_jingle"
    if (lowered in spoken or lowered.removeprefix("sound/") in spoken
            or lowered in scripted or lowered.removeprefix("sound/") in scripted):
        return "other_review"
    if lowered.startswith(tuple(f"sound/{d}/" for d in
            ("weapons", "physics", "doors", "plats", "items", "player", "ambient", "misc", "passtime", "coach"))):
        return "non_speech_sfx"
    # Explicit fallback keeps the inventory exhaustive while flagging unknown areas.
    return "other_review"


def audit_misc_vpk(*, vpk_path: str | Path = DEFAULT_VPK,
                   report_out: str | Path | None = DEFAULT_REPORT) -> dict:
    """Classify every WAV/MP3 indexed in the misc directory VPK."""
    with VPK(vpk_path) as archive:
        names = sorted(entry.filename for entry in archive.fileinfos())
    audio = [name for name in names if Path(name).suffix.lower() in (".wav", ".mp3")]
    spoken, scripted = _spoken_caption_paths(), _soundscript_paths()
    top_dirs: Counter[str] = Counter()
    categories: Counter[str] = Counter()
    for name in audio:
        normalized = name.replace("\\", "/")
        parts = normalized.split("/")
        top_dirs[f"{parts[0]}/{parts[1]}" if len(parts) > 1 else parts[0]] += 1
        categories[_category(normalized, spoken, scripted)] += 1
    coaches = sorted(name for name in audio
                     if name.lower().startswith("sound/coach/") and name.lower().endswith(".wav"))
    mp3 = sum(Path(name).suffix.lower() == ".mp3" for name in audio)
    wav = sum(Path(name).suffix.lower() == ".wav" for name in audio)
    summary = {
        "total_audio_entries": len(audio), "mp3_count": mp3, "wav_count": wav,
        "non_audio_entries": len(names) - len(audio),
        "by_top_dir": dict(sorted(top_dirs.items())),
        "by_category": {name: categories[name] for name in _CATEGORIES},
        "coach_wavs": coaches,
        "commentary_mp3_count": sum(name.lower().startswith("sound/commentary/") and name.lower().endswith(".mp3") for name in audio),
        "unaccounted_count": len(audio) - sum(categories.values()),
    }
    if report_out is not None:
        destination = Path(report_out)
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_text(json.dumps(summary, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return summary


if __name__ == "__main__":
    print(json.dumps(audit_misc_vpk(), indent=2, ensure_ascii=False))
