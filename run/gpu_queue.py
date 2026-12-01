"""Control of the review-v2 GPU queue (``run/gpu_queue.sh``): status, safe pause, resume, frozen clip lists, verify.

    ./gpu.sh status | pause | resume            (wrappers of the commands below)
    python -m run.gpu_queue status [--write]    state, current step, health (ok / paused / finished / failed / stalled / dead)
    python -m run.gpu_queue pause               stop every GPU job of the queue cleanly and repair what a kill can leave
    python -m run.gpu_queue resume              start (or continue) the queue, detached
    python -m run.gpu_queue ids round2|extra    write the frozen clip lists (only when none exist yet)
    python -m run.gpu_queue verify              final check: mastered take + A/B/C for every clip, pitch within 1.5 st

Pause = ``state/gpu_queue/PAUSED`` + SIGTERM to the queue's process group (it runs in its own session), SIGKILL after
60 s, and every remaining process of ours on the GPU; during RVC training it first waits until no checkpoint is being
written.  Then ``run.restore_missing --all`` puts back any take a killed Drama 3 retake had set aside, and the newest
training checkpoints are test-loaded.  Resume reruns the interrupted step from its own resume point.
"""
from __future__ import annotations

import argparse
import collections
import glob
import json
import os
import signal
import sqlite3
import subprocess
import sys
import time
from pathlib import Path

from common import paths

Q = paths.STATE / "gpu_queue"
ROOT = Path(__file__).resolve().parents[1]
LOG = Path("/tmp/gpu_queue.log")
STALL_MIN = 75
ACTIVITY_DIRS = ("tts", "converted", "final", "review_candidates", "out/preview", "thirdparty/rvc/logs", "state", "tmp")
LOGS = ("/tmp/gpu_queue.log", "/tmp/bulk_regen.log", "/tmp/bulk_regen2.log", "/tmp/extra_variants.log", "/tmp/rvc_train_v2.log",
        "/tmp/pitch_tune.log", "/tmp/reconvert.log", "/tmp/reconvert_candidates.log", "/tmp/master.log", "/tmp/measure.log")


def _read(p: Path, default: str = "") -> str:
    try:
        return p.read_text(encoding="utf-8").strip()
    except OSError:
        return default


def queue_pid() -> int | None:
    try:
        pid = int(_read(Q / "queue.pid", "0"))
    except ValueError:
        return None
    try:
        cmd = Path(f"/proc/{pid}/cmdline").read_bytes().decode(errors="replace")
    except OSError:
        return None
    return pid if "gpu_queue.sh" in cmd else None


def group_pids(pgid: int) -> list[int]:
    out = []
    for d in Path("/proc").iterdir():
        if d.name.isdigit():
            try:
                if os.getpgid(int(d.name)) == pgid:
                    out.append(int(d.name))
            except OSError:
                pass
    return out


def our_gpu_pids() -> list[int]:
    """GPU compute processes that belong to this project (thirdparty envs / repo), never anything else."""
    try:
        res = subprocess.run(["nvidia-smi", "--query-compute-apps=pid", "--format=csv,noheader"], capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.TimeoutExpired):
        return []
    pids = []
    for line in res.stdout.split():
        try:
            pid = int(line)
            cmd = Path(f"/proc/{pid}/cmdline").read_bytes().decode(errors="replace")
        except (ValueError, OSError):
            continue
        if "/data/project/tf2hu/" in cmd or "/project/tf2hu" in cmd:
            pids.append(pid)
    return pids


MIN_FREE_MIB = 21500


def gpu_free_mib() -> tuple[int | None, list[str]]:
    """Free VRAM (MiB) and the compute processes holding it (name, MiB)."""
    try:
        free = int(subprocess.run(["nvidia-smi", "--query-gpu=memory.free", "--format=csv,noheader,nounits"],
                                  capture_output=True, text=True, timeout=30).stdout.split()[0])
        apps = subprocess.run(["nvidia-smi", "--query-compute-apps=process_name,used_memory", "--format=csv,noheader"],
                              capture_output=True, text=True, timeout=30).stdout.strip().split("\n")
    except (OSError, subprocess.TimeoutExpired, ValueError, IndexError):
        return None, []
    return free, [a.strip() for a in apps if a.strip()]


def last_activity_min() -> float:
    newest = max([Path(p).stat().st_mtime for p in LOGS if Path(p).is_file()] + [0.0])
    age = (time.time() - newest) / 60
    if age < STALL_MIN:
        return age
    for d in ACTIVITY_DIRS:   # files written by the jobs themselves (Drama 3 batches, RVC checkpoints, ...)
        res = subprocess.run(["find", str(paths.DATA / d), "-newermt", f"-{STALL_MIN} minutes", "-type", "f", "-print", "-quit"],
                             capture_output=True, text=True)
        if res.stdout.strip():
            return 0.0
    return age


