"""Verify the per-speaker translation packages before they leave the repository.

A package is only usable if the translator's returned block can be joined back to
the corpus without ambiguity.  That depends on three things being true of every
package, and this script is what proves them:

1. every packaged line has exactly one id, and no id repeats;
2. the ids in ``lines.md`` are exactly the ids in ``ids.tsv``, in the same order;
3. every id maps to a file that really exists in the installed voice corpus, and
   the package size matches the number of translatable lines for that speaker.

Run: ``thirdparty/venv/bin/python qa/verify_packages.py``
Exit status is non-zero if any check fails.
"""

from __future__ import annotations

import collections
import os
import re
import sys

PACKAGES = "bin/staging/packages"
LINES = "bin/staging/lines.tsv"
VO_VPK = ("/private/SteamLibrary/steamapps/common/Team Fortress 2/tf/"
          "tf2_sound_vo_english_dir.vpk")

_ROW = re.compile(r"^([A-Z]+-\d{4}) \| ", re.M)


def load_lines() -> list[dict]:
    with open(LINES, encoding="utf-8") as handle:
        header = handle.readline().rstrip("\n").split("\t")
        return [dict(zip(header, line.rstrip("\n").split("\t")))
                for line in handle]


def installed() -> set[str]:
    import srctools.vpk

    with srctools.vpk.VPK(VO_VPK) as vpk:
        return {
            re.search(r'"([^"]+)"', str(entry)).group(1)[len("sound/vo/"):]
            for entry in vpk
        }


def main() -> int:
    rows = load_lines()
    present = installed()
    from pipeline import drama3_tags
    expected = collections.Counter(
        row["speaker"] for row in rows if row["verdict"] in ("translate", "check")
    )
    expected_paths: dict[str, collections.Counter[str]] = collections.defaultdict(
        collections.Counter)
    for row in rows:
        if row["verdict"] in ("translate", "check"):
            expected_paths[row["speaker"]][row["id"]] += 1
    carried = collections.Counter(
        row["speaker"] for row in rows if row["verdict"] == "carry"
    )

    failures: list[str] = []
    for defect in drama3_tags.example_defects():
        failures.append(f"tag vocabulary: {defect}")
    seen_ids: dict[str, str] = {}
    total_lines = 0

    speakers = sorted(os.listdir(PACKAGES))
    available = {speaker for speaker in speakers
                 if os.path.isdir(os.path.join(PACKAGES, speaker))}
    for speaker in sorted(expected.keys() - available):
        failures.append(f"{speaker}: missing package directory")

    for speaker in speakers:
        directory = os.path.join(PACKAGES, speaker)
        if not os.path.isdir(directory):
            continue
        for name in ("prompt.md", "lines.md", "ids.tsv"):
            if not os.path.exists(os.path.join(directory, name)):
                failures.append(f"{speaker}: missing {name}")
        if failures and failures[-1].startswith(f"{speaker}: missing"):
            continue

        with open(os.path.join(directory, "lines.md"), encoding="utf-8") as handle:
            body = handle.read()
        with open(os.path.join(directory, "ids.tsv"), encoding="utf-8") as handle:
            index = [line.rstrip("\n").split("\t")
                     for line in handle if line.strip() and not line.startswith("id\t")]

        table_ids = _ROW.findall(body)
        index_ids = [row[0] for row in index]
        total_lines += len(table_ids)

        if table_ids != index_ids:
            failures.append(f"{speaker}: lines.md ids do not match ids.tsv")

        duplicates = [i for i, n in collections.Counter(table_ids).items() if n > 1]
        if duplicates:
            failures.append(f"{speaker}: duplicate ids {duplicates[:5]}")

        for line_id in table_ids:
            if line_id in seen_ids:
                failures.append(
                    f"{speaker}: id {line_id} already used by {seen_ids[line_id]}")
            seen_ids[line_id] = speaker

        for line_id, path in index:
            if path not in present:
                failures.append(f"{speaker}: {line_id} -> missing file {path}")

        actual_paths = collections.Counter(path for _, path in index)
        missing_paths = expected_paths[speaker] - actual_paths
        unexpected_paths = actual_paths - expected_paths[speaker]
        if missing_paths or unexpected_paths:
            failures.append(
                f"{speaker}: index paths differ from translatable/check lines; "
                f"missing {dict(missing_paths)} unexpected {dict(unexpected_paths)}")

        if len(table_ids) != expected[speaker]:
            failures.append(
                f"{speaker}: {len(table_ids)} rows, expected {expected[speaker]}")

        # The rendered table must still be parseable as six pipe-separated
        # fields; a stray pipe in a transcript would break the join.
        block = body.split("## 6. Lines", 1)[-1]
        data = [line for line in block.splitlines()
                if _ROW.match(line)]
        for line in data:
            if line.count("|") != 5:
                failures.append(f"{speaker}: malformed row {line[:60]}")
                break

        print(f"{speaker:16s} {len(table_ids):5d} rows  {len(index):5d} ids  "
              f"carried {carried[speaker]:3d}  ok")

    print(f"\npackages: {len({v for v in seen_ids.values()})}  "
          f"lines: {total_lines}  ids: {len(seen_ids)}")
    for failure in failures:
        print(f"FAIL {failure}")
    print("PASS" if not failures else f"{len(failures)} failure(s)")
    return 0 if not failures else 1


if __name__ == "__main__":
    sys.exit(main())
