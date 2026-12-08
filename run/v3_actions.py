"""Pipeline v3 autopilot actions: the real effects behind run.v3_autopilot (Qwen stop, preflight, clean-slate reset, markers).

The pilot and the batch chain are wired in run.v3_steps; everything here is small and testable on its own.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path

# old generated audio/state that the clean slate removes (relative to DATA); models, rvc/dataset and input are NEVER touched
OLD_DIRS = ("tts", "converted", "final", "mastered", "pack", "out/preview", "review_candidates", "fix_work", "state/tts_verify")
OLD_STATE_FILES = ("review/candidates.json",)
BACKUP_FILES = ("review/review.db",)          # moved to the backup folder (verdicts about the old audio)


def _count(path: Path) -> int:
    return sum(1 for p in path.rglob("*") if p.is_file()) if path.exists() else 0


def reset_old_audio(data: Path, state: Path, backup: Path, dry_run: bool = False) -> dict:
    """Delete the old generated audio and candidate tables; back up the review database. Returns counts."""
    data, state, backup = Path(data).resolve(), Path(state).resolve(), Path(backup).resolve()
    if data not in state.parents and state != data:
        raise ValueError(f"state {state} is not under data root {data}")
    removed = 0
    for rel in OLD_DIRS:
        target = (data / rel).resolve()
        if data not in target.parents:
            raise ValueError(f"refusing to delete outside the data root: {target}")
        removed += _count(target)
        if not dry_run and target.exists():
            shutil.rmtree(target)
            target.mkdir(parents=True, exist_ok=True)
    for rel in OLD_STATE_FILES:
        f = state / rel
        if f.is_file():
            removed += 1
            if not dry_run:
                f.unlink()
    saved = []
    for rel in BACKUP_FILES:
        f = state / rel
        if f.is_file():
            saved.append(f.name)
            if not dry_run:
                backup.mkdir(parents=True, exist_ok=True)
                shutil.move(str(f), str(backup / f.name))
    return {"removed_files": removed, "backed_up": saved, "dry_run": dry_run}


# ---------------------------------------------------------------- small system probes
def disk_free_gib(path: Path) -> float:
    return shutil.disk_usage(path).free / 2 ** 30


def vram_used_mib() -> int:
    out = subprocess.run(["nvidia-smi", "--query-gpu=memory.used", "--format=csv,noheader,nounits"], capture_output=True, text=True, check=False).stdout
    return int(out.split()[0]) if out.strip() else 0


def qwen_lease_free() -> bool:
    out = subprocess.run(["qwen-lease", "status"], capture_output=True, text=True, check=False).stdout.strip().lower()
    return out.startswith("free") or "no lease" in out


def stop_qwen() -> None:
    subprocess.run(["llm-control", "stop"], check=False, timeout=180)      # NEVER call llm-control without an argument (opens a menu)


def write_json_atomic(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
    os.replace(tmp, path)


def text_ready(markers: Path, progress, merge) -> bool:
    """True when the word verdicts are merged (marker text_words.done) AND the word-swap variants are approved (marker text_variants.done, written by the LLM after it vetted the swapped lines).

    ``progress() -> (done_chunks, total_chunks)``; ``merge()`` merges all chunk outputs and raises when incomplete."""
    markers = Path(markers)
    words = markers / "text_words.done"
    if not words.is_file():
        done, total = progress()
        if total and done == total:
            n = merge()
            markers.mkdir(parents=True, exist_ok=True)
            words.write_text(f"{n} words\n", encoding="utf-8")
    return words.is_file() and (markers / "text_variants.done").is_file()


def qwen_running() -> bool:
    """True while the llama-server systemd unit is active (the Qwen server holds the GPU)."""
    return subprocess.run(["systemctl", "--user", "is-active", "--quiet", "llama-server.service"], check=False).returncode == 0
