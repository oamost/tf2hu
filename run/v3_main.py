"""Pipeline v3 entry point: ``./v3.sh start|status|pause|resume|stop`` (the autopilot runs detached, state in $STATE/v3).

Real actions behind run.v3_autopilot: text markers, Qwen stop, preflight, clean-slate reset, batch chain (no pilot: the production run is the test).
"""
from __future__ import annotations

import collections
import json
import time
from pathlib import Path

from run.v3_plan import Batch, select_rows



# ---------------------------------------------------------------- real actions and CLI
import csv      # noqa: E402
import os       # noqa: E402
import subprocess   # noqa: E402
import sys      # noqa: E402


def _load_rows() -> dict[str, dict]:
    from common import paths
    from run.tts_batch import read_rows, row_key
    from run.v3_plan import load_swaps, merge_texts
    rows = select_rows(read_rows(paths.STATE / "lines.tsv"))
    merged = merge_texts(rows, load_swaps(paths.ROOT / "mapping" / "pron_swaps.tsv"))     # default text_b; the live swap table recomputes it per batch
    return {row_key(r): {**r, "id": row_key(r)} for r in merged}


def reference_english(whisper: dict[str, str], official_tsv: Path) -> dict[str, str]:
    """The English transcript of every clone reference clip: the official game text (state/tf2_phonemes_en.tsv, read from the
    clip itself) wherever it exists, the Whisper transcript otherwise.  A wrong reference transcript misleads the voice clone."""
    from collections import Counter
    from run.tts_batch import LOOP_SHARE, MIN_ENGLISH_CHARS
    out = dict(whisper)
    if Path(official_tsv).is_file():
        for r in csv.DictReader(Path(official_tsv).open(encoding="utf-8"), delimiter="\t"):
            text = " ".join((r.get("english") or "").split())
            compact = "".join(text.lower().split())
            # a text the reference guard would reject (too short, one long scream) keeps the earlier behaviour
            if (r.get("path") and text and not text.startswith("[") and len(text) >= MIN_ENGLISH_CHARS
                    and max(Counter(compact).values()) / len(compact) <= LOOP_SHARE):
                out[r["path"]] = text
    return out


def _load_alts() -> dict:
    """The alternative emotion tag sets of every line (run.emotion_alts: takes D/I and E/J); a missing table gives {}."""
    from run import emotion_alts
    return emotion_alts.load_alts(emotion_alts.TABLE)


def _ctx(root: Path, candidates: Path):
    from run import v3_steps, v3_tts
    rows = _load_rows()
    from common import paths
    from run.tts_batch import load_english, read_rows
    english = reference_english(load_english(paths.STATE / "english.tsv"), paths.STATE / "tf2_phonemes_en.tsv")
    ctx = v3_steps.Ctx(root=root, rows=rows, py=v3_steps.default_python(), english=english, tts_mod=v3_tts,
                       candidates_json=candidates, table=read_rows(paths.STATE / "lines.tsv"),
                       ready_json=paths.STATE / "review" / "ready.json",
                       review_db=paths.STATE / "review" / "review.db")
    ctx.alts = _load_alts()                        # takes D/I carry alt1, E/J alt2 (run.v3_plan.emotion_variants)
    v3_steps.write_ready(ctx)                      # the dashboard lists every speaker ("0 / N köteg kész") before the first batch finishes
    return ctx, rows