def status() -> dict:
    cur = _read(Q / "current")
    try:
        since = int(_read(Q / "current.since", "0"))
    except ValueError:
        since = 0
    pid = queue_pid()
    st = {"time": time.strftime("%F %T"), "step": cur, "step_minutes": round((time.time() - since) / 60) if since else None,
          "running": bool(pid), "pid": pid, "paused": (Q / "PAUSED").exists(), "failed": _read(Q / "FAILED") or None,
          "finished": (Q / "ALL_DONE").exists(),
          "done_steps": sorted(p.stem for p in Q.glob("*.done"))}
    if st["finished"]:
        health, msg = "finished", "minden lépés kész"
    elif st["paused"]:
        health, msg = ("pausing", "szüneteltetés folyamatban") if pid else ("paused", "szünetel: ./gpu.sh resume")
    elif st["failed"]:
        health, msg = "failed", f"hiba: {st['failed']} (log: {LOG})"
    elif not pid:
        health, msg = "dead", "a sor nem fut, pedig nincs szüneteltetve és nincs kész"
    elif cur == "wait_review":
        health, msg = "ok", "vár a teljes tag-átnézésre"
    else:
        idle = last_activity_min()
        st["idle_minutes"] = round(idle)
        health, msg = ("stalled", f"{round(idle)} perce nincs előrehaladás ({cur})") if idle >= STALL_MIN else ("ok", f"fut: {cur}")
    st["health"], st["message"] = health, msg
    return st


