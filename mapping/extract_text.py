"""Extract the game's voice-related text into ``input/`` byte-for-byte.

Text is the translation ground truth: the soundscripts say which file belongs to
which event, the talker rules say when the game chooses it, the phoneme file is
the game's own phonetic transcript, and the localisation files are the only
authority on what Hungarian players actually see for a class, a weapon or a game
mode.

Scope is deliberately narrow.  The installation holds ~100k files, most of them
irrelevant to voice; this extracts the 42 files that decide what is said, when it
is said, and what it is called in Hungarian.  Everything else stays in the game.

The same three properties as audio extraction apply, for the same reasons: byte
fidelity against the archive's own CRC where one exists, idempotency so a second
run rewrites nothing, and a committed manifest (``mapping/manifest_text.tsv``)
that makes re-extraction diffable.

Usage::

    mapping/extract_text.py            # extract what is missing or wrong
    mapping/extract_text.py --verify   # check input/ against the game, write nothing
"""

from __future__ import annotations

import os
import sys
import zlib

import srctools.vpk

TF_DIR = "/private/SteamLibrary/steamapps/common/Team Fortress 2/tf"
MISC_VPK = os.path.join(TF_DIR, "tf2_misc_dir.vpk")
INPUT = "input"
MANIFEST = "mapping/manifest_text.tsv"
HEADER = ("source", "path", "bytes", "crc32")

#: Files read straight off disk rather than out of the archive.  The localisation
#: lives loose in the installation; it is the same data the game ships.
DISK_FILES = (
    "resource/tf_english.txt",
    "resource/tf_hungarian.txt",
    "resource/closecaption_english.txt",
    "resource/closecaption_hungarian.txt",
)


def wanted(name: str) -> bool:
    """True for the archive files this project actually consumes."""
    if not name.endswith((".txt", ".cfg")):
        return False
    if name.startswith("scripts/talker/"):
        return True
    base = name.rsplit("/", 1)[-1]
    return name.startswith("scripts/") and "game_sounds" in base


def vpk_entries() -> list:
    with srctools.vpk.VPK(MISC_VPK) as vpk:
        return sorted((entry for entry in vpk if wanted(entry.name)),
                      key=lambda entry: entry.name)


def disk_file(rel: str) -> str:
    return os.path.join(TF_DIR, rel.replace("/", os.sep))


def crc_of_file(path: str) -> tuple[int, int]:
    crc = 0
    size = 0
    with open(path, "rb") as handle:
        while True:
            chunk = handle.read(1 << 20)
            if not chunk:
                break
            size += len(chunk)
            crc = zlib.crc32(chunk, crc)
    return size, crc & 0xFFFFFFFF


def write_bytes(target: str, data: bytes, size: int, crc: int, label: str) -> str:
    """Write one file and prove what landed on disk is what was read."""
    if os.path.exists(target):
        have_size, have_crc = crc_of_file(target)
        if have_size == size and have_crc == crc:
            return "kept"
    os.makedirs(os.path.dirname(target), exist_ok=True)
    partial = target + ".partial"
    with open(partial, "wb") as handle:
        handle.write(data)
    wrote_size, wrote_crc = crc_of_file(partial)
    if (wrote_size, wrote_crc) != (size, crc):
        os.remove(partial)
        raise SystemExit(f"FAIL {label}: wrote {wrote_size}B crc {wrote_crc:08x}, "
                         f"read {size}B crc {crc:08x}")
    os.replace(partial, target)
    return "wrote"


def collect() -> list[tuple[str, str, bytes, int, int]]:
    """Return (source, relpath, data, size, crc) for everything in scope."""
    out = []
    for entry in vpk_entries():
        data = bytes(entry.read())
        out.append(("vpk", entry.name, data, entry.size,
                    entry.crc & 0xFFFFFFFF))
    for rel in DISK_FILES:
        path = disk_file(rel)
        with open(path, "rb") as handle:
            data = handle.read()
        size, crc = crc_of_file(path)
        out.append(("disk", rel, data, size, crc))
    return out


def main(argv: list[str]) -> int:
    items = collect()
    verify_only = "--verify" in argv

    counts: dict[str, int] = {}
    problems: list[str] = []
    for source, rel, data, size, crc in items:
        target = os.path.join(INPUT, rel)
        if verify_only:
            if not os.path.exists(target):
                problems.append(f"missing {rel}")
                continue
            have_size, have_crc = crc_of_file(target)
            if (have_size, have_crc) != (size, crc):
                problems.append(f"{rel}: {have_size}B crc {have_crc:08x}, "
                                f"expected {size}B crc {crc:08x}")
            continue
        outcome = write_bytes(target, data, size, crc, rel)
        counts[outcome] = counts.get(outcome, 0) + 1

    if verify_only:
        print(f"verified: {len(items) - len(problems)}/{len(items)} "
              f"byte-identical   problems: {len(problems)}")
        for problem in problems:
            print(f"  FAIL {problem}")
        return 0 if not problems else 1

    os.makedirs(os.path.dirname(MANIFEST), exist_ok=True)
    with open(MANIFEST, "w", encoding="utf-8", newline="\n") as handle:
        handle.write("\t".join(HEADER) + "\n")
        for source, rel, _data, size, crc in items:
            handle.write(f"{source}\t{rel}\t{size}\t{crc:08x}\n")

    print(f"files: {len(items)}   bytes: {sum(i[3] for i in items)/2**20:.2f} MiB")
    print(f"  wrote: {counts.get('wrote', 0)}   kept (already correct): "
          f"{counts.get('kept', 0)}")
    print(f"  manifest: {MANIFEST}")
    return main(["--verify"])


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