def build_actions() -> dict:
    from common import paths
    from run import pron_v3_words, v3_actions, v3_chain, v3_fixplan, v3_plan, v3_steps, v3_swaps, v3_two_voice_fix
    mk = paths.STATE / "v3"

    def armed() -> bool:
        return (mk / "ARMED").is_file()

    def run_chain() -> dict:
        ctx, rows = _ctx(paths.DATA / "v3", paths.STATE / "review" / "candidates.json")
        ctx.swaps = v3_swaps.SwapState(v3_plan.load_swap_candidates(paths.ROOT / "mapping" / "pron_swaps.tsv"), mk / "swap_stats.json")
        plan = v3_fixplan.load_or_freeze(list(rows.values()), mk / "plan.json")
        problems = v3_fixplan.drift(plan, ctx.root)                  # a finished batch must never cover different ids
        if problems:
            raise RuntimeError("frozen plan drift: " + "; ".join(problems[:3]))
        ctx.plan = plan
        for batch in v3_two_voice_fix.pending_batches(plan):     # the two-voice fix runs before everything else
            wd = v3_chain.batch_dir(batch, ctx.root)
            summary = v3_two_voice_fix.run_fix_batch(batch, ctx, wd, stop=lambda: not armed())
            if summary.get("stopped"):
                return {"ready": [], "failed": [], "stopped": "stop"}
        return v3_chain.run_all(plan, ctx.root, v3_steps.make_steps(ctx), stop=lambda: not armed())

    def preflight() -> list[str]:
        problems = []
        if v3_actions.disk_free_gib(paths.DATA) < 60:
            problems.append(f"disk {v3_actions.disk_free_gib(paths.DATA):.0f} GiB free < 60")
        if len(list(paths.RVC_MODELS.iterdir())) < 26:
            problems.append("fewer than 26 RVC models")
        if not (paths.THIRDPARTY / "drama3-gguf").is_dir():
            problems.append("drama3-gguf missing")
        for need in ("wav2vec2-hu-ctc/pytorch_model.bin", "whisper-large-v3/config.json"):
            if not (paths.THIRDPARTY / need).is_file():
                problems.append(f"listener model missing: {need}")
        try:
            if len(v3_plan.load_swap_candidates(paths.ROOT / "mapping" / "pron_swaps.tsv")) < 10:
                problems.append("mapping/pron_swaps.tsv has fewer than 10 words")
        except Exception as exc:                            # noqa: BLE001 - a broken table must stop the run before the reset
            problems.append(f"mapping/pron_swaps.tsv unreadable: {exc}")
        try:                                                 # every text with a Drama 3 take needs its two alternative emotion tag sets (takes D/E/I/J)
            from run import emotion_alts
            covered, total, missing = emotion_alts.coverage(_load_rows(), _load_alts())
            if covered < total:
                problems.append(f"emotion alternatives: {covered} / {total} texts (missing e.g. " + "; ".join(m[:60] for m in missing[:3]) + ")")
        except Exception as exc:                            # noqa: BLE001 - an unreadable table must stop the run before the reset
            problems.append(f"emotion alternatives unreadable: {exc}")
        n_lines = sum(1 for _ in open(paths.STATE / "lines.tsv", encoding="utf-8")) if (paths.STATE / "lines.tsv").is_file() else 0
        if n_lines < 12000:
            problems.append(f"state/lines.tsv has {n_lines} lines (expected 12729): rebuild with python -m mapping.lines")
        return problems

    def reset() -> dict:
        if (mk / "reset.done").is_file():                                  # done once (also when run by hand on the owner's order)
            return {"skipped": "already reset: " + (mk / "reset.done").read_text().strip()}
        if any((paths.DATA / "v3" / "batches").glob("*/ready.done")):     # failsafe: never reset once v3 audio exists
            raise RuntimeError("reset refused: v3 batches are already finished")
        subprocess.run(["git", "tag", "-f", "pre-v3-reset-" + time.strftime("%Y%m%d")], cwd=str(paths.ROOT), check=False)
        info = v3_actions.reset_old_audio(paths.DATA, paths.STATE, mk / "backup")
        # the dashboard held the old review.db (now in the backup): restart it so new verdicts go to a fresh database
        (mk / "reset.done").write_text(time.strftime("%Y-%m-%d %H:%M:%S") + f" removed {info['removed_files']} files\n")
        if subprocess.run(["curl", "-fs", "-m", "3", "http://127.0.0.1:8765/health"], capture_output=True).returncode == 0:
            subprocess.run([str(paths.ROOT / "review.sh"), "restart"], cwd=str(paths.ROOT), check=False, capture_output=True, timeout=300)
        return info

    def verify() -> dict:
        data = json.loads((paths.STATE / "review" / "candidates.json").read_text(encoding="utf-8")) if (paths.STATE / "review" / "candidates.json").is_file() else {}
        report = {"lines": len(data), "unsolved": sorted(i for i, e in data.items() if e.get("unsolved"))}
        v3_actions.write_json_atomic(mk / "report.json", report)
        stats = mk / "swap_stats.json"
        if stats.is_file():
            st = v3_swaps.SwapState({}, stats)
            v3_actions.write_json_atomic(mk / "swap_report.json", {"swaps": st.report()})
        return {"lines": report["lines"], "unsolved": len(report["unsolved"])}

    return {
        "armed": armed,
        "text_ready": lambda: v3_actions.text_ready(mk, pron_v3_words.progress, pron_v3_words.merge),
        "gpu_busy": v3_actions.gpu_busy, "preflight": preflight,
        "reset": reset, "run_chain": run_chain, "verify": verify,
    }


