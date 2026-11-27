"""Install / remove the Hungarian voice overlay in the game (README VI.3).

The pack (``paths.PACK``: ``sound/vo/...`` files in the original formats, built by
``pipeline.encode_final``) is copied to ``<game>/tf/custom/tf2hu_hungarian_vo/``.
Loose files there override the stock VO; the stock files are never touched.
Everything this tool writes or deletes lies inside the overlay folder, and the
list of installed files is kept in ``<overlay>/tf2hu_manifest.json``.

    python -m run.install_dub --status  [--game PATH]
    python -m run.install_dub --install [--game PATH] [--dry-run] [--force]
    python -m run.install_dub --remove  [--game PATH] [--dry-run]
"""

from __future__ import annotations

import argparse
import datetime
import hashlib
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from common import paths  # noqa: E402

OVERLAY_NAME = "tf2hu_hungarian_vo"
MANIFEST_NAME = "tf2hu_manifest.json"
GAME_PROCESSES = ("hl2_linux", "tf_linux64")
PACK_PREFIX = "sound/vo/"


class InstallError(RuntimeError):
    """A refusal or a failure that must end the run with a non-zero code."""


def overlay_dir(game: Path) -> Path:
    return Path(game) / "tf" / "custom" / OVERLAY_NAME


def game_running() -> bool:
    """True when a TF2 game process is alive (``pgrep -x`` on the known names)."""
    for name in GAME_PROCESSES:
        result = subprocess.run(["pgrep", "-x", name], capture_output=True, check=False)
        if result.returncode == 0:
            return True
    return False


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for block in iter(lambda: stream.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def pack_files(pack_root: Path) -> dict[str, dict]:
    """``{sound/vo/<rel>: {"sha256", "bytes"}}`` for every file of the pack."""
    root = Path(pack_root) / "sound" / "vo"
    found: dict[str, dict] = {}
    if not root.is_dir():
        return found
    for path in sorted(root.rglob("*")):
        if path.is_file() and not path.name.endswith(".part"):
            rel = path.relative_to(Path(pack_root)).as_posix()
            found[rel] = {"sha256": sha256_file(path), "bytes": path.stat().st_size}
    return found


def pack_hash(files: dict[str, dict]) -> str:
    body = "".join(f"{rel}\t{info['sha256']}\n" for rel, info in sorted(files.items()))
    return hashlib.sha256(body.encode("utf-8")).hexdigest()


def safe_target(overlay: Path, rel: str) -> Path:
    """``overlay/rel``, refused when it is not a plain ``sound/vo/...`` path inside the overlay."""
    parts = rel.split("/")
    if (not rel.startswith(PACK_PREFIX) or rel.startswith("/") or "\\" in rel
            or any(part in ("", ".", "..") for part in parts)):
        raise InstallError(f"refusing path outside the overlay: {rel!r}")
    target = Path(overlay) / rel
    base = Path(os.path.realpath(overlay))
    resolved = Path(os.path.realpath(target))
    if base != resolved and base not in resolved.parents:
        raise InstallError(f"refusing path outside the overlay: {rel!r}")
    return target


def read_manifest(overlay: Path) -> dict | None:
    path = Path(overlay) / MANIFEST_NAME
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise InstallError(f"unreadable manifest {path}: {error}") from error
    if not isinstance(data.get("files"), dict):
        raise InstallError(f"malformed manifest {path}")
    return data


def _copy_atomic(source: Path, target: Path) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    partial = target.with_name(target.name + ".part")
    try:
        shutil.copyfile(source, partial)
        os.replace(partial, target)
    finally:
        partial.unlink(missing_ok=True)


def _up_to_date(target: Path, info: dict) -> bool:
    return (target.is_file() and target.stat().st_size == info["bytes"]
            and sha256_file(target) == info["sha256"])


def plan_install(game: Path, pack_root: Path) -> dict:
    overlay = overlay_dir(game)
    files = pack_files(pack_root)
    manifest = read_manifest(overlay)
    old = set(manifest["files"]) if manifest else set()
    to_copy, same = [], 0
    for rel, info in files.items():
        if _up_to_date(safe_target(overlay, rel), info):
            same += 1
        else:
            to_copy.append(rel)
    stale = sorted(old - set(files))
    return {"overlay": overlay, "files": files, "copy": to_copy, "unchanged": same,
            "stale": stale, "pack_hash": pack_hash(files)}


def install(game: Path, pack_root: Path, dry_run: bool = False, force: bool = False,
            out=print) -> int:
    plan = plan_install(game, pack_root)
    overlay = plan["overlay"]
    out(f"overlay: {overlay}")
    out(f"pack: {len(plan['files'])} files, hash {plan['pack_hash'][:16]}")
    out(f"plan: copy {len(plan['copy'])}, unchanged {plan['unchanged']}, "
        f"remove stale {len(plan['stale'])}")
    running = game_running()
    if dry_run:
        if running:
            out("note: the game is running; a real install would refuse without --force")
        if not plan["files"]:
            out("note: the pack is empty (run pipeline.encode_final first)")
        out("dry run: nothing written")
        return 0
    if running and not force:
        raise InstallError("the game is running (hl2_linux/tf_linux64); close it or use --force")
    if not plan["files"]:
        raise InstallError("the pack is empty; run pipeline.encode_final first")
    pack = Path(pack_root)
    for rel in plan["copy"]:
        _copy_atomic(pack / rel, safe_target(overlay, rel))
    for rel in plan["stale"]:
        target = safe_target(overlay, rel)
        target.unlink(missing_ok=True)
    _prune_empty(overlay)
    manifest = {"overlay": OVERLAY_NAME, "pack_hash": plan["pack_hash"],
                "date": datetime.datetime.now().astimezone().isoformat(timespec="seconds"),
                "files": plan["files"]}
    overlay.mkdir(parents=True, exist_ok=True)
    partial = overlay / (MANIFEST_NAME + ".part")
    partial.write_text(json.dumps(manifest, indent=1, sort_keys=True), encoding="utf-8")
    os.replace(partial, overlay / MANIFEST_NAME)
    out(f"installed {len(plan['files'])} files ({len(plan['copy'])} copied)")
    return 0


def _prune_empty(overlay: Path) -> None:
    """Remove empty directories below ``overlay`` (never the overlay's parents)."""
    if not overlay.is_dir():
        return
    for directory in sorted((p for p in overlay.rglob("*") if p.is_dir()),
                            key=lambda p: len(p.parts), reverse=True):
        if not any(directory.iterdir()):
            directory.rmdir()


def remove(game: Path, dry_run: bool = False, out=print) -> int:
    overlay = overlay_dir(game)
    manifest = read_manifest(overlay)
    if manifest is None:
        out(f"nothing to remove: no manifest in {overlay}")
        return 0
    targets = [safe_target(overlay, rel) for rel in sorted(manifest["files"])]
    present = [t for t in targets if t.is_file()]
    out(f"overlay: {overlay}")
    out(f"plan: delete {len(present)} of {len(targets)} manifest files, then the manifest")
    if dry_run:
        out("dry run: nothing deleted")
        return 0
    for target in present:
        target.unlink()
    (overlay / MANIFEST_NAME).unlink(missing_ok=True)
    _prune_empty(overlay)
    if overlay.is_dir() and not any(overlay.iterdir()):
        overlay.rmdir()
    out(f"removed {len(present)} files")
    return 0


def status(game: Path, pack_root: Path, out=print) -> int:
    overlay = overlay_dir(game)
    manifest = read_manifest(overlay)
    files = pack_files(pack_root)
    current = pack_hash(files)
    out(f"game: {game}")
    out(f"overlay: {overlay}")
    out(f"pack: {len(files)} files" + (f", hash {current[:16]}" if files else " (not built yet)"))
    if manifest is None:
        out("installed: no")
        return 0
    listed = manifest["files"]
    present = sum(1 for rel in listed
                  if safe_target(overlay, rel).is_file()
                  and safe_target(overlay, rel).stat().st_size == listed[rel]["bytes"])
    out(f"installed: yes ({present}/{len(listed)} files present, date {manifest.get('date')})")
    same = manifest.get("pack_hash") == current
    out(f"manifest hash {str(manifest.get('pack_hash'))[:16]} "
        f"{'matches' if same else 'differs from'} the pack")
    return 0


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m run.install_dub",
                                     description=__doc__.split("\n\n")[0])
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument("--install", action="store_true")
    action.add_argument("--remove", action="store_true")
    action.add_argument("--status", action="store_true")
    parser.add_argument("--game", help="Team Fortress 2 directory (default: discovered via Steam)")
    parser.add_argument("--pack-root", default=str(paths.PACK))
    parser.add_argument("--dry-run", action="store_true", help="print the plan only")
    parser.add_argument("--force", action="store_true", help="install even if the game runs")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        game = Path(args.game) if args.game else paths.game_root()
        pack_root = Path(args.pack_root)
        if args.status:
            return status(game, pack_root)
        if args.install:
            return install(game, pack_root, args.dry_run, args.force)
        return remove(game, args.dry_run)
    except (InstallError, FileNotFoundError, RuntimeError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
