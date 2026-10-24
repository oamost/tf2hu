"""Read-only inventory of the installed TF2 English voice VPK directory."""

import argparse
from collections import Counter
import json
from pathlib import Path

from srctools import VPK


PREFIX = "sound/vo/"


def entries(vpk_path):
    archive = VPK(vpk_path)
    return sorted((entry.filename, entry.size, entry.crc) for entry in archive.fileinfos())


def inventory(vpk_path):
    first = entries(vpk_path)
    second = entries(vpk_path)
    voice = [entry for entry in first if entry[0].startswith(PREFIX)]
    directories = Counter()
    extensions = Counter()
    for path, _, _ in voice:
        relative = path[len(PREFIX):]
        directories[relative.split("/", 1)[0] if "/" in relative else "<root>"] += 1
        extensions[Path(relative).suffix.lower() or "<none>"] += 1
    sampled = [voice[i] for i in (0, len(voice) // 2, len(voice) - 1)] if voice else []
    return {
        "vpk": str(vpk_path),
        "total_entries": len(first),
        "voice_entries": len(voice),
        "directories": dict(sorted(directories.items(), key=lambda pair: (-pair[1], pair[0]))),
        "extensions": dict(sorted(extensions.items())),
        "crc_available_for_all_entries": all(crc is not None for _, _, crc in first),
        "crc_entries_present": sum(crc is not None for _, _, crc in first),
        "crc_examples": [
            {"path": path, "size": size, "crc_available": crc is not None,
             "crc32": f"{crc:08x}" if crc is not None else None}
            for path, size, crc in sampled
        ],
        "two_opens_identical": first == second,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--vpk", required=True, type=Path,
                        help="path to tf2_sound_vo_english_dir.vpk")
    parser.add_argument("--json", action="store_true", help="output machine-readable JSON")
    args = parser.parse_args()
    result = inventory(args.vpk)
    if args.json:
        print(json.dumps(result, indent=2, ensure_ascii=False))
        return
    print(f"VPK: {result['vpk']}")
    print(f"Total entries: {result['total_entries']}")
    print(f"sound/vo/ entries: {result['voice_entries']}")
    print("Directory                         Count")
    for directory, count in result["directories"].items():
        print(f"{directory:<32} {count}")
    print("Extension                         Count")
    for extension, count in result["extensions"].items():
        print(f"{extension:<32} {count}")
    for example in result["crc_examples"]:
        print(f"CRC example: {example['path']} size={example['size']} "
              f"available={example['crc_available']} crc32={example['crc32']}")
    print(f"CRC available for ALL entries: {result['crc_available_for_all_entries']} "
          f"({result['crc_entries_present']}/{result['total_entries']})")
    print(f"Entry list (path + size + crc) identical across two opens: "
          f"{result['two_opens_identical']}")


if __name__ == "__main__":
    main()