def _lock(mk: Path):
    """Non-blocking exclusive lock on state/v3/autopilot.lock: the file object while held, None when another loop owns it."""
    import fcntl
    fh = open(mk / "autopilot.lock", "a")
    try:
        fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return fh
    except OSError:
        fh.close()
        return None


def _loop_pid(mk: Path) -> int:
    """The pid of the running loop, 0 when none runs."""
    pidf = mk / "loop.pid"
    try:
        pid = int(pidf.read_text().strip())
        os.kill(pid, 0)
        return pid if "run.v3_main" in Path(f"/proc/{pid}/cmdline").read_text(errors="ignore") else 0
    except (OSError, ValueError):
        return 0


def _status(mk: Path) -> str:
    from common import paths
    from run import v3_fixplan
    from run.v3_plan import batches as planned, phase_of
    plan_file = mk / "plan.json"
    plan = v3_fixplan.load(plan_file) if plan_file.is_file() else planned(list(_load_rows().values()))
    N1, N2 = sum(1 for b in plan if phase_of(b) == 1), sum(1 for b in plan if phase_of(b) == 2)
    st = json.loads((mk / "autopilot.json").read_text(encoding="utf-8")) if (mk / "autopilot.json").is_file() else {"stage": "not started"}
    batches = paths.DATA / "v3" / "batches"
    ready = len(list(batches.glob("*/ready.done"))) if batches.is_dir() else 0
    failed = sorted({p.parent.name for p in batches.glob("*/*.failed")}) if batches.is_dir() else []
    names = [p.parent.name for p in batches.glob("*/ready.done")] if batches.is_dir() else []
    done1 = len([n for n in names if "-mvm-" not in n and "-mvmdup-" not in n])
    done3 = len([n for n in names if "-mvmdup-" in n])
    ready -= done3
    pid = _loop_pid(mk)
    lines = [f"running:  {'YES (pid ' + str(pid) + ')' if pid else 'no'}",
             f"armed:    {'yes' if (mk / 'ARMED').is_file() else 'no (nothing can run until ./v3.sh start)'}",
             f"stage:    {st.get('stage')}",
             f"batches:  1. menet normál {done1} / {N1}, 2. menet MvM saját szöveg {ready - done1} / {N2}, 3. menet származtatott MvM {done3} (./v3.sh derive)" + (f", {len(failed)} with a failed step: {', '.join(failed[:6])}" if failed else ""),
             f"emotion alternatives: {len(_load_alts())} texts"]
    dash = subprocess.run(["curl", "-fs", "-m", "3", "http://127.0.0.1:8765/health"], capture_output=True).returncode == 0
    lines.append(f"dashboard: {'running at http://127.0.0.1:8765/' if dash else 'not running (./review.sh start)'}")
    if st.get("halted"):
        lines.append(f"HALTED:   {st['halted']}")
    if st.get("last_error"):
        lines.append(f"last err: {st['last_error'][:200]}")
    return "\n".join(lines)


def _stop_loop(mk: Path) -> str:
    """Stop the loop and every GPU job it started (its own process group: started with setsid)."""
    import signal
    pid = _loop_pid(mk)
    if not pid:
        return "no loop was running"
    try:
        if os.getpgid(pid) != pid:                          # only a setsid-started loop leads its own group
            os.kill(pid, signal.SIGTERM)
            return f"stopped loop {pid} (not a group leader: its children were not signalled)"
        os.killpg(pid, signal.SIGTERM)
    except ProcessLookupError:
        return "loop already gone"
    for _ in range(30):
        try:
            os.killpg(pid, 0)
            time.sleep(1)
        except ProcessLookupError:
            return f"stopped loop {pid} and its GPU jobs"
    os.killpg(pid, signal.SIGKILL)
    return f"killed loop {pid} and its GPU jobs"


