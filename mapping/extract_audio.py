"""Extract the game's voice audio into ``input/`` byte-for-byte.

``input/`` is the pristine half of the dataflow: exactly what the game ships,
with nothing invented and nothing renamed, so that ``output/`` can mirror it and
the result stays installable.  This script is therefore deliberately boring - it
copies, it records the CRC the VPK already publishes, and it refuses to guess.

Three properties matter and are each checked rather than assumed:

* **Byte fidelity.**  Source Valve Pak entries carry a CRC32.  Every written file
  is re-read and hashed, and extraction fails loudly on a mismatch.  A truncated
  or subtly corrupted voice line would otherwise surface much later, as a
  mysterious QA failure in the dub.
* **Idempotency.**  A second run must not rewrite 12,728 files that are already
  correct.  An existing file whose size and CRC already match is left untouched,
  so the mtime of a good file is evidence of when it was first extracted.
* **Traceability.**  ``mapping/manifest_audio.tsv`` records path, size and CRC
  for every entry, ordered by path, with no timestamps: it is the base for
  round-trip proof (re-extract and diff) and it is committed, because it is the
  only durable record of what extraction actually produced.

Usage::

    mapping/extract_audio.py            # extract what is missing or wrong
    mapping/extract_audio.py --verify   # check input/ against the VPK, write nothing
"""

from __future__ import annotations

import os
import sys
import zlib

import srctools.vpk

TF_DIR = "/private/SteamLibrary/steamapps/common/Team Fortress 2/tf"
VO_VPK = os.path.join(TF_DIR, "tf2_sound_vo_english_dir.vpk")
INPUT = "input"
MANIFEST = "mapping/manifest_audio.tsv"
HEADER = ("path", "bytes", "crc32")


def entries() -> list:
    """Every voice file in the VPK, ordered by path."""
    with srctools.vpk.VPK(VO_VPK) as vpk:
        return sorted(vpk, key=lambda entry: entry.name)


def crc_of_file(path: str) -> tuple[int, int]:
    """Return (size, crc32) of a file on disk."""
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


def extract(entry, target: str) -> str:
    """Write one entry; return what happened, for the summary."""
    size, crc = entry.size, entry.crc & 0xFFFFFFFF
    if os.path.exists(target):
        have_size, have_crc = crc_of_file(target)
        if have_size == size and have_crc == crc:
            return "kept"
    os.makedirs(os.path.dirname(target), exist_ok=True)
    partial = target + ".partial"
    with open(partial, "wb") as handle:
        handle.write(bytes(entry.read()))
    wrote_size, wrote_crc = crc_of_file(partial)
    if (wrote_size, wrote_crc) != (size, crc):
        os.remove(partial)
        raise SystemExit(
            f"FAIL {entry.name}: wrote {wrote_size} bytes crc {wrote_crc:08x}, "
            f"VPK says {size} bytes crc {crc:08x}")
    os.replace(partial, target)
    return "wrote"


def verify(items) -> int:
    """Check every extracted file against the VPK, without writing anything."""
    failures: list[str] = []
    missing = 0
    for entry in items:
        target = os.path.join(INPUT, entry.name)
        if not os.path.exists(target):
            missing += 1
            continue
        size, crc = crc_of_file(target)
        if size != entry.size:
            failures.append(f"{entry.name}: {size} bytes, expected {entry.size}")
        elif crc != entry.crc & 0xFFFFFFFF:
            failures.append(f"{entry.name}: crc {crc:08x}, "
                            f"expected {entry.crc & 0xFFFFFFFF:08x}")
    print(f"verified: {len(items) - missing - len(failures)}/{len(items)} "
          f"byte-identical   missing: {missing}   mismatched: {len(failures)}")
    for failure in failures[:20]:
        print(f"  FAIL {failure}")
    if len(failures) > 20:
        print(f"  ... {len(failures) - 20} more")
    return 0 if not (failures or missing) else 1


def main(argv: list[str]) -> int:
    items = entries()
    if "--verify" in argv:
        return verify(items)

    counts: dict[str, int] = {}
    for entry in items:
        outcome = extract(entry, os.path.join(INPUT, entry.name))
        counts[outcome] = counts.get(outcome, 0) + 1

    os.makedirs(os.path.dirname(MANIFEST), exist_ok=True)
    with open(MANIFEST, "w", encoding="utf-8", newline="\n") as handle:
        handle.write("\t".join(HEADER) + "\n")
        for entry in items:
            handle.write(f"{entry.name}\t{entry.size}\t"
                         f"{entry.crc & 0xFFFFFFFF:08x}\n")

    print(f"entries: {len(items)}")
    print(f"  wrote: {counts.get('wrote', 0)}   kept (already correct): "
          f"{counts.get('kept', 0)}")
    print(f"  manifest: {MANIFEST}")
    return verify(items)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
