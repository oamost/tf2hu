"""Repair round R1 entry point: ``./repair.sh start|pause|resume|status|plan|rollback`` (autopilot runs detached, state in $STATE/repair/r1).

Same failsafe design as pipeline v3 (run.v3_autopilot): nothing runs until an explicit start; a pause kills the loop and its GPU jobs; a failed
check or three batch failures in a row HALT instead of burning hours; every step is resumable (run.v3_chain markers).  What differs:
  * the data root is its own ($DATA/v3r1); the v3 takes are never touched; a clip counts as repaired only when its batch is READY;
  * before the first change review.db and candidates.json are copied (``backup/``) and every clip's previous state is recorded (rollback.json);
  * ``start --partial`` runs on the authoring files that are COMMITTED and clean (a worker's unfinished file is ignored), picks up newly
    committed batches by itself and ends when every open rejected clip is repaired (owner 2026-12-15: do not wait for the whole authoring);
  * ``start --after-v3`` arms the loop to begin by itself once the v3 pipeline loop has finished (autopilot stage ``done``), so the repair
    follows the MvM phase without a second command; it never starts while the v3 loop runs or when v3 did not finish.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from run import repair_plan, repair_roots, repair_rollback


@dataclass
class Env:
    rstate: Path            # $STATE/repair/r1 (markers, autopilot.json, plan.json, rollback.json, backup/)
    active_dir: Path        # $STATE/repair (active.json)
    root: Path              # $DATA/v3r1
    v3_root: Path           # $DATA/v3
    v3_mk: Path             # $STATE/v3 (the v3 autopilot's markers)
    db: Path
    candidates: Path
    authored_dir: Path
    round_id: str = "r1"
    staged: Path | None = None        # staged round (U1): candidates go here, the review state is never touched
    with_old: bool = True

    @property
    def store(self) -> Path:
        return self.rstate / "rollback.json"


def real_env(round_id: str = "r1") -> Env:
    from common import paths
    if round_id == "r2":                                   # R2: the owner's specific requests on repaired clips: the same repair as R1, own root and dossier
        return Env(rstate=paths.STATE / "repair" / "r2", active_dir=paths.STATE / "repair", root=paths.DATA / "v3r2", v3_root=paths.DATA / "v3",
                   v3_mk=paths.STATE / "v3", db=paths.STATE / "review" / "review.db", candidates=paths.STATE / "review" / "candidates.json",
                   authored_dir=paths.ROOT / "translation" / "repair_r2", round_id="r2")
    if round_id == "u1":
        st = paths.STATE / "repair" / "u1" / "candidates.json"
        return Env(rstate=paths.STATE / "repair" / "u1", active_dir=paths.STATE / "repair", root=paths.DATA / "v3u1", v3_root=paths.DATA / "v3",
                   v3_mk=paths.STATE / "v3", db=paths.STATE / "review" / "review.db", candidates=st,
                   authored_dir=paths.ROOT / "translation" / "repair_u1", round_id="u1", staged=st, with_old=False)
    return Env(rstate=paths.STATE / "repair" / "r1", active_dir=paths.STATE / "repair", root=paths.DATA / "v3r1", v3_root=paths.DATA / "v3",
               v3_mk=paths.STATE / "v3", db=paths.STATE / "review" / "review.db", candidates=paths.STATE / "review" / "candidates.json",
               authored_dir=paths.ROOT / "translation" / "repair_r1")


# ---------------------------------------------------------------- pure helpers (tested)
def v3_finished(v3_mk: Path) -> str:
    """'' when the v3 pipeline has finished (its autopilot stage is ``done``), else why the repair may not start."""
    f = Path(v3_mk) / "autopilot.json"
    stage = json.loads(f.read_text(encoding="utf-8")).get("stage") if f.is_file() else None
    return "" if stage == "done" else f"the v3 pipeline is not finished (stage {stage or 'not started'}): resume it first"


def loop_pid(marker_dir: Path, needle: str) -> int:
    """The pid in ``marker_dir/loop.pid`` when it is alive and runs ``needle``, else 0."""
    try:
        pid = int((Path(marker_dir) / "loop.pid").read_text().strip())
        os.kill(pid, 0)
        return pid if needle in Path(f"/proc/{pid}/cmdline").read_text(errors="ignore") else 0
    except (OSError, ValueError):
        return 0


def clean_files(env: Env) -> list[Path]:
    """The authoring files that are committed and unmodified (git): an unfinished file of a worker is never used."""
    root = Path(env.authored_dir).resolve().parents[1]
    rel = str(Path(env.authored_dir).resolve().relative_to(root))
    tracked = subprocess.run(["git", "-C", str(root), "ls-files", "--", rel], capture_output=True, text=True, check=False).stdout.split()
    dirty = subprocess.run(["git", "-C", str(root), "status", "--porcelain", "--", rel], capture_output=True, text=True, check=False).stdout.splitlines()
    bad = {ln[3:].strip() for ln in dirty}
    return sorted(root / f for f in tracked if f.endswith(".tsv") and f not in bad)


def allowed_words(env: Env) -> list[str]:
    """The owner-mandated words of the round: one comma-/newline-separated list in <rstate>/allowed_words.txt (repair_check --allow)."""
    f = env.rstate / "allowed_words.txt"
    if not f.is_file():
        return []
    return [w.strip() for w in re.split(r"[,\n]", f.read_text(encoding="utf-8")) if w.strip()]


def check_command(env: Env, files: list[str], root: Path) -> list[str]:
    """The repair_check command of the text gate. A staged round (U1) checks against its OWN dossier with the live dictionary
    (its texts were authored against it); R1 keeps the frozen authoring dictionary, so a refresh of the live one cannot halt
    the loop through newly SWAP words. The owner-mandated words (allowed_words.txt) pass as --allow."""
    allow = allowed_words(env)
    allow_args = ["--allow", ",".join(allow)] if allow else []
    rate_args = []
    rate_file = env.rstate / "max_rate.txt"                     # the owner's syllable-rate ceiling (repair_check --max-rate)
    if rate_file.is_file():
        try:
            rate_args = ["--max-rate", str(float(rate_file.read_text(encoding="utf-8").strip()))]
        except ValueError:
            rate_args = []
    if env.staged or env.round_id != "r1":                      # U1 / R2: their own dossier (authored against the live dictionary)
        return [sys.executable, "-m", "run.repair_check", *files, "--dossier", str(env.rstate / "dossier"), *allow_args, *rate_args]
    authoring_dict = Path(root) / "mapping" / "pron_dictionary.r1_authoring.tsv"
    dict_args = ["--dict", str(authoring_dict)] if authoring_dict.is_file() else []
    return [sys.executable, "-m", "run.repair_check", *files, *dict_args, *allow_args, *rate_args]


def authored_rows(env: Env) -> dict[str, dict]:
    """The authored rows in use: only the clean committed files in partial mode, else every file."""
    if (env.rstate / "PARTIAL").is_file() or env.staged:
        return repair_plan.load_authored(env.authored_dir, files=clean_files(env))
    return repair_plan.load_authored(env.authored_dir)


def pending(env: Env, plan, authored: dict, open_rejects) -> tuple[int, int]:
    """(authored clips whose batch is not ready yet, open rejected clips that have no authored text yet)."""
    from run import v3_chain
    ready = {i for b in plan if v3_chain.is_ready(b, env.root) for i in b.ids}
    stale = repair_plan.stale_clips(plan, env.root, authored)
    return len(set(authored) - (ready - set(stale))), len(set(open_rejects) - set(authored))


def prepare(env: Env, lines: dict[str, dict], authored: dict[str, dict]) -> dict:
    """Idempotent: backup of the review state, the data root with the shared EQ cache, the frozen batch plan (later ids are appended)."""
    from run import v3_fixplan
    made = repair_rollback.backup(env.db, env.candidates, env.rstate / "backup")
    env.root.mkdir(parents=True, exist_ok=True)
    eq = env.root / "eq"
    if not eq.exists() and (env.v3_root / "eq").is_dir():
        eq.symlink_to(env.v3_root / "eq")                       # the same per-speaker EQ curves as the accepted lines
    plan_file = env.rstate / "plan.json"
    if plan_file.is_file():
        plan = v3_fixplan.load(plan_file)
        extra = repair_plan.new_batches(plan, lines, set(authored))
        if extra:
            plan = plan + extra
            v3_fixplan.save(plan_file, plan)
    else:
        plan = repair_plan.build_plan(lines, set(authored))
        v3_fixplan.save(plan_file, plan)
    from run import v3_chain
    stale = repair_plan.stale_clips(plan, env.root, authored)
    covered = {i for b in plan if not v3_chain.is_ready(b, env.root) for i in b.ids}
    stale_ids = sorted(set(stale) - covered)
    if stale_ids:
        extra = repair_plan.rebatch(plan, lines, stale_ids)
        if extra:
            plan = plan + extra
            v3_fixplan.save(plan_file, plan)
    return {"backup": made, "batches": len(plan), "clips": sum(len(b.ids) for b in plan)}


def progress(env: Env, plan) -> dict:
    from run import v3_chain
    done = [b for b in plan if v3_chain.is_ready(b, env.root)]
    failed = sorted({p.parent.name for p in (env.root / "batches").glob("*/*.failed")}) if (env.root / "batches").is_dir() else []
    return {"batches": len(plan), "ready": len(done), "clips": sum(len(b.ids) for b in plan), "clips_ready": sum(len(b.ids) for b in done), "failed": failed}


# ---------------------------------------------------------------- real actions
def _load_lines() -> dict[str, dict]:
    from run import v3_main
    return v3_main._load_rows()


def _ctx(env: Env, authored: dict[str, dict]):
    from common import paths
    from run import repair_steps, repair_tts, v3_main, v3_steps
    from run.tts_batch import load_english, read_rows
    english = v3_main.reference_english(load_english(paths.STATE / "english.tsv"), paths.STATE / "tf2_phonemes_en.tsv")
    rows = repair_plan.merge_rows(_load_lines(), authored, v3_main._load_alts(), with_old=env.with_old)      # U/V: the old text re-rendered with its alternative tags
    ctx = v3_steps.Ctx(root=env.root, rows=rows, py=v3_steps.default_python(), english=english, tts_mod=repair_tts,
                       candidates_json=env.candidates, table=read_rows(paths.STATE / "lines.tsv"), review_db=None if env.staged else env.db)
    return repair_steps.RepairCtx(ctx, env.round_id, env.active_dir, env.store, env.staged)


def build_actions(env: Env) -> dict[str, Callable]:
    from common import paths
    from run import v3_actions, v3_chain, v3_derive_db, v3_fixplan, repair_steps

    def armed() -> bool:
        return (env.rstate / "ARMED").is_file()

    def text_ready() -> bool:
        """Every authored file passes the hard checks and every open rejected clip is authored (or already repaired)."""
        partial = (env.rstate / "PARTIAL").is_file() or bool(env.staged)
        files = [str(f) for f in clean_files(env)] if partial else ["--all"]
        if not files:
            return False
        # the authored texts were validated against the dictionary of their authoring time (a refresh of the live
        # dictionary must not halt the repair loop through newly SWAP words)
        out = subprocess.run(check_command(env, files, paths.ROOT), cwd=str(paths.ROOT), capture_output=True, text=True,
                             env={**os.environ, "PYTHONPATH": str(paths.ROOT)})      # no -I: it would drop the repo from the module path
        if out.returncode != 0:
            return False
        if partial:                                                       # the authoring may still be running: what is committed is enough to start
            return True
        return not (set(v3_derive_db.open_rejects(env.db)) - set(authored_rows(env)))

    def preflight() -> list[str]:
        problems = []
        if loop_pid(env.v3_mk, "run.v3_main"):
            problems.append("the v3 pipeline loop is running")
        if v3_actions.disk_free_gib(paths.DATA) < 60:
            problems.append(f"disk {v3_actions.disk_free_gib(paths.DATA):.0f} GiB free < 60")
        if len(list(paths.RVC_MODELS.iterdir())) < 26:
            problems.append("fewer than 26 RVC models")
        for need in ("drama3-gguf",):
            if not (paths.THIRDPARTY / need).is_dir():
                problems.append(f"{need} missing")
        for need in ("wav2vec2-hu-ctc/pytorch_model.bin", "whisper-large-v3/config.json"):
            if not (paths.THIRDPARTY / need).is_file():
                problems.append(f"listener model missing: {need}")
        if not env.db.is_file():
            problems.append("review.db missing")
        if (env.rstate / "AFTER_V3").is_file() and (why := v3_finished(env.v3_mk)):
            problems.append(why)
        return problems

    def reset() -> dict:                                   # = prepare (the autopilot stage name is shared with v3)
        authored = authored_rows(env)
        return prepare(env, _load_lines(), authored)

    def run_chain() -> dict:
        authored = authored_rows(env)
        info = prepare(env, _load_lines(), authored)          # also appends batches for ids authored since the plan was frozen
        plan = v3_fixplan.load(env.rstate / "plan.json")
        problems = v3_fixplan.drift(plan, env.root)
        if problems:
            raise RuntimeError("frozen plan drift: " + "; ".join(problems[:3]))
        rc = _ctx(env, authored)
        return v3_chain.run_all(plan, env.root, repair_steps.make_steps(rc), stop=lambda: not armed()) | {"prepare": info}

    def verify() -> dict:
        authored = authored_rows(env)
        data = json.loads(env.candidates.read_text(encoding="utf-8")) if env.candidates.is_file() else {}
        repaired = {i for i, e in data.items() if e.get("repair") == env.round_id}
        dups = sum(1 for g in (env.root / "batches").glob("*/gate.json")
                   for v in json.loads(g.read_text(encoding="utf-8")).values() if v.get("verdict") == "dup")
        report = {"authored": len(authored), "repaired": len(repaired), "missing": sorted(set(authored) - repaired)[:50],
                  "unsolved": sorted(i for i in repaired if data[i].get("unsolved")), "repeated_sentence_takes_set_aside": dups}
        v3_actions.write_json_atomic(env.rstate / "report.json", report)
        return {k: (len(v) if isinstance(v, list) else v) for k, v in report.items()}

    return {"armed": armed, "text_ready": text_ready, "gpu_busy": v3_actions.gpu_busy, "preflight": preflight,
            "reset": reset, "run_chain": run_chain, "verify": verify}


def _lock(env: Env):
    import fcntl
    env.rstate.mkdir(parents=True, exist_ok=True)
    fh = open(env.rstate / "autopilot.lock", "a")
    try:
        fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return fh
    except OSError:
        fh.close()
        return None


def _status(env: Env) -> str:
    from run import v3_fixplan
    st = json.loads((env.rstate / "autopilot.json").read_text(encoding="utf-8")) if (env.rstate / "autopilot.json").is_file() else {"stage": "not started"}
    plan = v3_fixplan.load(env.rstate / "plan.json") if (env.rstate / "plan.json").is_file() else []
    pr = progress(env, plan)
    authored = authored_rows(env)
    pid = loop_pid(env.rstate, "run.repair_main")
    lines = [f"running:  {'YES (pid ' + str(pid) + ')' if pid else 'no'}",
             f"armed:    {'yes' if (env.rstate / 'ARMED').is_file() else 'no (nothing can run until ./repair.sh start)'}"
             + (" · after-v3: waits for the v3 pipeline to finish" if (env.rstate / "AFTER_V3").is_file() else "")
             + (" · partial: runs on the committed authoring files, follows new ones" if (env.rstate / "PARTIAL").is_file() else ""),
             f"stage:    {st.get('stage')}",
             f"authored: {len(authored)} clips; plan {pr['batches']} batches / {pr['clips']} clips; ready {pr['ready']} batches / {pr['clips_ready']} clips"
             + (f"; failed: {', '.join(pr['failed'][:5])}" if pr["failed"] else ""),
             f"v3:       {v3_finished(env.v3_mk) or 'finished'}"]
    if st.get("halted"):
        lines.append(f"HALTED:   {st['halted']}")
    if st.get("last_error"):
        lines.append(f"last err: {st['last_error'][:200]}")
    return "\n".join(lines)


def _stop_loop(env: Env) -> str:
    import signal
    pid = loop_pid(env.rstate, "run.repair_main")
    if not pid:
        return "no loop was running"
    try:
        (os.killpg if os.getpgid(pid) == pid else os.kill)(pid, signal.SIGTERM)
    except ProcessLookupError:
        return "loop already gone"
    for _ in range(30):
        if not loop_pid(env.rstate, "run.repair_main"):
            return f"stopped loop {pid} and its GPU jobs"
        time.sleep(1)
    try:
        os.killpg(pid, signal.SIGKILL)
    except ProcessLookupError:
        pass
    return f"killed loop {pid}"


def _start(env: Env, stop_qwen: bool, after_v3: bool, partial: bool = False) -> int:
    """The ONLY way the repair runs: an explicit start (the owner's order through the agent).  Refuses instead of waiting."""
    from common import paths
    from run import v3_actions
    if loop_pid(env.rstate, "run.repair_main"):
        print("already running"); return 0
    if loop_pid(env.v3_mk, "run.v3_main") and not after_v3:
        print("REFUSED: the v3 pipeline loop is running (use --after-v3 to queue the repair behind it)"); return 2
    if v3_actions.qwen_running() and not after_v3:
        if not stop_qwen:
            print("REFUSED: the local Qwen server holds the GPU; start with --stop-qwen if the owner allows stopping it"); return 2
        v3_actions.stop_qwen()
        for _ in range(60):
            if not v3_actions.gpu_busy():
                break
            time.sleep(2)
    if not after_v3 and (busy := v3_actions.gpu_busy()):
        print(f"REFUSED: {busy} (close it first)"); return 2
    env.rstate.mkdir(parents=True, exist_ok=True)
    state = env.rstate / "autopilot.json"
    if state.is_file():
        d = json.loads(state.read_text(encoding="utf-8"))
        d.pop("halted", None)
        d["errors"] = 0
        if d.get("stage") == "done":                         # a new pass (more authored batches, or a rerun): the checks start again
            d["stage"] = "check_text"
        state.write_text(json.dumps(d, indent=1), encoding="utf-8")
    for name in ("ALERT", "PAUSE", "AFTER_V3", "PARTIAL"):
        (env.rstate / name).unlink(missing_ok=True)
    if partial:
        (env.rstate / "PARTIAL").write_text(time.strftime("%Y-%m-%d %H:%M:%S") + "\n")
    if after_v3:
        (env.rstate / "AFTER_V3").write_text(time.strftime("%Y-%m-%d %H:%M:%S") + "\n")
    (env.rstate / "ARMED").write_text(time.strftime("%Y-%m-%d %H:%M:%S") + " started by ./repair.sh start\n")
    log = open("/tmp/repair_autopilot.log", "a")
    subprocess.Popen(["setsid", sys.executable, "-m", "run.repair_main", "run", "--round", env.round_id], stdout=log, stderr=log, stdin=subprocess.DEVNULL, cwd=str(paths.ROOT))
    print("started (log /tmp/repair_autopilot.log)" + (" - waits for the v3 pipeline to finish" if after_v3 else ""))
    return 0


def _wait_for_v3(env: Env, sleep: Callable[[float], None] = time.sleep) -> str:
    """AFTER_V3 mode: wait (while armed) until the v3 loop is gone; then the v3 pipeline must have finished, else halt with the reason."""
    while (env.rstate / "ARMED").is_file() and loop_pid(env.v3_mk, "run.v3_main"):
        sleep(30)
    return v3_finished(env.v3_mk) if (env.rstate / "ARMED").is_file() else "stopped"


def _wait_for_text(env: Env, text_ready: Callable[[], bool], sleep: Callable[[float], None] = time.sleep, every: float = 300) -> bool:
    """AFTER_V3 mode: while armed, wait until every authored file passes and every open reject is authored; False when disarmed meanwhile."""
    while (env.rstate / "ARMED").is_file():
        if text_ready():
            return True
        sleep(every)
    return False


def main(argv=None) -> int:
    import argparse
    from run.v3_autopilot import Autopilot
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("cmd", choices=("start", "resume", "pause", "status", "plan", "rollback", "run"))
    ap.add_argument("--stop-qwen", action="store_true", help="start: stop the local Qwen server first (owner's permission)")
    ap.add_argument("--after-v3", action="store_true", help="start: wait for the v3 pipeline loop to finish, then run the repair by itself")
    ap.add_argument("--partial", action="store_true", help="start: use the committed authoring files now, pick up new ones by itself, finish when every open reject is repaired")
    ap.add_argument("--round", choices=("r1", "r2", "u1"), default="r1", help="r1 = the repair of the rejected clips (default); r2 = the owner's specific requests on repaired clips (same as r1, own root); u1 = new texts for accepted clips, STAGED separately (finals untouched)")
    ap.add_argument("--ids", nargs="*", help="rollback: only these clips (default: every recorded clip)")
    args = ap.parse_args(argv)
    env = real_env(args.round)
    env.rstate.mkdir(parents=True, exist_ok=True)
    if args.cmd == "status":
        print(_status(env))
    elif args.cmd == "plan":
        authored = authored_rows(env)
        plan = repair_plan.build_plan(_load_lines(), set(authored))
        print(f"{len(authored)} authored clips -> {len(plan)} batches, {sum(len(b.ids) for b in plan) * (20 if env.staged else 22)} takes ({'20 per clip: the new variants' if env.staged else '22 per clip: 20 new + the old text two ways'})")
    elif args.cmd == "pause":
        (env.rstate / "ARMED").unlink(missing_ok=True)
        (env.rstate / "PAUSE").write_text(time.strftime("%Y-%m-%d %H:%M:%S") + " paused\n")
        print("paused;", _stop_loop(env))
    elif args.cmd in ("start", "resume"):
        return _start(env, args.stop_qwen, args.after_v3, args.partial or bool(env.staged))
    elif args.cmd == "rollback":
        if loop_pid(env.rstate, "run.repair_main"):
            print("REFUSED: the repair loop is running (./repair.sh pause first)"); return 2
        out = repair_rollback.rollback(env.store, env.db, env.candidates, set(args.ids) if args.ids else None)
        if not args.ids:
            repair_roots.deactivate(env.active_dir, env.round_id)
        print(f"restored {len(out['restored'])} clips; locked (final, not restored): {', '.join(out['locked']) or 'none'}")
        print("the round is deactivated: its takes stay on disk in " + str(env.root))
    else:                                                    # run: the loop itself (spawned by start only)
        if not (env.rstate / "ARMED").is_file():
            print("not armed: run ./repair.sh start (owner's order)"); return 0
        held = _lock(env)
        if held is None:
            print("another repair loop is already running"); return 0
        (env.rstate / "loop.pid").write_text(str(os.getpid()))
        pilot = Autopilot(env.rstate / "autopilot.json", build_actions(env))
        if (env.rstate / "AFTER_V3").is_file():
            why = _wait_for_v3(env)
            if why:
                pilot._halt(f"after-v3: {why}")
            else:
                _wait_for_text(env, build_actions(env)["text_ready"])      # the authoring may still be running when v3 finishes
        while True:
            st = pilot.step()
            if st == "halted":
                (env.rstate / "ARMED").unlink(missing_ok=True)
                (env.rstate / "ALERT").write_text(str(pilot.state.get("halted")) + "\n")
                return 1
            if st == "done" and (env.rstate / "PARTIAL").is_file():          # more authored batches may have been committed meanwhile
                from run import v3_derive_db, v3_fixplan
                plan = v3_fixplan.load(env.rstate / "plan.json") if (env.rstate / "plan.json").is_file() else []
                new, waiting = pending(env, plan, authored_rows(env), [] if env.staged else v3_derive_db.open_rejects(env.db))
                if new or waiting:
                    if new:
                        pilot.state["stage"] = "check_text"; pilot.save()
                    else:
                        for _ in range(30):                                  # wait for the authors (checked every 5 min, a pause ends it at once)
                            if not (env.rstate / "ARMED").is_file():
                                break
                            time.sleep(10)
                    continue
            if st in ("done", "paused"):
                if st == "done":
                    (env.rstate / "ARMED").unlink(missing_ok=True)
                return 0
            time.sleep(1 if st == "advanced" else 10)
    return 0


if __name__ == "__main__":
    sys.exit(main())
