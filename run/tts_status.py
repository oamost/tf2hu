"""One-screen dashboard of the whole dubbing pipeline (read-only).

    watch -n 15 /data/project/tf2hu/thirdparty/venv/bin/python -m run.tts_status

Sections: pipeline phases, overall quality bar, progress of the three repair sets, per-speaker table,
running jobs / GPU / CPU, current stage.
"""

from __future__ import annotations

import csv
import os
import re
import subprocess
from datetime import datetime
from pathlib import Path

import paths
from run.tts_batch import is_speech_tts, output_path, read_rows
from run.tts_verify import normalise

BAR = 20


def bar(share: float, width: int = BAR) -> str:
    filled = max(0, min(width, round(share * width)))
    return "[" + "#" * filled + "." * (width - filled) + "]"


def read_tsv(path: Path) -> list[dict]:
    if not path.is_file():
        return []
    with path.open(encoding="utf-8", newline="") as fh:
        return list(csv.DictReader(fh, delimiter="\t"))


def count_files(root: Path) -> int:
    total = 0
    if root.is_dir():
        for _dir, _sub, files in os.walk(root):
            if "_takes" in _dir:
                continue
            total += sum(1 for name in files if name.endswith(".wav") or name.endswith(".mp3"))
    return total


def newest_verify() -> dict[str, dict[str, dict]]:
    result: dict[str, dict[str, dict]] = {}
    directory = paths.STATE / "tts_verify"
    for table in sorted(directory.glob("*.tsv")) if directory.is_dir() else []:
        newest: dict[str, dict] = {}
        for row in read_tsv(table):
            newest[row["id"]] = row
        result[table.stem] = newest
    return result


def pron_classes() -> dict[tuple[str, str], str]:
    classes: dict[tuple[str, str], str] = {}
    directory = paths.STATE / "pron_check"
    for table in directory.glob("*.tsv") if directory.is_dir() else []:
        if table.name.endswith(".scan.tsv"):
            continue
        for row in read_tsv(table):
            classes[(table.stem, row["id"])] = row.get("class", "")
    return classes


def id_lists(suffix: str) -> dict[str, set[str]]:
    lists: dict[str, set[str]] = {}
    directory = paths.STATE / "pron_check"
    for file in directory.glob(f"*.{suffix}.txt") if directory.is_dir() else []:
        lists[file.name.split(".")[0]] = set(file.read_text().split())
    return lists


def log_tail(names) -> str:
    candidates = [Path(n) for n in names if Path(n).is_file()]
    for log in sorted(candidates, key=lambda p: p.stat().st_mtime, reverse=True):
        lines = [l for l in log.read_text(errors="replace").splitlines()
                 if l.startswith("[") and "] " in l and "attention" not in l]
        if lines:
            return f"{log.name}: {re.sub(r'T(\d\d:\d\d:\d\d)[+-]\d\d:\d\d', r' \1', lines[-1])[:150]}"
    return "-"


def max_round() -> int:
    log = Path("/tmp/fix_loop.log")
    if not log.is_file():
        return 0
    rounds = re.findall(r"Drama 3 retake round (\d+)", log.read_text(errors="replace"))
    return max((int(r) for r in rounds), default=0)


def running_jobs() -> str:
    names = {"fallback_run": "F5", "run.tts_verify": "Whisper-ellenőrzés", "run.pron_check": "Whisper-osztályozás",
             "audiocpp_cli": "Drama 3", "run.tts_batch": "tts_batch", "pipeline.mastering": "mastering",
             "pipeline.gap_compact": "csendvágás", "run.rvc_step": "RVC-tanítás", "pipeline.rvc_batch": "RVC-konverzió"}
    lines = subprocess.run(["ps", "-eo", "args"], capture_output=True, text=True).stdout.splitlines()
    counts = {label: sum(1 for line in lines if key in line and "ps -eo" not in line and "sh -c" not in line)
              for key, label in names.items()}
    return ", ".join(f"{label} ×{n}" for label, n in counts.items() if n) or "semmi nem fut"


