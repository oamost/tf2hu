"""Deterministic bridge from source audio identities to output/install paths."""

from __future__ import annotations

import csv
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path, PurePosixPath
import zlib

from mapping import roster
from mapping.build_lines import build

ROOT = Path(__file__).resolve().parent.parent
OVERLAY_SUBDIR = "tf/custom/tf2hu_dub"


@dataclass(frozen=True)
class PathEntry:
    rel_path: str
    sound_rel_path: str
    input_path: Path
    output_path: Path
    install_rel_path: str
    container: str
    speaker: str
    verdict: str
    line_id: str
    source_bytes: int
    source_crc32: str
    seconds: float


@lru_cache(maxsize=1)
def _catalogue() -> tuple[tuple[str, str, str, int, str, float], ...]:
    manifest_path = ROOT / "mapping/manifest_audio.tsv"
    manifest: dict[str, tuple[int, str]] = {}
    with manifest_path.open(encoding="utf-8", newline="") as handle:
        for row in csv.DictReader(handle, delimiter="\t"):
            manifest[row["path"]] = (int(row["bytes"]), row["crc32"].lower())

    line_rows = {row["id"]: row for row in build()}
    line_by_path = line_rows
    translated: dict[str, tuple[str, str, float]] = {}
    for corpus in sorted((ROOT / "translation").glob("*.tsv")):
        with corpus.open(encoding="utf-8", newline="") as handle:
            for row in csv.DictReader(handle, delimiter="\t"):
                translated[row["path"]] = (row["id"], corpus.stem, float(
                    line_rows[row["path"]]["seconds"]
                ))

    catalog = []
    for sound_path, (size, crc) in sorted(manifest.items()):
        parts = PurePosixPath(sound_path).parts
        if len(parts) < 3 or parts[:2] != ("sound", "vo"):
            raise ValueError(f"manifest audio path is outside sound/vo: {sound_path}")
        rel_path = PurePosixPath(*parts[2:]).as_posix()
        row = line_by_path.get(rel_path)
        if row is None:
            raise ValueError(f"audio path missing from line catalogue: {rel_path}")
        translated_row = translated.get(rel_path)
        verdict = row["verdict"]
        if verdict == "translate":
            if translated_row is None:
                raise ValueError(f"translation missing for {rel_path}")
            line_id = translated_row[0]
        elif verdict == "carry":
            line_id = ""
        else:
            raise ValueError(f"unresolved line verdict {verdict!r}: {rel_path}")
        catalog.append((rel_path, sound_path, row["speaker"], size, crc,
                        float(row["seconds"]), verdict, line_id,
                        PurePosixPath(rel_path).suffix[1:].lower()))
    return tuple(catalog)


def build_path_map(*, input_root: str | Path = ROOT / "input",
                   output_root: str | Path = ROOT / "output") -> list[PathEntry]:
    input_root, output_root = Path(input_root), Path(output_root)
    return [PathEntry(
        rel_path=rel, sound_rel_path=sound,
        input_path=input_root / sound, output_path=output_root / sound,
        install_rel_path=f"{OVERLAY_SUBDIR}/{sound}", container=container,
        speaker=speaker, verdict=verdict, line_id=line_id,
        source_bytes=size, source_crc32=crc, seconds=seconds,
    ) for rel, sound, speaker, size, crc, seconds, verdict, line_id, container
        in _catalogue()]


def by_line_id(*, input_root: str | Path = ROOT / "input",
               output_root: str | Path = ROOT / "output") -> dict[str, PathEntry]:
    return {entry.line_id: entry for entry in build_path_map(
        input_root=input_root, output_root=output_root) if entry.line_id}


def by_rel_path(*, input_root: str | Path = ROOT / "input",
                output_root: str | Path = ROOT / "output") -> dict[str, PathEntry]:
    return {entry.rel_path: entry for entry in build_path_map(
        input_root=input_root, output_root=output_root)}


def install_target(entry: PathEntry, game_root: str | Path) -> Path:
    return Path(game_root) / entry.install_rel_path


def audit_path_map(entries: list[PathEntry] | None = None) -> list[str]:
    entries = build_path_map() if entries is None else entries
    problems: list[str] = []
    if len(entries) != 12728:
        problems.append(f"entry count: expected 12728, got {len(entries)}")
    for verdict, expected in (("translate", 12006), ("carry", 722)):
        count = sum(entry.verdict == verdict for entry in entries)
        if count != expected:
            problems.append(f"{verdict} count: expected {expected}, got {count}")
    for container, expected in (("mp3", 12668), ("wav", 60)):
        count = sum(entry.container == container for entry in entries)
        if count != expected:
            problems.append(f"{container} count: expected {expected}, got {count}")
    for label, values in (
        ("rel_path", [entry.rel_path for entry in entries]),
        ("output_path", [entry.output_path for entry in entries]),
        ("install_rel_path", [entry.install_rel_path for entry in entries]),
        ("line_id", [entry.line_id for entry in entries if entry.verdict == "translate"]),
    ):
        if len(set(values)) != len(values):
            problems.append(f"duplicate {label}")
    for entry in entries:
        if entry.input_path.suffix.lower() != entry.output_path.suffix.lower():
            problems.append(f"input/output extension mismatch: {entry.rel_path}")
        parts = PurePosixPath(entry.install_rel_path).parts
        if (not entry.install_rel_path.startswith(f"{OVERLAY_SUBDIR}/sound/vo/")
                or ".." in parts):
            problems.append(f"invalid install path: {entry.install_rel_path}")
    return problems
