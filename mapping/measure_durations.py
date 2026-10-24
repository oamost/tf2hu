"""Measure the duration of every installed voice line.

Duration is the timing budget a translation must fit.  It is measured from the
game's own audio once and reused, because re-measuring 12,728 files on every
build is pointless work.

Output: ``bin/staging/line_durations.tsv`` with ``path  duration_s`` columns.
"""

from __future__ import annotations

import os
import re
import subprocess

import srctools.vpk

from mapping.text_sources import VO_VPK, VO_PREFIX

OUT = "bin/staging/line_durations.tsv"
SCRATCH = "thirdparty/tmp/duration_probe.bin"


def measure() -> int:
    os.makedirs(os.path.dirname(SCRATCH), exist_ok=True)
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    rows = 0
    with srctools.vpk.VPK(VO_VPK) as vpk, open(OUT, "w", encoding="utf-8") as out:
        out.write("path\tduration_s\tbytes\n")
        for entry in vpk:
            path = re.search(r'"([^"]+)"', str(entry)).group(1)[len(VO_PREFIX):]
            data = bytes(entry.read())
            with open(SCRATCH, "wb") as handle:
                handle.write(data)
            probe = subprocess.run(
                ["ffprobe", "-v", "quiet", "-show_entries", "format=duration",
                 "-of", "csv=p=0", SCRATCH],
                capture_output=True, text=True, check=False,
            )
            try:
                seconds = float(probe.stdout.strip())
            except ValueError:
                seconds = -1.0
            out.write(f"{path}\t{seconds:.4f}\t{len(data)}\n")
            rows += 1
    if os.path.exists(SCRATCH):
        os.remove(SCRATCH)
    return rows


def load() -> dict[str, float]:
    """Return ``path -> seconds`` from an existing measurement."""
    durations: dict[str, float] = {}
    with open(OUT, encoding="utf-8") as handle:
        next(handle)
        for line in handle:
            path, seconds, _ = line.rstrip("\n").split("\t")
            value = float(seconds)
            if value > 0:
                durations[path] = value
    return durations


if __name__ == "__main__":
    count = measure()
    print(f"measured {count} lines -> {OUT}")