def write_status() -> dict:
    st = status()
    Q.mkdir(parents=True, exist_ok=True)
    tmp = Q / "status.json.tmp"
    tmp.write_text(json.dumps(st, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, Q / "status.json")
    return st


def _checkpoints_quiet(seconds: int = 20, limit: int = 240) -> None:
    """During RVC training: wait until no G_/D_ checkpoint was written in the last ``seconds`` (never kill mid-save)."""
    end = time.time() + limit
    while time.time() < end:
        files = glob.glob(str(paths.THIRDPARTY / "rvc" / "logs" / "tf2hu_*_*" / "[GD]_*.pth"))
        if not files or time.time() - max(os.path.getmtime(f) for f in files) > seconds:
            return
        time.sleep(3)


def check_checkpoints() -> list[str]:
    """Test-load the newest G/D checkpoint of every human/robot experiment (CPU, rvc_env); report broken ones."""
    code = ("import sys, torch\nbad=[]\nfor f in sys.argv[1:]:\n    try: torch.load(f, map_location='cpu', weights_only=False)\n"
            "    except Exception as e: bad.append(f)\nprint('\\n'.join(bad))")
    files = []
    for exp in glob.glob(str(paths.THIRDPARTY / "rvc" / "logs" / "tf2hu_*_human")) + glob.glob(str(paths.THIRDPARTY / "rvc" / "logs" / "tf2hu_*_robot")):
        for kind in "GD":
            cands = sorted(glob.glob(f"{exp}/{kind}_*.pth"), key=os.path.getmtime)
            if cands:
                files.append(cands[-1])
    if not files:
        return []
    res = subprocess.run([str(paths.THIRDPARTY / "rvc_env" / "bin" / "python"), "-c", code, *files], capture_output=True, text=True,
                         env=dict(os.environ, CUDA_VISIBLE_DEVICES=""))
    return [line for line in res.stdout.split("\n") if line.strip()]


def pause() -> int:
    Q.mkdir(parents=True, exist_ok=True)
    (Q / "PAUSED").write_text(time.strftime("%F %T") + "\n")
    pid = queue_pid()
    if pid:
        if _read(Q / "current") == "train":
            print("RVC tanítás: megvárom, amíg nem íródik checkpoint ...", flush=True)
            _checkpoints_quiet()
        pgid = os.getpgid(pid)
        os.killpg(pgid, signal.SIGTERM)
        for _ in range(60):
            if not group_pids(pgid):
                break
            time.sleep(1)
        for p in group_pids(pgid):
            try:
                os.kill(p, signal.SIGKILL)
            except OSError:
                pass
        time.sleep(2)
    for p in our_gpu_pids():   # anything of ours left on the GPU (e.g. a re-parented child)
        try:
            os.kill(p, signal.SIGKILL)
        except OSError:
            pass
    for _ in range(30):
        if not our_gpu_pids():
            break
        time.sleep(1)
    left = our_gpu_pids()
    py = paths.THIRDPARTY / "venv" / "bin" / "python"
    rm = subprocess.run([str(py), "-m", "run.restore_missing", "--all"], cwd=ROOT, capture_output=True, text=True)
    bad = check_checkpoints()
    for f in bad:
        os.replace(f, f + ".corrupt")
    with LOG.open("a", encoding="utf-8") as fh:
        fh.write(f"[{time.strftime('%F %T')}] PAUSED by ./gpu.sh pause (step {_read(Q / 'current')})\n")
    print(f"szüneteltetve (lépés: {_read(Q / 'current')}); GPU-n maradt folyamat: {left or 'nincs'}")
    print("restore_missing: " + (rm.stdout.strip().split("\n")[-1] if rm.stdout.strip() else f"rc={rm.returncode}"))
    if bad:
        print(f"FIGYELEM: sérült checkpoint félretéve: {bad}")
    write_status()
    return 0 if not left else 1


def resume() -> int:
    if queue_pid():
        print("a sor már fut"); write_status(); return 0
    if our_gpu_pids():
        print(f"a GPU-n még fut egy folyamatunk ({our_gpu_pids()}): előbb ./gpu.sh pause"); return 1
    free, users = gpu_free_mib()
    if free is not None and free < MIN_FREE_MIB:   # Drama 3 needs ~21 GB: starting now would only fail with OOM
        print(f"a GPU foglalt ({free} MiB szabad, kell {MIN_FREE_MIB}): {users or '?'}; előbb szabadítsd fel (pl. játék / llama-server)")
        return 1
    for f in ("PAUSED", "FAILED"):
        (Q / f).unlink(missing_ok=True)
    with LOG.open("a", encoding="utf-8") as fh:
        subprocess.Popen(["nohup", "bash", str(ROOT / "run" / "gpu_queue.sh")], cwd=ROOT, stdout=fh, stderr=subprocess.STDOUT,
                         stdin=subprocess.DEVNULL, start_new_session=True)
    for _ in range(20):
        time.sleep(1)
        if queue_pid():
            break
    st = write_status()
    print(f"elindítva: {st['message']}" if st["running"] else "NEM indult el: nézd meg a logot " + str(LOG))
    return 0 if st["running"] else 1


# ------------------------------------------------------------------ frozen clip lists
def _write_ids(folder: Path, by: dict[str, list[str]]) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    if list(folder.glob("*.ids")):
        print(f"{folder}: clip lists already frozen"); return
    for s, ids in by.items():
        (folder / f"{s}.ids").write_text("".join(f"{i}\n" for i in ids), encoding="utf-8")
    print({s: len(i) for s, i in sorted(by.items())})


def ids(kind: str) -> int:
    from run.tts_batch import read_rows, row_key
    full = paths.STATE / "review" / "emotion" / "changed_ids_full.txt"
    changed = set(full.read_text().split()) if full.is_file() else set()
    rows = [r for r in read_rows(paths.STATE / "lines.tsv") if r.get("rule") == "tts"]
    by = collections.defaultdict(list)
    if kind == "round2":
        for r in rows:
            if row_key(r) in changed:
                by[r["speaker"]].append(row_key(r))
        _write_ids(paths.STATE / "bulk_regen2", {s: sorted(v) for s, v in by.items()})
        return 0
    con = sqlite3.connect("file:/data/project/tf2hu/state/backup_review_reset_20261130_0226/review.db?mode=ro", uri=True)
    finals = {r[0] for r in con.execute("select clip_id from finals")}
    redo = set(changed)
    for f in glob.glob(str(paths.STATE / "bulk_regen*" / "*.ids")):
        redo |= set(Path(f).read_text().split())
    for r in rows:
        if row_key(r) not in redo:
            by[r["speaker"]].append(row_key(r))
    _write_ids(paths.STATE / "extra_variants", {s: sorted(v, key=lambda i: (i not in finals, i)) for s, v in by.items()})
    return 0


# ------------------------------------------------------------------ verification
def verify() -> int:
    from run.tts_batch import read_rows, relative_clip, row_key
    cur = paths.DATA / "out" / "preview" / "src_current"
    cands = json.loads((paths.STATE / "review" / "candidates.json").read_text(encoding="utf-8"))
    rows = [r for r in read_rows(paths.STATE / "lines.tsv") if r.get("rule") == "tts"]
    no_master, few = [], []
    for r in rows:
        i, rel = row_key(r), relative_clip(r["path"]) + ".wav"
        if not (cur / r["speaker"] / rel).is_file():
            no_master.append(i)
        takes = [t for t in cands.get(i, {}).get("takes", []) if Path(t.get("wav", "")).is_file()]
        if len(takes) < 3:
            few.append(i)
    offsets = json.loads((paths.STATE / "review" / "pitch_offsets.json").read_text(encoding="utf-8"))
    pitch_bad = {k: v for k, v in offsets.items() if not k.startswith("_") and isinstance(v, (int, float)) and abs(v) > 1.5}
    report = {"clips": len(rows), "missing_master": len(no_master), "fewer_than_3_takes": len(few), "pitch_off": pitch_bad,
              "examples": {"missing_master": no_master[:20], "fewer_than_3_takes": few[:20]}}
    (Q / "verify.json").write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False))
    return 0 if not no_master and not few and not pitch_bad else 1


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("cmd", choices=("status", "pause", "resume", "ids", "verify"))
    parser.add_argument("kind", nargs="?")
    parser.add_argument("--write", action="store_true")
    args = parser.parse_args(argv)
    if args.cmd == "status":
        st = write_status() if args.write else status()
        print(json.dumps(st, ensure_ascii=False, indent=1))
        return 0
    if args.cmd == "pause":
        return pause()
    if args.cmd == "resume":
        return resume()
    if args.cmd == "ids":
        return ids(args.kind)
    return verify()


if __name__ == "__main__":
    sys.path.insert(0, str(ROOT))
    raise SystemExit(main())
