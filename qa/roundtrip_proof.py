"""Verify TF2 source inventories and byte-preserving sandbox overlay round-trips."""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
from pathlib import Path, PurePosixPath
import shutil
import tempfile
import zlib

from srctools.vpk import VPK

from pipeline.audio_mastering import EmitItem, emit_overlay


ROOT = Path(__file__).resolve().parents[1]
DEFAULT_GAME_ROOT = Path("/private/SteamLibrary/steamapps/common/Team Fortress 2")
AUDIO_COUNT = 12728


def _file_fingerprints(path: Path) -> tuple[int, int, str]:
    size = crc = 0
    sha = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            size += len(chunk)
            crc = zlib.crc32(chunk, crc)
            sha.update(chunk)
    return size, crc & 0xFFFFFFFF, sha.hexdigest()


def _manifest(path: Path, expected_header: tuple[str, ...]) -> list[dict[str, str]]:
    with path.open(encoding="utf-8", newline="") as stream:
        reader = csv.DictReader(stream, delimiter="\t")
        if tuple(reader.fieldnames or ()) != expected_header:
            raise ValueError(f"{path}: expected columns {expected_header}")
        return list(reader)


def verify_complete_inventory(*, game_root: str | Path = DEFAULT_GAME_ROOT,
                              input_root: str | Path = ROOT / "input") -> dict:
    game, source = Path(game_root), Path(input_root)
    problems: list[str] = []
    audio_rows = _manifest(ROOT / "mapping/manifest_audio.tsv", ("path", "bytes", "crc32"))
    audio_manifest = {row["path"]: row for row in audio_rows}
    try:
        index = {entry.filename: (entry.size, entry.crc & 0xFFFFFFFF)
                 for entry in VPK(game / "tf/tf2_sound_vo_english_dir.vpk").fileinfos()
                 if entry.filename.startswith("sound/vo/")}
    except OSError as error:
        index = {}
        problems.append(f"cannot read voice VPK: {error}")
    if len(audio_rows) != AUDIO_COUNT:
        problems.append(f"audio manifest has {len(audio_rows)} rows, expected {AUDIO_COUNT}")
    if set(index) != set(audio_manifest):
        problems.append(f"audio manifest/VPK paths differ: manifest={len(audio_manifest)} VPK={len(index)}")
    for rel, row in audio_manifest.items():
        try:
            expected_size, expected_crc = int(row["bytes"]), int(row["crc32"], 16)
        except (KeyError, ValueError) as error:
            problems.append(f"invalid audio manifest row {rel}: {error}")
            continue
        if index.get(rel) != (expected_size, expected_crc):
            problems.append(f"{rel}: manifest size/CRC differs from VPK index")
        path = source / PurePosixPath(rel)
        if not path.is_file():
            problems.append(f"missing extracted audio {rel}")
        elif path.stat().st_size != expected_size:
            problems.append(f"{rel}: extracted size {path.stat().st_size}, expected {expected_size}")

    text_rows = _manifest(ROOT / "mapping/manifest_text.tsv",
                          ("source", "path", "bytes", "crc32"))
    if len(text_rows) != 46:
        problems.append(f"text manifest has {len(text_rows)} rows, expected 46")
    try:
        misc = VPK(game / "tf/tf2_misc_dir.vpk")
        text_index = {entry.filename: (entry.size, entry.crc & 0xFFFFFFFF)
                      for entry in misc.fileinfos()}
    except OSError as error:
        text_index = {}
        problems.append(f"cannot read misc VPK: {error}")
    counts = {"talker_files": 0, "soundscript_files": 0, "resource_files": 0}
    for row in text_rows:
        rel, category = row["path"], row["source"]
        counts["talker_files" if rel.startswith("scripts/talker/") else
               "soundscript_files" if rel.startswith("scripts/") else "resource_files"] += 1
        try:
            expected_size, expected_crc = int(row["bytes"]), int(row["crc32"], 16)
        except (KeyError, ValueError) as error:
            problems.append(f"invalid text manifest row {rel}: {error}")
            continue
        disk_source = game / "tf" / PurePosixPath(rel)
        if category == "vpk":
            actual_index = text_index.get(rel)
            if actual_index != (expected_size, expected_crc):
                problems.append(f"{rel}: text manifest size/CRC differs from VPK index")
        elif category == "disk":
            if not disk_source.is_file():
                problems.append(f"missing live text source {rel}")
            else:
                size, crc, _ = _file_fingerprints(disk_source)
                if (size, crc) != (expected_size, expected_crc):
                    problems.append(f"{rel}: live text source differs from manifest")
        else:
            problems.append(f"{rel}: unknown text source category {category}")
        extracted = source / PurePosixPath(rel)
        if not extracted.is_file():
            problems.append(f"missing extracted text {rel}")
        else:
            size, crc, _ = _file_fingerprints(extracted)
            if (size, crc) != (expected_size, expected_crc):
                problems.append(f"{rel}: extracted text size/CRC differs from manifest")
    return {"ok": not problems, "audio_entries": len(audio_rows),
            "mp3_entries": sum(Path(path).suffix.lower() == ".mp3" for path in audio_manifest),
            "wav_entries": sum(Path(path).suffix.lower() == ".wav" for path in audio_manifest),
            "text_entries": len(text_rows), **counts, "problems": problems}


