"""Install, verify, and remove the TF2 Hungarian voice overlay."""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import os
from pathlib import Path, PurePosixPath
import shutil
import stat
import sys

from mapping import path_map
from pipeline.audio_mastering import (
    EmitItem, emit_overlay, validate_overlay_targets, verify_overlay,
)


ROOT = Path(__file__).resolve().parents[1]
DEFAULT_GAME_ROOT = Path("/private/SteamLibrary/steamapps/common/Team Fortress 2")
OVERLAY_NAME = "tf2hu_dub"
OVERLAY_REL = f"tf/custom/{OVERLAY_NAME}"
EXPECTED_FILES = path_map.TRANSLATE_ACTIVE_FILES


def validate_game_root(game_root: str | Path) -> Path:
    root = Path(game_root)
    if not (root / "tf").is_dir():
        raise FileNotFoundError(f"game root has no tf directory: {root}")
    stock_vpk = root / "tf/tf2_sound_vo_english_dir.vpk"
    if not stock_vpk.is_file():
        raise FileNotFoundError(f"game root is missing {stock_vpk}")
    return root.resolve()


def overlay_root(game_root: str | Path) -> Path:
    root = validate_game_root(game_root)
    target = (Path(game_root) / OVERLAY_REL).resolve()
    custom_root = (root / "tf/custom").resolve()
    if not target.is_relative_to(custom_root) or target == custom_root:
        raise ValueError(f"overlay path is outside tf/custom: {target}")
    return target


def collect_install_items(*, output_root: str | Path = ROOT / "output",
                          require_complete: bool = False) -> tuple[list[EmitItem], dict]:
    entries = path_map.build_path_map(output_root=output_root)
    items: list[EmitItem] = []
    missing: list[Path] = []
    translate_available = 0
    for entry in entries:
        if entry.verdict == "drop":
            continue
        if entry.verdict != "translate":
            raise ValueError(f"unknown mapping verdict for install: {entry.verdict}")
        relative = PurePosixPath(entry.sound_rel_path)
        if ("\\" in entry.sound_rel_path or relative.is_absolute()
                or relative.parts[:2] != ("sound", "vo")
                or any(part in ("", ".", "..") for part in relative.parts)):
            raise ValueError(f"unsafe overlay path: {entry.sound_rel_path}")
        try:
            output_stat = entry.output_path.lstat()
        except OSError:
            output_stat = None
        if (output_stat is not None and stat.S_ISREG(output_stat.st_mode)
                and output_stat.st_size > 0):
            items.append(EmitItem(source_path=entry.output_path,
                                  overlay_rel_path=entry.sound_rel_path))
            translate_available += 1
        else:
            missing.append(entry.output_path)
    if require_complete and missing:
        raise FileNotFoundError(
            f"{len(missing)} of {EXPECTED_FILES} expected output files are missing; "
            f"first missing path: {missing[0]}")
    coverage = {
        "total_expected": EXPECTED_FILES,
        "available": len(items),
        "missing": EXPECTED_FILES - len(items),
        "carry_available": 0,
        "dropped_nonverbal": sum(entry.verdict == "drop" for entry in entries),
        "translate_available": translate_available,
    }
    return items, coverage


def stock_vpk_fingerprint(game_root: str | Path) -> dict:
    tf_root = Path(game_root) / "tf"
    files = []
    for path in sorted(tf_root.glob("*.vpk")):
        stat = path.stat()
        files.append((path.name, stat.st_size, stat.st_mtime_ns))
    return {"count": len(files), "files": tuple(files)}


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _manifest_lines(items: list[EmitItem]) -> list[str]:
    rows = ["overlay_rel_path\tbytes\tsha256"]
    for item in sorted(items, key=lambda value: value.overlay_rel_path):
        source = Path(item.source_path)
        rows.append(f"{item.overlay_rel_path}\t{source.stat().st_size}\t{_sha256(source)}")
    return rows


def _write_manifest(items: list[EmitItem], target: Path) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    staged = target.with_name(f"{target.name}.staging")
    try:
        staged.write_text("\n".join(_manifest_lines(items)) + "\n", encoding="utf-8")
        os.replace(staged, target)
    finally:
        staged.unlink(missing_ok=True)


def _orphans(items: list[EmitItem], overlay: Path) -> list[Path]:
    voice_root = overlay / "sound/vo"
    if not voice_root.is_dir():
        return []
    expected = {PurePosixPath(item.overlay_rel_path).as_posix() for item in items}
    found = []
    for parent, dirs, files in os.walk(voice_root, followlinks=False):
        base = Path(parent)
        dirs[:] = [name for name in dirs if not (base / name).is_symlink()]
        for filename in files:
            file_path = base / filename
            relative = file_path.relative_to(overlay).as_posix()
            if relative not in expected:
                found.append(file_path)
    return found


def _prune_empty_dirs(path: Path, stop: Path) -> None:
    current = path
    while current != stop and current.is_relative_to(stop):
        try:
            current.rmdir()
        except OSError:
            break
        current = current.parent


