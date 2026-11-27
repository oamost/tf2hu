"""Live view of the RVC conversion stage (read-only).

    watch -n 10 /data/project/tf2hu/thirdparty/venv/bin/python -m run.to_rvc_status

Per speaker: sweep / conversion done flags, converted clips of the total (speech/tts + nonspeech/rvc_only rows of
state/lines.tsv), a progress bar; then the chain steps, the running processes' GPU use and the last log lines.
"""

from __future__ import annotations

import csv
import subprocess

from common import paths
from run.tts_batch import read_rows

SPEAKERS = "heavy scout soldier merasmus administrator demoman sniper spy engineer medic pauling wheatley blutarch redmond bombinomicon pyro mann_brothers".split()


def count_rows(path) -> int:
    if not path.is_file():
        return 0
    with path.open(encoding="utf-8", newline="") as fh:
        return max(sum(1 for _ in fh) - 1, 0)


def running() -> dict[tuple[str, str], int]:
    """(``sweep`` | ``batch``, speaker) -> pid of a live pipeline.rvc_sweep / pipeline.rvc_batch process."""
    out = subprocess.run(["pgrep", "-af", "pipeline[.]rvc_"], capture_output=True, text=True, check=False).stdout
    found = {}
    for line in out.splitlines():
        words = line.split()
        if "timeout" in words[1:3] or "zsh" in line or "--speaker" not in words:
            continue
        kind = "sweep" if "pipeline.rvc_sweep" in line else "batch" if "pipeline.rvc_batch" in line else None
        if kind:
            found[(kind, words[words.index("--speaker") + 1])] = int(words[0])
    return found


def sweep_points(speaker: str) -> int:
    """Grid points finished in the CURRENT sweep of the speaker (from the chain log)."""
    try:
        lines = open("/tmp/to_rvc.log", encoding="utf-8", errors="replace").read().splitlines()
    except OSError:
        return 0
    start = max((i for i, ln in enumerate(lines) if ln.startswith(f"speaker={speaker} candidates=")), default=-1)
    return sum(1 for ln in lines[start + 1:] if ln.startswith("point ")) if start >= 0 else 0


def main() -> int:
    mk = paths.STATE / "to_rvc"
    totals: dict[str, int] = {}
    for row in read_rows(paths.STATE / "lines.tsv"):
        if row["speaker"] in SPEAKERS and row.get("rule") in ("tts", "rvc_only"):
            totals[row["speaker"]] = totals.get(row["speaker"], 0) + 1
    done_all = 0
    live = running()
    print(f"{'speaker':<14}{'sweep':<11}{'batch':<9}{'converted':>14}  progress")
    for s in SPEAKERS:
        sweep = "ok" if (mk / f"sweep_{s}.done").exists() else "-"
        batch = "ok" if (mk / f"batch_{s}.done").exists() else "-"
        if ("sweep", s) in live:
            sweep = f"RUN {sweep_points(s)}/8"
        if ("batch", s) in live:
            batch = "RUN"
        n = count_rows(paths.STATE / "rvc_batch" / f"{s}.tsv")
        total = totals.get(s) or max(n, 1)
        frac = min(n / total, 1.0)
        done_all += n
        bar = "#" * int(frac * 24) + "." * (24 - int(frac * 24))
        mark = " <== FUT" if ("sweep", s) in live or ("batch", s) in live else ""
        print(f"{s:<14}{sweep:<11}{batch:<9}{n:>6}/{total:<7}  [{bar}] {frac * 100:5.1f}%{mark}")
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