def _start(mk: Path, stop_qwen: bool, mode: str = "run") -> int:
    """The ONLY way the pipeline runs: an explicit start (owner's order through the agent).  Refuses instead of waiting."""
    from common import paths
    from run import v3_actions
    if _loop_pid(mk):
        print("already running"); return 0
    if v3_actions.qwen_running():
        if not stop_qwen:
            print("REFUSED: the local Qwen server holds the GPU; start with --stop-qwen if the owner allows stopping it"); return 2
        v3_actions.stop_qwen()
        for _ in range(60):
            if not v3_actions.gpu_busy():
                break
            time.sleep(2)
    busy = v3_actions.gpu_busy()
    if busy:
        print(f"REFUSED: {busy} (close it first)"); return 2
    from run import finalize_v3                                     # the owner's locked list (idempotent)
    locked = finalize_v3.finalize(finalize_v3.all_speakers(paths.STATE / "review" / "review.db",
                                                           paths.STATE / "lines.tsv"),
                                  root=paths.DATA / "v3", db=paths.STATE / "review" / "review.db",
                                  table=paths.STATE / "lines.tsv",
                                  keep_file=paths.ROOT / "mapping" / "keep_original.tsv")
    print(f"locked: {locked['accepted']} accepted + {locked['keep_original']} keep_original clips")
    state = mk / "autopilot.json"
    if state.is_file():                                     # a halted run continues after the cause was fixed
        d = json.loads(state.read_text(encoding="utf-8"))
        d.pop("halted", None)
        d["errors"] = 0
        state.write_text(json.dumps(d, indent=1), encoding="utf-8")
    (mk / "ALERT").unlink(missing_ok=True)
    (mk / "PAUSE").unlink(missing_ok=True)
    (mk / "ARMED").write_text(time.strftime("%Y-%m-%d %H:%M:%S") + " started by ./v3.sh start\n")
    log = open("/tmp/v3_autopilot.log", "a")
    subprocess.Popen(["setsid", sys.executable, "-m", "run.v3_main", mode], stdout=log, stderr=log,
                     stdin=subprocess.DEVNULL, cwd=str(paths.ROOT))
    print("started (log /tmp/v3_autopilot.log)")
    # owner (2026-12-08): while the pipeline runs the dashboard runs too, so the review can happen at any time
    dash = subprocess.run([str(paths.ROOT / "review.sh"), "start"], cwd=str(paths.ROOT), capture_output=True, text=True, timeout=300)
    print("dashboard:", (dash.stdout or dash.stderr).strip().splitlines()[-1:] or ["?"])
    return 0


def _derive_blocked() -> bool:
    """Owner 2026-12-14: phase 3 starts only when EVERY rejected clip is fixed, never earlier (no override)."""
    from common import paths
    from run import v3_derive_db
    open_ids = v3_derive_db.open_rejects(paths.STATE / "review" / "review.db")
    if open_ids:
        print(f"REFUSED: phase 3 may only start when every rejected clip is fixed; {len(open_ids)} still open "
              f"(e.g. {', '.join(open_ids[:5])})")
    return bool(open_ids)


