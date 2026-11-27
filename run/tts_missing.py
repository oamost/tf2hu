"""List the ids of speech/tts rows that have no WAV yet (one id per line).

    python -m run.tts_missing --speaker heavy --out /tmp/missing_heavy.txt

Used by run/tts_all.sh: a line the engine could not render with its first seed is retried
with ``run.tts_batch --only-ids FILE --attempt K`` (a different seed), which the verifier
cannot do because it only looks at clips that exist.  Prints the count.
"""

from __future__ import annotations

import argparse
from pathlib import Path

from common import paths
from run.tts_batch import is_speech_tts, output_path, read_rows


def missing_ids(speaker: str, lines: Path | None = None) -> list[str]:
    rows = read_rows(lines or paths.STATE / "lines.tsv")
    return [r["id"] for r in rows
            if r["speaker"] == speaker and is_speech_tts(r)
            and not output_path(speaker, r["path"]).is_file()]


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--speaker", required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--lines", type=Path, default=None)
    args = parser.parse_args(argv)
    ids = missing_ids(args.speaker, args.lines)
    args.out.write_text("".join(i + "\n" for i in ids), encoding="utf-8")
    print(len(ids))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
