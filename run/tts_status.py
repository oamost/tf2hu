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
from pathlib import Path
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


def verify_counts() -> dict[str, dict]:
    """Newest verdict per id from state/tts_verify/<speaker>.tsv (Whisper gate)."""
    counts: dict[str, dict] = {}
    directory = paths.STATE / "tts_verify"
    if not directory.is_dir():
        return counts
    for table in sorted(directory.glob("*.tsv")):
        latest: dict[str, dict] = {}
        with table.open(encoding="utf-8", newline="") as fh:
            for row in csv.DictReader(fh, delimiter="\t"):
                latest[row["id"]] = row
        c = {"ok": 0, "bad": 0, "attempt": 0, "wer": 0.0}
        values = []
        for row in latest.values():
            values.append(float(row.get("wer") or 0))
            c["ok" if row.get("verdict") == "ok" else "bad"] += 1
            c["attempt"] = max(c["attempt"], int(row.get("attempt") or 0))
        values.sort()
        c["wer"] = values[len(values) // 2] if values else 0.0  # median: a Whisper loop gives outliers > 10
        counts[table.stem] = c
    return counts


def effective_good() -> str:
    """Gate-ok clips plus the failures the Hungarian ASR accepted (noise), over all clips."""
    noise = set()
    directory = paths.STATE / "pron_check"
    for table in directory.glob("*.tsv") if directory.is_dir() else []:
        if table.name.endswith(".scan.tsv"):
            continue
        with table.open(encoding="utf-8", newline="") as fh:
            for row in csv.DictReader(fh, delimiter="\t"):
                if row.get("class") == "noise_ok":
                    noise.add((table.stem, row["id"]))
    good = total = 0
    for table in (paths.STATE / "tts_verify").glob("*.tsv"):
        newest: dict[str, dict] = {}
        with table.open(encoding="utf-8", newline="") as fh:
            for row in csv.DictReader(fh, delimiter="\t"):
                newest[row["id"]] = row
        for line_id, row in newest.items():
            total += 1
            good += row.get("verdict") == "ok" or (table.stem, line_id) in noise
    return f"{good}/{total} ({100 * good / max(total, 1):.1f}%)"


def running_jobs() -> str:
    names = {"fallback_run": "F5", "run.tts_verify": "Whisper-verify", "run.pron_check": "Whisper-pron",
             "audiocpp_cli": "Drama3", "run.tts_batch": "tts_batch", "pipeline.mastering": "mastering",
             "pipeline.gap_compact": "gap_compact", "run.rvc_step": "RVC"}
    out = subprocess.run(["ps", "-eo", "args"], capture_output=True, text=True).stdout.splitlines()
    counts = {label: sum(1 for line in out if key in line and "ps -eo" not in line and "sh -c" not in line)
              for key, label in names.items()}
    return ", ".join(f"{label} x{n}" for label, n in counts.items() if n) or "-"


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
    verify = verify_counts()
    print(f'{"speaker":<14}{"done":>11} {"%":>5}  {"gen/orig s":>14}  {"LONG":>5} {"SHORT":>5}'
          f'  {"verified":>9} {"ok":>5} {"bad":>5} {"wer":>5}')
    all_done = all_todo = all_ok = all_bad = 0
    for speaker in sorted(todo):
        t = totals.get(speaker, {"orig": 0.0, "gen": 0.0, "LONG": 0, "SHORT": 0})
        pct = 100 * done[speaker] / todo[speaker]
        print(f'{speaker:<14}{done[speaker]:>5}/{todo[speaker]:<5} {pct:>4.0f}%  '
              f'{t["gen"]:>6.0f}/{t["orig"]:<7.0f}  {t["LONG"]:>5} {t["SHORT"]:>5}', end="")
        v = verify.get(speaker)
        print(f'  {v["ok"] + v["bad"]:>9} {v["ok"]:>5} {v["bad"]:>5} {v["wer"]:>5.2f}' if v else "          -     -     -     -")
        all_done += done[speaker]
        if v:
            all_ok += v["ok"]
            all_bad += v["bad"]
        all_todo += todo[speaker]
    print(f'{"TOTAL":<14}{all_done:>5}/{all_todo:<5} {100 * all_done / max(all_todo, 1):>4.0f}%'
          f'{"":>44}{all_ok + all_bad:>9} {all_ok:>5} {all_bad:>5}')
    print(f"\neffective good: {effective_good()}")
    print("running:", running_jobs())
    print("last:", last_log_line())
    stage = "-"
    candidates = [Path(p) for p in ("/tmp/native_f5.log", "/tmp/fix_loop.log", "/tmp/scan_f5.log", "/tmp/tts_all.log")
                  if Path(p).is_file()]
    for log in sorted(candidates, key=lambda p: p.stat().st_mtime, reverse=True):
        lines = [l for l in log.read_text(errors="replace").splitlines()
                 if l.startswith("[") and "] " in l and "attention" not in l]
        if lines:
            stage = f"{log.name}: {lines[-1]}"
            break
    print("stage:", stage[:150])
    gpu = subprocess.run(["nvidia-smi", "--query-gpu=memory.used,memory.total,utilization.gpu",
                          "--format=csv,noheader"], capture_output=True, text=True).stdout.strip()
    print("GPU: ", gpu)


if __name__ == "__main__":
    main()