def main(argv=None) -> int:
    import argparse
    from common import paths
    from run.v3_autopilot import Autopilot
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("cmd", choices=("start", "resume", "pause", "status", "variants", "run", "derive", "derive-run", "fixplan"))
    ap.add_argument("--stop-qwen", action="store_true", help="start: stop the local Qwen server first (owner's permission)")
    ap.add_argument("--fixplan", choices=("freeze", "show", "add-fixes"), help="fixplan: freeze the plan / show it / prepend state/v3/fixes.json")
    args = ap.parse_args(argv)
    mk = paths.STATE / "v3"
    mk.mkdir(parents=True, exist_ok=True)
    if args.cmd == "status":
        print(_status(mk))
    elif args.cmd == "variants":                             # the swap variants of every line, for vetting
        from run.v3_plan import emotion_variants, load_swap_candidates
        opts = load_swap_candidates(paths.ROOT / "mapping" / "pron_swaps.tsv")
        alts = _load_alts()
        rows = [(r, emotion_variants(r["text_a"], opts, alts)) for r in _load_rows().values()]
        rows = [(r, vs) for r, vs in rows if len({t for t, _ in vs}) > 1]
        out = mk / "swapped_lines.tsv"
        with out.open("w", encoding="utf-8", newline="") as fh:
            w = csv.writer(fh, delimiter="\t", lineterminator="\n")
            w.writerow(["id", "speaker", "variants", "texts (one per distinct variant, original first)"])
            for r, vs in rows:
                w.writerow([r["id"], r["speaker"], len({t for t, _ in vs}), " || ".join(dict.fromkeys(t for t, _ in vs))])
        print(f"{len(rows)} lines with swap variants -> {out}")
    elif args.cmd == "pause":                                # failsafe: disarm first, then stop everything now
        (mk / "ARMED").unlink(missing_ok=True)
        (mk / "PAUSE").write_text(time.strftime("%Y-%m-%d %H:%M:%S") + " paused\n")
        print("paused;", _stop_loop(mk))
        if _loop_pid(mk):
            print("WARNING: the loop is still alive"); return 1
    elif args.cmd in ("start", "resume"):
        return _start(mk, args.stop_qwen)
    elif args.cmd in ("derive", "derive-run") and _derive_blocked():
        return 2
    elif args.cmd == "derive":                               # phase 3 (owner's order, after the normal review): MvM lines from his accepted takes
        if (mk / "ARMED").is_file() and _loop_pid(mk):
            print("REFUSED: the pipeline loop is running"); return 2
        return _start(mk, args.stop_qwen, "derive-run")
    elif args.cmd == "derive-run":
        if not (mk / "ARMED").is_file():
            print("not armed: run ./v3.sh derive (owner's order)"); return 0
        held = _lock(mk)
        if held is None:
            print("another v3 loop is already running"); return 0
        (mk / "loop.pid").write_text(str(os.getpid()))
        from run import v3_derive
        ctx, rows = _ctx(paths.DATA / "v3", paths.STATE / "review" / "candidates.json")
        summary = v3_derive.run_derive(ctx, list(rows.values()), paths.STATE / "review" / "review.db", stop=lambda: not (mk / "ARMED").is_file())
        from run import v3_actions
        v3_actions.write_json_atomic(mk / "derive_report.json", summary)
        print(f"derived {summary['derived']} lines, skipped {len(summary['skipped'])}, source take missing {len(summary['missing'])}, failed batches {summary['failed']}")
        (mk / "ARMED").unlink(missing_ok=True)
        return 0
    elif args.cmd == "fixplan":
        from run import v3_fixplan
        plan_file = mk / "plan.json"
        if args.fixplan == "freeze":
            plan = v3_fixplan.load_or_freeze(list(_load_rows().values()), plan_file)
            print(f"frozen plan: {len(plan)} batches -> {plan_file}")
        elif args.fixplan == "show":
            for b in v3_fixplan.load(plan_file):
                print(f"{b.id}\t{b.speaker}\t{len(b.ids)}")
        else:                                                                   # add-fixes
            if (mk / "ARMED").is_file() and _loop_pid(mk):
                print("REFUSED: the pipeline loop is running"); return 2
            fixes_path = mk / "fixes.json"
            if not fixes_path.is_file():
                print(f"REFUSED: {fixes_path} does not exist"); return 2
            data = json.loads(fixes_path.read_text(encoding="utf-8"))
            fixes = [Batch(id=e["id"], speaker=e["speaker"], ids=tuple(e["ids"])) for e in data.get("batches", [])]
            existing = {b.id for b in v3_fixplan.load(plan_file)}     # idempotent: already added batches are skipped
            fixes = [b for b in fixes if b.id not in existing]
            plan = v3_fixplan.add_fix_batches(plan_file, fixes)
            print(f"added {len(fixes)} fix batches; plan now {len(plan)} batches")
    else:                                                    # run: the loop itself (spawned by start only)
        if not (mk / "ARMED").is_file():
            print("not armed: run ./v3.sh start (owner's order)"); return 0
        held = _lock(mk)
        if held is None:
            print("another v3 loop is already running"); return 0
        (mk / "loop.pid").write_text(str(os.getpid()))
        pilot = Autopilot(mk / "autopilot.json", build_actions())
        while True:
            st = pilot.step()
            if st == "halted":
                (mk / "ARMED").unlink(missing_ok=True)       # a halt needs a new explicit start
                (mk / "ALERT").write_text(str(pilot.state.get("halted")) + "\n")
                return 1
            if st in ("done", "paused"):
                if st == "done":
                    (mk / "ARMED").unlink(missing_ok=True)
                return 0
            time.sleep(1 if st == "advanced" else 10)
    return 0


if __name__ == "__main__":
    sys.exit(main())
