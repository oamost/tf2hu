"""One-time loudness + bass boost of the finalized Hungarian clips for the preview build (owner 2026-12-15: the first preview was too quiet in game).

For every accepted final the LOCKED mastered take is copied through one ffmpeg filter chain into ``$DATA/preview/boosted/<clip id>.wav``:

    volume=<gain>          (default 1.80 = +80 % amplitude, +5.1 dB; earlier rounds 1.10, 1.20, 1.40, 1.75)
    bass=g=<db>:f=110      (a low shelf, default +8 dB; round 1 was +2 dB, round 2 +4 dB)
    alimiter=limit=0.97    (so the boost can never clip)

The locked master is NEVER modified (its SHA-256 stays what ``finals`` recorded) and the boost always starts from that master, so running
it again can not stack: ``manifest.json`` records, per clip, the master's hash and the parameters; an up-to-date output is skipped, a
changed parameter or master re-renders from the master.  English (keep_original) finals are not part of it.

Baseline (owner 2026-12-17, final): x1.80, +9.4 dB bass (the first preview build used x1.75 / +9.2 dB, before that x1.40 / +8 dB, 2026-12-15); stored in
mapping/gen2_baseline.json and is the default here, so any later experiment starts from it.

Generations (owner 2026-12-15): the accepted finals (the locked masters) are generation 1, the baseline.  This directory is generation 2, the ONE
latest post-processed copy: every run replaces the previous one (same file names; files of clips that are no longer in the item list are
deleted), so there are only ever the raw accepted clips PLUS one post-processed set made from them.
"""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

def _baseline() -> dict:
    """The owner-approved 2nd-generation baseline (mapping/gen2_baseline.json, 2026-12-17): the starting point of every later experiment."""
    f = Path(__file__).resolve().parents[1] / "mapping" / "gen2_baseline.json"
    try:
        return json.loads(f.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"gain": 1.80, "bass_db": 9.4, "bass_hz": 110, "limit": 0.97}


BASELINE = _baseline()
GAIN = float(BASELINE["gain"])        # round 1 was 1.10 / +2 dB, round 2 1.20 / +4 dB, round 3 1.40 / +8 dB, round 4 1.75 / +9.2 dB, round 5 1.80 / +9.4 dB = the approved baseline (2026-12-17)
BASS_DB = float(BASELINE["bass_db"])
BASS_HZ = int(BASELINE["bass_hz"])
LIMIT = float(BASELINE["limit"])


def effects() -> dict[str, str]:
    """{speaker: extra filter} of mapping/gen2_effects.json (the mild echo of the plan); {} when the file is missing."""
    f = Path(__file__).resolve().parents[1] / "mapping" / "gen2_effects.json"
    try:
        echo = json.loads(f.read_text(encoding="utf-8"))["echo"]
        return {s: echo["filter"] for s in echo["speakers"]}
    except (OSError, ValueError, KeyError):
        return {}


def params(gain: float = GAIN, bass_db: float = BASS_DB, extra: str = "") -> str:
    """volume, bass, an optional effect (echo), and the limiter LAST so that nothing can clip."""
    return f"volume={gain:g},bass=g={bass_db:g}:f={BASS_HZ}:w=0.7," + (extra + "," if extra else "") + f"alimiter=limit={LIMIT:g}:level=disabled"


def _sha(path: Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for block in iter(lambda: stream.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def run_ffmpeg(src: Path, dst: Path, filt: str, nice: int = 15) -> None:
    tmp = dst.with_name(dst.name + ".tmp.wav")
    cmd = ["nice", "-n", str(nice), "ffmpeg", "-nostdin", "-v", "error", "-y", "-i", str(src), "-af", filt, "-c:a", "pcm_s16le", str(tmp)]
    out = subprocess.run(cmd, capture_output=True, text=True, check=False)
    if out.returncode != 0 or not tmp.is_file():
        tmp.unlink(missing_ok=True)
        raise RuntimeError((out.stderr or "ffmpeg failed")[-200:])
    os.replace(tmp, dst)


def boost(items: list[dict], out_dir: Path, gain: float = GAIN, bass_db: float = BASS_DB, jobs: int = 4,
          runner=run_ffmpeg, extra_by_speaker: dict[str, str] | None = None) -> tuple[dict[str, Path], list[tuple[str, str]]]:
    """Boost every item's ``wav`` (the locked master) into ``out_dir/<id>.wav``; returns ({id: boosted path}, [(id, problem)])."""
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    manifest_file = out_dir / "manifest.json"
    manifest = json.loads(manifest_file.read_text(encoding="utf-8")) if manifest_file.is_file() else {}
    extra_by_speaker = extra_by_speaker or {}
    lock, done, problems = threading.Lock(), {}, []

    def work(item: dict) -> None:
        cid, src = item["id"], Path(item["wav"])
        filt = params(gain, bass_db, extra_by_speaker.get(item.get("speaker", ""), ""))
        dst = out_dir / f"{cid}.wav"
        try:
            digest = _sha(src)
            rec = manifest.get(cid)
            if not (dst.is_file() and rec and rec.get("src") == digest and rec.get("filter") == filt):
                runner(src, dst, filt)
                with lock:
                    manifest[cid] = {"src": digest, "filter": filt, "out": _sha(dst)}
            with lock:
                done[cid] = dst
        except (RuntimeError, OSError, subprocess.SubprocessError) as exc:
            with lock:
                problems.append((cid, str(exc)[:120]))

    with ThreadPoolExecutor(max_workers=max(1, jobs)) as pool:
        list(pool.map(work, items))
    keep = {i["id"] for i in items}
    for stale in [f for f in out_dir.glob("*.wav") if f.stem not in keep] + [f for f in out_dir.glob("*.tmp.wav")]:
        stale.unlink(missing_ok=True)                           # gen 2 holds only what is final now
    for cid in [c for c in manifest if c not in keep]:
        del manifest[cid]
    tmp = manifest_file.with_name(manifest_file.name + ".tmp")
    tmp.write_text(json.dumps(manifest, indent=1, sort_keys=True), encoding="utf-8")
    os.replace(tmp, manifest_file)
    return done, problems