def _default_sample(root: Path) -> list[str]:
    all_paths = sorted(path.relative_to(root).as_posix() for path in root.rglob("*") if path.is_file())
    if len(all_paths) <= 100:
        return all_paths
    chosen: list[str] = []
    owners = ("scout", "soldier", "pyro", "demoman", "heavy", "engineer", "medic",
              "sniper", "spy", "merasmus", "pauling", "bot_worker", "announcer",
              "sfx", "halloween_boss", "halloween_eyeball", "halloween_merasmus",
              "halloween_mann_brothers", "halloween_bombinomicon", "items", "toughbreak")
    for owner in owners:
        candidate = next((path for path in all_paths
                          if (PurePosixPath(path).parts[0] == owner
                              or (len(PurePosixPath(path).parts) == 1
                                  and PurePosixPath(path).name.startswith(owner + "_")))), None)
        if candidate:
            chosen.append(candidate)
    for extension in (".mp3", ".wav"):
        candidate = next((path for path in all_paths if Path(path).suffix.lower() == extension
                          and path not in chosen), None)
        if candidate:
            chosen.append(candidate)
    for token in ("mvm/", "compmode/", "taunts/", "halloween_"):
        candidate = next((path for path in all_paths if token in path and path not in chosen), None)
        if candidate:
            chosen.append(candidate)
    while len(chosen) < min(100, len(all_paths)):
        chosen.append(all_paths[len(chosen)])
    return sorted(set(chosen))


