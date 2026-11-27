"""One-screen dashboard of the whole dubbing pipeline (read-only).

    watch -n 15 /data/project/tf2hu/thirdparty/venv/bin/python -m run.tts_status

Sections: pipeline phases, overall quality bar, progress of the three repair sets, per-speaker table,
running jobs / GPU / CPU, current stage.
"""

from __future__ import annotations

import csv
import os
import wave
import re
import subprocess
from datetime import datetime
from pathlib import Path

from common import paths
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


LOGS = ("/tmp/finish_repairs.log", "/tmp/native_f5.log", "/tmp/fix_loop.log", "/tmp/scan_f5.log", "/tmp/tts_all.log")


def all_logs_text() -> str:
    """The runners may be started directly or through run/finish_repairs.sh (which writes its own log)."""
    return "\n".join(Path(p).read_text(errors="replace") for p in LOGS if Path(p).is_file())


def max_round() -> int:
    rounds = re.findall(r"Drama 3 retake round (\d+)", all_logs_text())
    return max((int(r) for r in rounds), default=0)


def running_jobs() -> str:
    names = {"fallback_run": "F5", "run.tts_verify": "Whisper-ellenőrzés", "run.pron_check": "Whisper-osztályozás",
             "audiocpp_cli": "Drama 3", "run.tts_batch": "tts_batch", "pipeline.mastering": "mastering",
             "pipeline.gap_compact": "csendvágás", "run.rvc_step": "RVC-tanítás", "pipeline.rvc_batch": "RVC-konverzió"}
    lines = subprocess.run(["ps", "-eo", "args"], capture_output=True, text=True).stdout.splitlines()
    counts = {label: sum(1 for line in lines if key in line and "ps -eo" not in line and "sh -c" not in line)
              for key, label in names.items()}
    return ", ".join(f"{label} ×{n}" for label, n in counts.items() if n) or "semmi nem fut"


def engine_split() -> tuple[int, int]:
    """(Drama 3 takes, F5 takes) from the sample rate of the final WAVs: Drama 3 writes 44.1 kHz, F5 48 kHz."""
    drama = f5 = 0
    for row in read_rows(paths.STATE / "lines.tsv"):
        if not is_speech_tts(row):
            continue
        target = output_path(row["speaker"], row["path"])
        try:
            with wave.open(str(target), "rb") as handle:
                rate = handle.getframerate()
        except (OSError, wave.Error, EOFError):
            continue
        drama += rate == 44100
        f5 += rate == 48000
    return drama, f5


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
    sets = {"pron": [0, 0], "hidden": [0, 0], "retake": [0, 0], "noise": 0}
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
    f5_text = all_logs_text()
    f5_seeds = re.findall(r"native-reference F5 pass seed (\d+)", f5_text)
    f5_seed = f5_seeds[-1] if f5_seeds else "-"
    f5_finished = "native_f5 done" in f5_text
    mastered, converted, packed = (count_files(paths.MASTERED), count_files(paths.CONVERTED), count_files(paths.PACK))
    jobs = running_jobs()
    f5_running = "F5" in jobs
    drama_running = "Drama 3" in jobs or "tts_batch" in jobs
    master_running = "mastering" in jobs

    def state(done: bool, running: bool) -> str:
        return "kész" if done else ("FUT " if running else "vár ")

    def step(no: int, name: str, status: str, detail: str) -> None:
        print(f" {no} {name:<26}{status}  {detail}")

    print(f"TF2 magyar szinkron · LÁNC{'':<27}{datetime.now().strftime('%H:%M:%S')}")
    step(1, "TTS szintézis", state(total >= synth_total - 1, False), f"{max(synth_done, total)} / {synth_total} klip")
    step(2, "Whisper-kapu", state(bool(per), False), f"{total} klip ellenőrizve")
    step(3, "Csendvágás", state(gap > 0, False), f"{gap} klip")
    step(4, "Hiba-besorolás", state(bool(classes), False), "kiejtés / egyéb / zaj")
    step(5, "F5 javítás (kiejtés)", state(f5_finished, f5_running), f"{f5_seed}. seed")
    step(6, "Drama 3 újrapróba", state(rnd >= 5 and not drama_running, drama_running), f"{rnd} / 5. kör")
    step(7, "Mastering (gyorsítás)", state(mastered >= synth_total - 1, master_running), f"{mastered} klip")
    step(8, "RVC-konverzió", state(False, "RVC-konverzió" in jobs), f"{converted} klip")
    step(9, "Kódolás + telepítés", state(False, False), f"{packed} klip")
    drama, f5 = engine_split()
    print("EREDMÉNY (Whisper-kapu szerint jó klip)")
    print(f" jó {bar(good / max(total, 1), 24)} {100 * good / max(total, 1):.1f} %  {good}/{total} (ebből {sets['noise']} elfogadott zaj)")
    print(f" hang: Drama 3 {drama} ({100 * drama / max(drama + f5, 1):.0f} %)   F5 {f5} ({100 * f5 / max(drama + f5, 1):.0f} %)")
    p, h, r = sets["pron"], sets["hidden"], sets["retake"]
    print("JAVÍTÁS (hány hibás klip lett jó)")
    print(f" kiejtési hiba      -> F5        {p[1]:>5} / {p[0]:<5} {bar(p[1] / max(p[0], 1), 14)}")
    print(f" rejtett torzítás   -> F5        {h[1]:>5} / {h[0]:<5} {bar(h[1] / max(h[0], 1), 14)}")
    print(f" egyéb hiba         -> Drama 3   {r[1]:>5} / {r[0]:<5} {bar(r[1] / max(r[0], 1), 14)}")
    print("BESZÉLŐK: jó %  (még hibás klip)")
    names = sorted(per)
    half = (len(names) + 1) // 2

    def cell(sp: str) -> str:
        n, g, b = per[sp]
        return f"{sp[:13]:<13}{100 * g / max(n, 1):5.1f} % ({b:>3})"

    for i in range(half):
        left = cell(names[i])
        right = cell(names[i + half]) if i + half < len(names) else ""
        print(f" {left}    {right}")
    missing = sum(todo.get(sp, 0) - present.get(sp, 0) for sp in todo)
    if missing:
        print(f" ({missing} klip fájlja most hiányzik: újragenerálás alatt vagy nem renderelhető)")
    gpu = subprocess.run(["nvidia-smi", "--query-gpu=memory.used,memory.total,utilization.gpu",
                          "--format=csv,noheader,nounits"], capture_output=True, text=True).stdout.strip().split(", ")
    gpu_text = f"GPU {int(gpu[0]) / 1024:.1f}/{int(gpu[1]) / 1024:.0f} GB {gpu[2]} %" if len(gpu) == 3 else "GPU ?"
    print(f"FUT: {jobs} | {gpu_text} | CPU {os.getloadavg()[0]:.1f}/{os.cpu_count()}")


if __name__ == "__main__":
    main()
