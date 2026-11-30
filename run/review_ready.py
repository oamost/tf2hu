"""Per-speaker readiness for the review v2 dashboard (``state/review/ready.json``).

A speaker is ready when its audio will not change any more before the owner listens:

* every converted clip has its voice-isolator output (``final/<speaker>``);
* its pitch matches the original (``state/review/pitch_offsets.json``, |offset| <= ``PITCH_OK`` semitones);
* no clip still has an F5 take (F5 is abolished; counted from the dashboard catalog, ``--f5-from`` URL);
* the newest preview pack was built from the isolator output (``out/preview/src_current`` -> a src built from final/,
  marked by ``out/preview/src_current/FROM_FINAL``).

    python -m run.review_ready [--f5-from http://127.0.0.1:8765/api/clips]
"""
from __future__ import annotations

import argparse
import collections
import json
import os
import tempfile
import urllib.request
from pathlib import Path

from common import paths
from run.tts_batch import read_rows, relative_clip

PITCH_OK = 1.5


def readiness(state: Path, data: Path, f5: dict[str, int]) -> dict[str, dict]:
    offsets = json.loads((state / "review" / "pitch_offsets.json").read_text(encoding="utf-8")) \
        if (state / "review" / "pitch_offsets.json").is_file() else {}
    need, have = collections.Counter(), collections.Counter()
    for row in read_rows(state / "lines.tsv"):
        if row.get("rule") not in ("tts", "rvc_only"):
            continue
        rel = relative_clip(row["path"]) + ".wav"
        if (data / "converted" / row["speaker"] / rel).is_file():
            need[row["speaker"]] += 1
            have[row["speaker"]] += (data / "final" / row["speaker"] / rel).is_file()
    from_final = (data / "out" / "preview" / "src_current" / "FROM_FINAL").is_file()
    out = {}
    for speaker in sorted(need):
        reasons = []
        if have[speaker] < need[speaker]:
            reasons.append(f"izolátor: {have[speaker]}/{need[speaker]}")
        off = offsets.get(speaker)
        if off is None or abs(float(off)) > PITCH_OK:
            reasons.append("hangmagasság-javítás" + (f" ({float(off):+.1f} félhang)" if off is not None else ""))
        if f5.get(speaker):
            reasons.append(f"F5 → Drama 3 csere: {f5[speaker]} klip")
        if not from_final:
            reasons.append("a preview pakk még nem az izolátor utáni hangból készült")
        out[speaker] = {"ready": not reasons, "reason": "; ".join(reasons) or "kész"}
    return out


def f5_counts(url: str | None) -> dict[str, int]:
    if not url:
        return {}
    try:
        with urllib.request.urlopen(url, timeout=30) as response:
            clips = json.load(response)
    except OSError:
        return {}
    return dict(collections.Counter(c["speaker"] for c in clips if c.get("engine") == "f5" and c.get("rule") == "tts"))


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--f5-from", default="http://127.0.0.1:8765/api/clips")
    args = parser.parse_args(argv)
    result = readiness(Path(paths.STATE), Path(paths.DATA), f5_counts(args.f5_from))
    target = Path(paths.STATE) / "review" / "ready.json"
    handle, name = tempfile.mkstemp(dir=target.parent, suffix=".tmp")
    with os.fdopen(handle, "w", encoding="utf-8") as stream:
        json.dump(result, stream, ensure_ascii=False, indent=1)
    os.replace(name, target)
    for speaker, item in result.items():
        print(f"{speaker:14s} {'KÉSZ' if item['ready'] else 'készül'}  {item['reason']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
