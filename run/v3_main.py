"""Pipeline v3 entry point: ``./v3.sh start|status|pause|resume|stop`` (the autopilot runs detached, state in $STATE/v3).

Real actions behind run.v3_autopilot: text markers, Qwen stop, preflight, pilot (4 speakers x 25 lines), clean-slate reset, batch chain.
"""
from __future__ import annotations

import collections
import json
import time
from pathlib import Path

from run.v3_plan import Batch, select_rows

PILOT_SPEAKERS = ("heavy", "scout", "medic", "mann_brothers")


def pilot_batches(rows: list[dict], per_speaker: int = 25) -> list[Batch]:
    """Four pilot speakers (heavy, scout, medic, mann_brothers when present, else the busiest) with evenly spaced lines each."""
    by: dict[str, list[str]] = collections.defaultdict(list)
    for r in select_rows(rows):
        by[r["speaker"]].append(r["id"])
    chosen = [s for s in PILOT_SPEAKERS if s in by]
    for s in sorted(by, key=lambda x: (-len(by[x]), x)):
        if len(chosen) >= 4:
            break
        if s not in chosen:
            chosen.append(s)
    out = []
    for s in chosen[:4]:
        ids = sorted(by[s])
        n = min(per_speaker, len(ids))
        picked = sorted({ids[int(i * len(ids) / n)] for i in range(n)})
        out.append(Batch(f"pilot-{s}", s, tuple(picked)))
    return out


def pilot_metrics(root: Path, batch_ids: list[str], elapsed_s: float) -> dict:
    """take_s (all-in seconds per take), oom count, silent share and the share of lines with at least one passing take."""
    takes = silent = oom = lines = solved = 0
    for b in batch_ids:
        wd = Path(root) / "batches" / b
        gate = json.loads((wd / "gate.json").read_text(encoding="utf-8")) if (wd / "gate.json").is_file() else {}
        tts = json.loads((wd / "tts.json").read_text(encoding="utf-8")) if (wd / "tts.json").is_file() else {}
        takes += len(gate)
        silent += sum(1 for v in gate.values() if v.get("verdict") == "silent")
        oom += sum(1 for v in tts.values() if "memory" in str(v.get("error", "")).lower())
        per_line: dict[str, bool] = {}
        for k, v in gate.items():
            per_line[k.split("~", 1)[0]] = per_line.get(k.split("~", 1)[0], False) or v.get("verdict") == "ok"
        lines += len(per_line)
        solved += sum(per_line.values())
    return {"takes": takes, "take_s": round(elapsed_s / takes, 2) if takes else 999.0, "oom": oom,
            "silent_share": round(silent / takes, 4) if takes else 1.0, "lines_ok_share": round(solved / lines, 4) if lines else 0.0}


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
    final = paths.STATE / "v3" / "swaps_final.tsv"          # the swaps the clinic proved better on Drama 3; before the clinic: the approved table
    merged = merge_texts(rows, load_swaps(final if final.is_file() else paths.ROOT / "mapping" / "pron_swaps.tsv"))
    return {row_key(r): {**r, "id": row_key(r)} for r in merged}


def _ctx(root: Path, candidates: Path):
    from run import v3_steps, v3_tts
    rows = _load_rows()
    from common import paths
    from run.tts_batch import load_english
    return v3_steps.Ctx(root=root, rows=rows, py=v3_steps.default_python(), english=load_english(paths.STATE / "english.tsv"),
                        tts_mod=v3_tts, candidates_json=candidates), rows


