"""One-screen status of the Hungarian TTS run (read-only, README III.5).

    watch -n 15 /data/project/tf2hu/thirdparty/venv/bin/python -m run.tts_status

Per speaker: clips done / rows to synthesise (counted from the WAV files on
disk, so it is exact), generated audio vs the original, LONG/SHORT risk counts
from timing_report.tsv, plus the last log line and the GPU state.
"""

from __future__ import annotations

import csv
import re
import subprocess
from collections import defaultdict

import paths
from run.tts_batch import is_speech_tts, output_path, read_rows


def timing_totals() -> dict[str, dict]:
    totals: dict[str, dict] = defaultdict(lambda: {"n": 0, "orig": 0.0, "gen": 0.0, "LONG": 0, "SHORT": 0})
    path = paths.STATE / "timing_report.tsv"
    if not path.is_file():
        return totals
    latest: dict[tuple[str, str], dict] = {}
    with path.open(encoding="utf-8", newline="") as fh:
        for row in csv.DictReader(fh, delimiter="\t"):
            latest[(row["speaker"], row["id"])] = row  # a retake supersedes the old line
    for (speaker, _id), row in latest.items():
        t = totals[speaker]
        t["n"] += 1
        t["orig"] += float(row["original_sec"] or 0)
        t["gen"] += float(row["generated_sec"] or 0)
        if row["risk"] in ("LONG", "SHORT"):
            t[row["risk"]] += 1
    return totals


def last_log_line() -> str:
    try:
        lines = [l for l in paths.LOG.read_text(errors="replace").splitlines() if "[TTS]" in l]
    except OSError:
        return "-"
    return re.sub(r"\s+", " ", lines[-1])[:170] if lines else "-"


def main() -> None:
    rows = [r for r in read_rows(paths.STATE / "lines.tsv") if is_speech_tts(r)]
    todo: dict[str, int] = defaultdict(int)
    done: dict[str, int] = defaultdict(int)
    for row in rows:
        speaker = row["speaker"]
        todo[speaker] += 1
        if output_path(speaker, row["path"]).is_file():
            done[speaker] += 1
    totals = timing_totals()
    print(f'{"speaker":<14}{"done":>11} {"%":>5}  {"gen/orig s":>14}  {"LONG":>5} {"SHORT":>5}')
    all_done = all_todo = 0
    for speaker in sorted(todo):
        t = totals.get(speaker, {"orig": 0.0, "gen": 0.0, "LONG": 0, "SHORT": 0})
        pct = 100 * done[speaker] / todo[speaker]
        print(f'{speaker:<14}{done[speaker]:>5}/{todo[speaker]:<5} {pct:>4.0f}%  '
              f'{t["gen"]:>6.0f}/{t["orig"]:<7.0f}  {t["LONG"]:>5} {t["SHORT"]:>5}')
        all_done += done[speaker]
        all_todo += todo[speaker]
    print(f'{"TOTAL":<14}{all_done:>5}/{all_todo:<5} {100 * all_done / max(all_todo, 1):>4.0f}%')
    print("\nlast:", last_log_line())
    gpu = subprocess.run(["nvidia-smi", "--query-gpu=memory.used,memory.total,utilization.gpu",
                          "--format=csv,noheader"], capture_output=True, text=True).stdout.strip()
    print("GPU: ", gpu)


if __name__ == "__main__":
    main()
