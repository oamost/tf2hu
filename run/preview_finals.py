"""Preview build for the game: ONLY the finalized (accepted) clips, in the original formats, installed as its own overlay.

Every ``finals`` row with source ``accepted`` contributes its mastered take (the owner's picked label, hash checked against the value
recorded at finalization) encoded like the original clip (mp3 CBR / wav at the original rate and channels, ``pipeline.encode_final``).
``keep_original`` finals and every clip that is not final are NOT in the pack, so the game keeps playing the English original there.

    python -m run.preview_finals --build [--boost]          # pack -> $DATA/preview/finals/sound/vo/...  (--boost: +40 % volume, +8 dB bass, run.boost_finals)
    python -m run.preview_finals --install [--dry-run]      # copy the pack into <game>/tf/custom/tf2hu_preview_vo/
    python -m run.preview_finals --status | --remove

The overlay has its own name (``tf2hu_preview_vo``), so it never collides with the future full install (``tf2hu_hungarian_vo``) and a
``--remove`` deletes only what this tool wrote (the manifest lists it).  The game must not be running.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sqlite3
import subprocess
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

PREVIEW_OVERLAY = "tf2hu_preview_vo"


def _sha(path: Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for block in iter(lambda: stream.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def collect(db: Path, lines: Path, root: Path, input_root: Path) -> tuple[list[dict], list[tuple[str, str]]]:
    """([item], [(clip id, problem)]): one item per accepted final that can be packed."""
    from pipeline import encode_final as ef
    from run.finalize_v3 import chosen_label, resolve, v3_rel
    from run.tts_batch import read_rows, row_key

    con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    finals = con.execute("SELECT clip_id, speaker, files FROM finals WHERE source='accepted' ORDER BY clip_id").fetchall()
    tags = {r[0]: r[1] for r in con.execute("SELECT clip_id, tags FROM verdicts")}
    con.close()
    rows = {row_key(r): r for r in read_rows(lines) if row_key(r)}
    installed, root_of = resolve(root)
    items, problems = [], []
    for cid, speaker, files in finals:
        row = rows.get(cid)
        if row is None:
            problems.append((cid, "no row in lines.tsv"))
            continue
        label = chosen_label(cid, tags.get(cid), installed)
        if not label:
            problems.append((cid, "no take label"))
            continue
        wav = Path(root_of(cid)) / "mastered" / label / speaker / v3_rel(row)
        if not wav.is_file():
            problems.append((cid, f"mastered take {label} missing"))
            continue
        want = (json.loads(files or "{}")).get("mastered")
        if want and _sha(wav) != want:
            problems.append((cid, f"mastered take {label}: hash changed since finalization"))
            continue
        rel = ef.normalize_path(row["path"])
        original = Path(input_root) / rel
        if not original.is_file():
            problems.append((cid, "original clip not found"))
            continue
        items.append({"id": cid, "speaker": speaker, "rel": rel, "label": label, "wav": wav, "original": original})
    return items, problems


def build(items: list[dict], out_root: Path, jobs: int = 4, nice: int = 15) -> int:
    """Encode every item to ``out_root/<rel>`` in the format of its original; returns how many files exist afterwards."""
    from pipeline import encode_final as ef
    out_root = Path(out_root)
    lock, errors = threading.Lock(), []

    def work(item: dict) -> None:
        out = out_root / item["rel"]
        try:
            if not (out.is_file() and out.stat().st_mtime >= item["wav"].stat().st_mtime):
                ef.encode(item["wav"], ef.target_for(ef.ffprobe(item["original"]), Path(item["rel"]).suffix), out, nice)
        except (RuntimeError, ValueError, OSError, subprocess.SubprocessError) as exc:
            with lock:
                errors.append((item["id"], str(exc)[:120]))

    with ThreadPoolExecutor(max_workers=max(1, jobs)) as pool:
        list(pool.map(work, items))
    for cid, why in errors:
        print(f"encode failed {cid}: {why}")
    return sum(1 for i in items if (out_root / i["rel"]).is_file())


def main(argv=None) -> int:
    from common import paths
    from run import install_dub

    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--build", action="store_true")
    g.add_argument("--install", action="store_true")
    g.add_argument("--status", action="store_true")
    g.add_argument("--remove", action="store_true")
    ap.add_argument("--out", type=Path, default=paths.DATA / "preview" / "finals")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--jobs", type=int, default=4)
    ap.add_argument("--boost", action="store_true", help="build from the one-time boosted copies (run.boost_finals; the locked masters stay untouched)")
    ap.add_argument("--echo", action="store_true", help="boost: also the mild echo for the speakers of mapping/gen2_effects.json (administrator, bombinomicon, redmond, blutarch, mann_brothers)")
    ap.add_argument("--gain", type=float, default=None, help="boost: linear gain (default: mapping/gen2_baseline.json, 1.80)")
    ap.add_argument("--bass-db", type=float, default=None, help="boost: low-shelf gain in dB (default: mapping/gen2_baseline.json, 9.4)")
    args = ap.parse_args(argv)
    install_dub.OVERLAY_NAME = PREVIEW_OVERLAY                   # own overlay folder; the manifest lists what this tool installed
    game = paths.game_root()

    if args.build:
        items, problems = collect(paths.STATE / "review" / "review.db", paths.STATE / "lines.tsv", paths.DATA / "v3", paths.INPUT)
        from run import boost_finals
        if args.boost:
            boosted, bad = boost_finals.boost(items, paths.DATA / "preview" / "boosted", gain=args.gain or boost_finals.GAIN,
                                              bass_db=boost_finals.BASS_DB if args.bass_db is None else args.bass_db, jobs=args.jobs,
                                              extra_by_speaker=boost_finals.effects() if args.echo else None)
            for cid, why in bad[:20]:
                print(f"boost failed {cid}: {why}")
            items = [{**i, "wav": boosted[i["id"]]} for i in items if i["id"] in boosted]
            print(f"boosted {len(items)} masters (filter: {boost_finals.params(args.gain or boost_finals.GAIN, boost_finals.BASS_DB if args.bass_db is None else args.bass_db)})")
        done = build(items, args.out, args.jobs)
        import time as _time                          # what this pack is made of: the dashboard's process page shows it
        (Path(args.out) / "build.json").write_text(json.dumps({"generation": 2 if args.boost else 1, "filter": boost_finals.params(args.gain or boost_finals.GAIN, boost_finals.BASS_DB if args.bass_db is None else args.bass_db) if args.boost else "",
                                                                "echo_speakers": sorted(boost_finals.effects()) if args.boost and args.echo else [], "files": done, "at": _time.strftime("%Y-%m-%dT%H:%M:%S%z")}, indent=1), encoding="utf-8")
        by: dict[str, int] = {}
        for i in items:
            by[i["speaker"]] = by.get(i["speaker"], 0) + 1
        print(f"packed {done} / {len(items)} accepted finals -> {args.out} ({len(problems)} skipped)")
        for cid, why in problems[:20]:
            print(f"  skipped {cid}: {why}")
        print("by speaker:", ", ".join(f"{k} {v}" for k, v in sorted(by.items())))
        return 0 if done == len(items) else 1
    try:
        if args.install:
            return install_dub.install(game, args.out, dry_run=args.dry_run)
        if args.remove:
            return install_dub.remove(game, dry_run=args.dry_run)
        return install_dub.status(game, args.out)
    except install_dub.InstallError as exc:
        print(f"REFUSED: {exc}")
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