def _roundtrip(source_root: Path, rel_paths: list[str], staging_dir: str | Path | None) -> dict:
    problems: list[str] = []
    safe_paths = []
    for rel in rel_paths:
        posix = PurePosixPath(rel)
        if posix.is_absolute() or ".." in posix.parts:
            problems.append(f"unsafe relative path: {rel}")
        else:
            safe_paths.append(posix.as_posix())
    if len(set(safe_paths)) != len(safe_paths):
        problems.append("duplicate relative paths supplied")
    staging = Path(staging_dir) if staging_dir else ROOT / "bin/staging"
    staging.mkdir(parents=True, exist_ok=True)
    byte_identical = mismatched = 0
    missing = 0
    with tempfile.TemporaryDirectory(dir=staging) as temporary:
        sandbox = Path(temporary)
        game_tf = sandbox / "game/tf"
        game_tf.mkdir(parents=True)
        (game_tf / "tf2_sound_vo_english_dir.vpk").write_bytes(b"VPK\x00\x00\x00\x00")
        overlay = game_tf / "custom/tf2hu_dub"
        expected = {}
        items = []
        for rel in safe_paths:
            original = source_root / PurePosixPath(rel)
            if not original.is_file():
                problems.append(f"missing source audio {rel}")
                continue
            sandbox_input = sandbox / "output/sound/vo" / PurePosixPath(rel)
            sandbox_input.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(original, sandbox_input)
            expected[rel] = _file_fingerprints(original)
            items.append(EmitItem(sandbox_input, f"sound/vo/{rel}"))
        try:
            emit_overlay(items, overlay)
        except (OSError, ValueError, RuntimeError) as error:
            problems.append(f"overlay install failed: {error}")
        extracted_root = sandbox / "reextracted/sound/vo"
        installed_root = overlay / "sound/vo"
        found = {path.relative_to(installed_root).as_posix(): path
                 for path in installed_root.rglob("*") if path.is_file()} if installed_root.exists() else {}
        if set(found) != set(expected):
            problems.append(f"path set differs: expected={len(expected)} re-extracted={len(found)}")
        for rel, original_fingerprint in expected.items():
            installed = found.get(rel)
            if installed is None:
                missing += 1
                continue
            target = extracted_root / PurePosixPath(rel)
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(installed, target)
            actual = _file_fingerprints(target)
            if actual != original_fingerprint:
                mismatched += 1
                problems.append(f"{rel}: re-extracted size/CRC/SHA-256 differs from source")
            else:
                byte_identical += 1
    return {"ok": not problems, "tested_files": len(rel_paths),
            "byte_identical": byte_identical, "missing": missing,
            "mismatched": mismatched, "problems": problems}


def run_sandbox_roundtrip(*, source_root: str | Path = ROOT / "input",
                          rel_paths: list[str] | None = None,
                          staging_dir: str | Path | None = None) -> dict:
    source = Path(source_root) / "sound/vo"
    paths = rel_paths if rel_paths is not None else _default_sample(source)
    return _roundtrip(source, paths, staging_dir)


def verify_carried_output_roundtrip(*, output_root: str | Path = ROOT / "output",
                                     staging_dir: str | Path | None = None) -> dict:
    """Verify excluded nonverbals never enter the install set or output tree."""
    from mapping.path_map import build_path_map
    from run.install_dub import collect_install_items
    entries = build_path_map(output_root=output_root)
    excluded = {entry.sound_rel_path: entry for entry in entries
                if entry.verdict in ("drop", "carry")}
    items, _ = collect_install_items(output_root=output_root)
    problems = [f"excluded nonverbal in install map: {item.overlay_rel_path}"
                for item in items if item.overlay_rel_path in excluded]
    problems.extend(f"excluded nonverbal in output: {entry.rel_path}"
                    for entry in excluded.values() if entry.output_path.is_file())
    return {"ok": not problems, "tested_files": 0, "byte_identical": 0,
            "missing": 0, "mismatched": 0,
            "carried": sum(entry.verdict == "carry" for entry in entries),
            "dropped": sum(entry.verdict == "drop" for entry in entries),
            "problems": problems}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--inventory", action="store_true")
    group.add_argument("--roundtrip", action="store_true")
    group.add_argument("--all", action="store_true")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    results = {}
    if args.inventory or args.all:
        results["inventory"] = verify_complete_inventory()
    if args.roundtrip or args.all:
        results["sample_roundtrip"] = run_sandbox_roundtrip()
        results["carried_output_roundtrip"] = verify_carried_output_roundtrip()
    ok = all(result["ok"] for result in results.values())
    if args.json:
        print(json.dumps({"ok": ok, **results}, indent=2, ensure_ascii=False))
    else:
        for name, result in results.items():
            print(f"{name}: {'PASS' if result['ok'] else 'FAIL'}")
            print(json.dumps(result, indent=2, ensure_ascii=False))
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