def _record(event: str, **fields: object) -> None:
    detail = " ".join(f"{key}={value}" for key, value in fields.items())
    with (ROOT / "log.txt").open("a", encoding="utf-8") as handle:
        handle.write(f"[{datetime.now(timezone.utc).isoformat()}] [install-dub] "
                     f"[INSTALL] [INFO] event={event} {detail}\n")


def install_overlay(*, output_root: str | Path = ROOT / "output",
                    game_root: str | Path = DEFAULT_GAME_ROOT,
                    require_complete: bool = False,
                    dry_run: bool = False) -> dict:
    game = validate_game_root(game_root)
    before_vpk = stock_vpk_fingerprint(game)
    items, coverage = collect_install_items(output_root=output_root,
                                            require_complete=require_complete)
    target_overlay = overlay_root(game)
    validate_overlay_targets(items, target_overlay)
    orphans = _orphans(items, target_overlay)
    if dry_run:
        expected = {PurePosixPath(item.overlay_rel_path).as_posix(): item
                    for item in items}
        wrote = kept = 0
        for relative, item in expected.items():
            target = target_overlay / relative
            if (target.is_file() and target.stat().st_size == Path(item.source_path).stat().st_size
                    and _sha256(target) == _sha256(Path(item.source_path))):
                kept += 1
            else:
                wrote += 1
        return {"dry_run": True, "overlay_root": str(target_overlay),
                "coverage": coverage, "wrote": wrote, "kept": kept,
                "orphans_to_remove": len(orphans)}

    voice_root = target_overlay / "sound/vo"
    for orphan in orphans:
        orphan.unlink()
        _prune_empty_dirs(orphan.parent, voice_root)
    emit_result = emit_overlay(items, target_overlay)
    _write_manifest(items, target_overlay / "tf2hu_manifest.tsv")
    problems = verify_overlay(items, target_overlay)
    if problems:
        raise RuntimeError("overlay verification failed: " + "; ".join(problems))
    if stock_vpk_fingerprint(game) != before_vpk:
        raise RuntimeError("stock VPK fingerprint changed during overlay installation")
    _record("install", available=coverage["available"], wrote=emit_result["wrote"],
            kept=emit_result["kept"], overlay=target_overlay)
    return {"dry_run": False, "overlay_root": str(target_overlay),
            "coverage": coverage, "emit": emit_result,
            "orphans_removed": len(orphans), "problems": []}


def verify_installation(*, output_root: str | Path = ROOT / "output",
                        game_root: str | Path = DEFAULT_GAME_ROOT,
                        require_complete: bool = False) -> dict:
    game = validate_game_root(game_root)
    items, coverage = collect_install_items(output_root=output_root,
                                            require_complete=require_complete)
    overlay = overlay_root(game)
    problems = verify_overlay(items, overlay)
    manifest = overlay / "tf2hu_manifest.tsv"
    try:
        actual = manifest.read_text(encoding="utf-8").splitlines()
    except OSError as error:
        problems.append(f"missing or unreadable manifest: {error}")
    else:
        expected = _manifest_lines(items)
        if actual != expected:
            problems.append("manifest differs from expected overlay files")
    return {"verified_files": len(items), "coverage": coverage,
            "problems": problems}


def uninstall_overlay(*, game_root: str | Path = DEFAULT_GAME_ROOT,
                      dry_run: bool = False) -> dict:
    game = validate_game_root(game_root)
    before_vpk = stock_vpk_fingerprint(game)
    target_overlay = overlay_root(game)
    removed_files = sum(1 for path in target_overlay.rglob("*") if path.is_file()) \
        if target_overlay.exists() else 0
    if not dry_run and target_overlay.exists():
        shutil.rmtree(target_overlay)
        if target_overlay.exists():
            raise RuntimeError(f"overlay remains after uninstall: {target_overlay}")
        if stock_vpk_fingerprint(game) != before_vpk:
            raise RuntimeError("stock VPK fingerprint changed during overlay removal")
    restored = not target_overlay.exists() if not dry_run else None
    _record("uninstall", removed_files=removed_files, overlay=target_overlay,
            dry_run=dry_run)
    return {"dry_run": dry_run, "overlay_root": str(target_overlay),
            "removed_files": removed_files, "restored": restored,
            "stock_vpks_intact": True}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--action", choices=("install", "verify", "uninstall"),
                        default="install")
    parser.add_argument("--game-root", type=Path, default=DEFAULT_GAME_ROOT)
    parser.add_argument("--output-root", type=Path, default=ROOT / "output")
    parser.add_argument("--require-complete", action="store_true")
    parser.add_argument("--dry-run", action="store_true")
    options = parser.parse_args(argv)
    try:
        if options.action == "install":
            result = install_overlay(output_root=options.output_root,
                                     game_root=options.game_root,
                                     require_complete=options.require_complete,
                                     dry_run=options.dry_run)
        elif options.action == "verify":
            result = verify_installation(output_root=options.output_root,
                                         game_root=options.game_root,
                                         require_complete=options.require_complete)
        else:
            result = uninstall_overlay(game_root=options.game_root,
                                       dry_run=options.dry_run)
    except (OSError, ValueError, RuntimeError) as error:
        parser.error(str(error))
    print(result)
    return 0


if __name__ == "__main__":
    sys.exit(main())
