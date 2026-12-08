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


def _ctx(root: Path, candidates: Path):
    from run import v3_steps, v3_tts
    rows = _load_rows()
    from common import paths
    from run.tts_batch import load_english, read_rows
    english = reference_english(load_english(paths.STATE / "english.tsv"), paths.STATE / "tf2_phonemes_en.tsv")
    return v3_steps.Ctx(root=root, rows=rows, py=v3_steps.default_python(), english=english, tts_mod=v3_tts,
                        candidates_json=candidates, table=read_rows(paths.STATE / "lines.tsv")), rows


def build_actions() -> dict:
    from common import paths
    from run import pron_v3_words, v3_actions, v3_chain, v3_plan, v3_steps, v3_swaps
    mk = paths.STATE / "v3"
    flag = mk / "PAUSE"

    def run_chain() -> dict:
        ctx, rows = _ctx(paths.DATA / "v3", paths.STATE / "review" / "candidates.json")
        ctx.swaps = v3_swaps.SwapState(v3_plan.load_swap_candidates(paths.ROOT / "mapping" / "pron_swaps.tsv"), mk / "swap_stats.json")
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
        for need in ("wav2vec2-hu-ctc/pytorch_model.bin", "whisper-large-v3/config.json"):
            if not (paths.THIRDPARTY / need).is_file():
                problems.append(f"listener model missing: {need}")
        try:
            if len(v3_plan.load_swap_candidates(paths.ROOT / "mapping" / "pron_swaps.tsv")) < 10:
                problems.append("mapping/pron_swaps.tsv has fewer than 10 words")
        except Exception as exc:                            # noqa: BLE001 - a broken table must stop the run before the reset
            problems.append(f"mapping/pron_swaps.tsv unreadable: {exc}")
        n_lines = sum(1 for _ in open(paths.STATE / "lines.tsv", encoding="utf-8")) if (paths.STATE / "lines.tsv").is_file() else 0
        if n_lines < 12000:
            problems.append(f"state/lines.tsv has {n_lines} lines (expected 12729): rebuild with python -m mapping.lines")
        return problems

    def reset() -> dict:
        subprocess.run(["git", "tag", "-f", "pre-v3-reset-" + time.strftime("%Y%m%d")], cwd=str(paths.ROOT), check=False)
        info = v3_actions.reset_old_audio(paths.DATA, paths.STATE, mk / "backup")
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
        "paused": lambda: flag.exists(),
        "text_ready": lambda: v3_actions.text_ready(mk, pron_v3_words.progress, pron_v3_words.merge),
        "qwen_busy": lambda: not v3_actions.qwen_lease_free() or subprocess.run(["pgrep", "-f", "[r]un.pron_v3_(qwen|lines)"], capture_output=True).returncode == 0,
        "stop_qwen": v3_actions.stop_qwen, "qwen_running": v3_actions.qwen_running, "vram_used_mib": v3_actions.vram_used_mib, "preflight": preflight,
        "reset": reset, "run_chain": run_chain, "verify": verify,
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


def _stop_loop(mk: Path) -> str:
    """Stop the detached loop and every GPU job it started (its own process group: started with setsid)."""
    import signal
    pidf = mk / "loop.pid"
    if not pidf.is_file():
        return "no loop pid"
    pid = int(pidf.read_text().strip() or 0)
    try:
        if pid <= 1 or os.getpgid(pid) != pid:              # only a setsid-started loop leads its own group
            return f"loop {pid} is not a group leader: not stopped"
        os.killpg(pid, signal.SIGTERM)
    except ProcessLookupError:
        return "loop not running"
    for _ in range(30):
        try:
            os.killpg(pid, 0)
            time.sleep(1)
        except ProcessLookupError:
            return f"stopped loop {pid} and its GPU jobs"
    os.killpg(pid, signal.SIGKILL)
    return f"killed loop {pid}"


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
    elif cmd == "pause":                                      # immediate: the running batch is stopped, it resumes where it was
        (mk / "PAUSE").write_text("paused\n")
        print("v3 autopilot paused;", _stop_loop(mk))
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
        (mk / "loop.pid").write_text(str(os.getpid()))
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
