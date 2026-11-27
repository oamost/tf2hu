"""Live view of the RVC conversion stage (read-only).

    watch -n 10 /data/project/tf2hu/thirdparty/venv/bin/python -m run.to_rvc_status

Per speaker: sweep / conversion done flags, converted clips of the total (speech/tts + nonspeech/rvc_only rows of
state/lines.tsv), a progress bar; then the chain steps, the running processes' GPU use and the last log lines.
"""

from __future__ import annotations

import csv
import subprocess

import paths
from run.tts_batch import read_rows

SPEAKERS = "heavy scout soldier merasmus administrator demoman sniper spy engineer medic pauling wheatley blutarch redmond bombinomicon pyro mann_brothers".split()


def count_rows(path) -> int:
    if not path.is_file():
        return 0
    with path.open(encoding="utf-8", newline="") as fh:
        return max(sum(1 for _ in fh) - 1, 0)


def main() -> int:
    mk = paths.STATE / "to_rvc"
    totals: dict[str, int] = {}
    for row in read_rows(paths.STATE / "lines.tsv"):
        if row["speaker"] in SPEAKERS and row.get("rule") in ("tts", "rvc_only"):
            totals[row["speaker"]] = totals.get(row["speaker"], 0) + 1
    done_all = 0
    print(f"{'speaker':<14}{'sweep':<7}{'batch':<7}{'converted':>14}  progress")
    for s in SPEAKERS:
        sweep = "ok" if (mk / f"sweep_{s}.done").exists() else "-"
        batch = "ok" if (mk / f"batch_{s}.done").exists() else "-"
        n = count_rows(paths.STATE / "rvc_batch" / f"{s}.tsv")
        total = totals.get(s) or max(n, 1)
        frac = min(n / total, 1.0)
        done_all += n
        bar = "#" * int(frac * 24) + "." * (24 - int(frac * 24))
        mark = " <== running" if batch == "-" and sweep == "ok" and n > 0 else ""
        print(f"{s:<14}{sweep:<7}{batch:<7}{n:>6}/{total:<7}  [{bar}] {frac * 100:5.1f}%{mark}")
    print(f"\nconverted clips total: {done_all}")
    steps = sorted(p.stem for p in mk.glob("*.done") if "_" not in p.stem) if mk.is_dir() else []
    failed = sorted(p.name for p in mk.glob("*.failed")) if mk.is_dir() else []
    print(f"steps done: {' '.join(steps) or '-'}   failed: {' '.join(failed) or 'none'}   FINISHED: {'yes' if (mk / 'FINISHED').exists() else 'no'}")
    gpu = subprocess.run(["nvidia-smi", "--query-gpu=memory.used,utilization.gpu", "--format=csv,noheader"],
                         capture_output=True, text=True, check=False).stdout.strip()
    print(f"GPU: {gpu}")
    try:
        tail = subprocess.run(["tail", "-n", "6", "/tmp/to_rvc.log"], capture_output=True, text=True, check=False).stdout
        print("\n--- /tmp/to_rvc.log ---")
        print("\n".join(line[:150] for line in tail.splitlines()))
    except OSError:
        pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