def build_actions() -> dict:
    from common import paths
    from run import pron_v3_words, v3_actions, v3_chain, v3_plan, v3_steps
    mk = paths.STATE / "v3"
    flag = mk / "PAUSE"

    def run_pilot() -> dict:
        ctx, rows = _ctx(paths.DATA / "v3_pilot", paths.DATA / "v3_pilot" / "candidates.json")
        batches = pilot_batches(list(rows.values()))
        started = mk / "pilot_started"                         # the clock survives a restart, so take_s is never too low
        if not started.is_file():
            started.parent.mkdir(parents=True, exist_ok=True)
            started.write_text(str(time.time()))
        t0 = float(started.read_text())
        res = v3_chain.run_all(batches, ctx.root, v3_steps.make_steps(ctx), max_retries=1, stop=lambda: flag.exists())
        if res["stopped"] or res["failed"]:                    # a partial pilot must never pass the gate
            raise RuntimeError(f"pilot incomplete: {res}")
        return pilot_metrics(ctx.root, [b.id for b in batches], time.time() - t0)

    def run_clinic() -> dict:
        from run import v3_clinic
        ctx, rows = _ctx(paths.DATA / "v3", paths.DATA / "v3" / "clinic_candidates.json")
        swaps = v3_plan.load_swap_candidates(paths.ROOT / "mapping" / "pron_swaps.tsv")
        tests = v3_clinic.pick_lines(list(rows.values()), swaps)
        scored = v3_clinic.run_clinic(ctx, tests, mk / "clinic")
        results = v3_clinic.summarize(tests, scored)
        v3_clinic.write_report(results, mk / "clinic.tsv")
        kept = v3_clinic.write_final_swaps(results, mk / "swaps_final.tsv")
        return {"words": len(swaps), "candidates": len(results), "kept_words": kept}

    def run_chain() -> dict:
        ctx, rows = _ctx(paths.DATA / "v3", paths.STATE / "review" / "candidates.json")
        batches = v3_plan.batches(list(rows.values()))
        return v3_chain.run_all(batches, ctx.root, v3_steps.make_steps(ctx), stop=lambda: flag.exists())

    def preflight() -> list[str]:
        problems = []
        if v3_actions.disk_free_gib(paths.DATA) < 60:
            problems.append(f"disk {v3_actions.disk_free_gib(paths.DATA):.0f} GiB free < 60")
        if len(list(paths.RVC_MODELS.iterdir())) < 26:
            problems.append("fewer than 26 RVC models")
        if not (paths.THIRDPARTY / "drama3-gguf").is_dir():
            problems.append("drama3-gguf missing")
        n_lines = sum(1 for _ in open(paths.STATE / "lines.tsv", encoding="utf-8")) if (paths.STATE / "lines.tsv").is_file() else 0
        if n_lines < 12000:
            problems.append(f"state/lines.tsv has {n_lines} lines (expected 12729): rebuild with python -m mapping.lines")
        return problems

    def reset() -> dict:
        subprocess.run(["git", "tag", "-f", "pre-v3-reset-" + time.strftime("%Y%m%d")], cwd=str(paths.ROOT), check=False)
        (mk / "pilot_started").unlink(missing_ok=True)
        info = v3_actions.reset_old_audio(paths.DATA, paths.STATE, mk / "backup")
        shutil_rm = paths.DATA / "v3_pilot"
        if shutil_rm.exists():
            import shutil
            shutil.rmtree(shutil_rm)
        return info

    def verify() -> dict:
        data = json.loads((paths.STATE / "review" / "candidates.json").read_text(encoding="utf-8")) if (paths.STATE / "review" / "candidates.json").is_file() else {}
        report = {"lines": len(data), "unsolved": sorted(i for i, e in data.items() if e.get("unsolved"))}
        v3_actions.write_json_atomic(mk / "report.json", report)
        return {"lines": report["lines"], "unsolved": len(report["unsolved"])}

    return {
        "paused": lambda: flag.exists(),
        "text_ready": lambda: v3_actions.text_ready(mk, pron_v3_words.progress, pron_v3_words.merge),
        "qwen_busy": lambda: not v3_actions.qwen_lease_free() or subprocess.run(["pgrep", "-f", "[r]un.pron_v3_(qwen|lines)"], capture_output=True).returncode == 0,
        "stop_qwen": v3_actions.stop_qwen, "qwen_running": v3_actions.qwen_running, "vram_used_mib": v3_actions.vram_used_mib, "preflight": preflight,
        "run_clinic": run_clinic, "run_pilot": run_pilot, "reset": reset, "run_chain": run_chain, "verify": verify,
    }


def _status() -> str:
    from common import paths
    st = paths.STATE / "v3" / "autopilot.json"
    return st.read_text(encoding="utf-8") if st.is_file() else '{"stage": "not started"}'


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


def _spawn_loop(mk: Path) -> str:
    probe = _lock(mk)
    if probe is None:
        return "already running"
    probe.close()                                           # free again: the detached loop takes it
    from common import paths
    log = open("/tmp/v3_autopilot.log", "a")
    subprocess.Popen(["setsid", "nohup", sys.executable, "-m", "run.v3_main", "run"], stdout=log, stderr=log, stdin=subprocess.DEVNULL, cwd=str(paths.ROOT))
    return "started (log /tmp/v3_autopilot.log)"


def main(argv=None) -> int:
    import argparse
    from common import paths
    from run.v3_autopilot import Autopilot
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("cmd", choices=("start", "run", "status", "pause", "resume", "variants"))
    cmd = ap.parse_args(argv).cmd
    mk = paths.STATE / "v3"
    mk.mkdir(parents=True, exist_ok=True)
    if cmd == "status":
        print(_status())
    elif cmd == "variants":                                   # the swapped lines, for the human/LLM vetting before text_variants.done
        rows = [r for r in _load_rows().values() if r["swapped"]]
        out = mk / "swapped_lines.tsv"
        with out.open("w", encoding="utf-8", newline="") as fh:
            w = csv.writer(fh, delimiter="\t", lineterminator="\n")
            w.writerow(["id", "speaker", "text_a", "text_b", "swapped"])
            w.writerows([[r["id"], r["speaker"], r["text_a"], r["text_b"], r["swapped"]] for r in rows])
        print(f"{len(rows)} lines with swapped words -> {out}")
    elif cmd == "pause":
        (mk / "PAUSE").write_text("paused\n")
    elif cmd == "resume":
        (mk / "PAUSE").unlink(missing_ok=True)
        (mk / "ALERT").unlink(missing_ok=True)
        state = mk / "autopilot.json"
        if state.is_file():                                  # a halted autopilot continues after the owner/LLM fixed the cause
            d = json.loads(state.read_text(encoding="utf-8"))
            d.pop("halted", None)
            d["errors"] = 0
            state.write_text(json.dumps(d, indent=1), encoding="utf-8")
        print("v3 autopilot", _spawn_loop(mk))                # a halted loop has exited: bring it back
    elif cmd == "start":
        print("v3 autopilot", _spawn_loop(mk))
    else:                                                    # run: the loop (detached by `start`)
        held = _lock(mk)
        if held is None:
            print("another v3 autopilot loop is already running")
            return 0
        pilot = Autopilot(mk / "autopilot.json", build_actions())
        while True:
            st = pilot.step()
            if st == "halted":
                (mk / "ALERT").write_text(str(pilot.state.get("halted")) + "\n")
                return 1
            if st == "done":
                return 0
            time.sleep(1 if st == "advanced" else 30)
    return 0


if __name__ == "__main__":
    sys.exit(main())