def main() -> None:
    rows = [r for r in read_rows(paths.STATE / "lines.tsv") if is_speech_tts(r)]
    todo: dict[str, int] = {}
    present: dict[str, int] = {}
    for row in rows:
        sp = row["speaker"]
        todo[sp] = todo.get(sp, 0) + 1
        present[sp] = present.get(sp, 0) + output_path(sp, row["path"]).is_file()
    verify = newest_verify()
    classes = pron_classes()
    f5_lists, scan_lists = id_lists("f5"), id_lists("f5scan")

    per: dict[str, tuple[int, int, int]] = {}
    sets = {"pron": [0, 0, 0], "hidden": [0, 0], "retake": [0, 0], "noise": 0}
    for sp, newest in verify.items():
        good = bad = 0
        for line_id, row in newest.items():
            accepted = classes.get((sp, line_id)) == "noise_ok"
            is_good = row.get("verdict") == "ok" or accepted
            good += is_good
            bad += not is_good
            exact = normalise(row.get("hyp_text", "")) == normalise(row.get("ref_text", ""))
            if line_id in f5_lists.get(sp, ()):
                sets["pron"][0] += 1
                sets["pron"][1] += row.get("verdict") == "ok"
                sets["pron"][2] += exact
            if line_id in scan_lists.get(sp, ()):
                sets["hidden"][0] += 1
                sets["hidden"][1] += exact
            if classes.get((sp, line_id)) == "retake_other":
                sets["retake"][0] += 1
                sets["retake"][1] += row.get("verdict") == "ok"
            sets["noise"] += accepted
        per[sp] = (len(newest), good, bad)
    total = sum(v[0] for v in per.values())
    good = sum(v[1] for v in per.values())
    synth_done, synth_total = sum(present.values()), sum(todo.values())
    gap_dir = paths.STATE / "gap_compact"
    gap = sum(len(read_tsv(f)) for f in gap_dir.glob("*.tsv")) if gap_dir.is_dir() else 0
    rnd = max_round()
    f5_log = Path("/tmp/native_f5.log")
    f5_text = f5_log.read_text(errors="replace") if f5_log.is_file() else ""
    f5_seed = (re.findall(r"pass seed (\d+)", f5_text) or ["-"])[-1]
    f5_done = "native_f5 done" in f5_text
    mastered, converted, packed = (count_files(paths.MASTERED), count_files(paths.CONVERTED), count_files(paths.PACK))

    def mark(done: bool, running: bool = False) -> str:
        return "OK" if done else (">>" if running else "..")

    print(f"TF2 magyar szinkron  {datetime.now().strftime('%H:%M:%S')}")
    print(f"{mark(synth_done >= synth_total - 1)} szintezis {synth_done}  {mark(bool(per))} kapu {total}  {mark(gap > 0)} csendvagas {gap}  {mark(bool(classes))} besorolas")
    print(f"{mark(f5_done, bool(f5_text))} F5 (seed {f5_seed})  {mark(rnd >= 5, rnd > 0)} Drama3 ujraproba {rnd}/5  {mark(mastered >= synth_total - 1, mastered > 0)} mastering {mastered}")
    print(f"{mark(False, converted > 0)} RVC {converted}  {mark(False, packed > 0)} kodolas/telepites {packed}")
    print()
    print(f"JO {bar(good / max(total, 1))} {100 * good / max(total, 1):.1f}%  {good}/{total}   hibas {total - good}")
    p, h, r = sets["pron"], sets["hidden"], sets["retake"]
    print(f"kiejtes->F5     atment {p[1]:>4}/{p[0]:<4} {bar(p[1] / max(p[0], 1), 12)}")
    print(f"rejtett->F5     pontos {h[1]:>4}/{h[0]:<4} {bar(h[1] / max(h[0], 1), 12)}")
    print(f"egyeb->Drama3   atment {r[1]:>4}/{r[0]:<4} {bar(r[1] / max(r[0], 1), 12)}   elfogadott zaj: {sets['noise']}")
    print()
    names = sorted(per)
    half = (len(names) + 1) // 2

    def cell(sp: str) -> str:
        n, g, b = per[sp]
        miss = todo.get(sp, n) - present.get(sp, n)
        return f"{sp[:13]:<13}{100 * g / max(n, 1):5.1f}% {b:>4}{'!' if miss else ' '}"

    for i in range(half):
        left = cell(names[i])
        right = cell(names[i + half]) if i + half < len(names) else ""
        print(f"{left}   {right}")
    gpu = subprocess.run(["nvidia-smi", "--query-gpu=memory.used,memory.total,utilization.gpu",
                          "--format=csv,noheader,nounits"], capture_output=True, text=True).stdout.strip().split(", ")
    gpu_text = f"GPU {int(gpu[0]) / 1024:.1f}/{int(gpu[1]) / 1024:.0f}GB {gpu[2]}%" if len(gpu) == 3 else "GPU ?"
    print(f"\nFUT {running_jobs()} | {gpu_text} | CPU {os.getloadavg()[0]:.1f}/{os.cpu_count()}")
    print(f"LEPES {log_tail(('/tmp/native_f5.log', '/tmp/fix_loop.log', '/tmp/scan_f5.log', '/tmp/tts_all.log'))}")


if __name__ == "__main__":
    main()
