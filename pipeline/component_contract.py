"""Generic contracts shared by independently composable pipeline components."""

from __future__ import annotations

import csv
import hashlib
import json
import os
from abc import ABC, abstractmethod
from dataclasses import asdict, dataclass
from pathlib import Path


MANIFEST_COLUMNS = (
    "item_id", "speaker_id", "audio_rel_path", "seconds", "mode",
    "source_text", "target_text", "tags", "context_note",
)


@dataclass(frozen=True)
class DatasetRow:
    item_id: str
    speaker_id: str
    audio_rel_path: str
    seconds: float
    mode: str
    source_text: str = ""
    target_text: str = ""
    tags: str = ""
    context_note: str = ""

    def problems(self) -> list[str]:
        errors = [f"{field} must not be empty" for field in
                  ("item_id", "speaker_id", "audio_rel_path")
                  if not getattr(self, field).strip()]
        if not self.seconds > 0:
            errors.append("seconds must be greater than zero")
        if self.mode not in ("translate", "carry"):
            errors.append("mode must be 'translate' or 'carry'")
        if self.mode == "translate" and not self.source_text.strip():
            errors.append("translate mode requires source_text")
        return errors


def _canonical_rows(rows: list[DatasetRow]) -> bytes:
    payload = [asdict(row) for row in sorted(rows, key=lambda row: row.item_id)]
    return json.dumps(payload, ensure_ascii=False, sort_keys=True,
                      separators=(",", ":"), allow_nan=False).encode("utf-8")


def manifest_fingerprint(rows: list[DatasetRow]) -> str:
    return hashlib.sha256(_canonical_rows(rows)).hexdigest()


def write_dataset_manifest(rows: list[DatasetRow], path: str | Path) -> str:
    for row in rows:
        problems = row.problems()
        if problems:
            raise ValueError(f"{row.item_id or '<empty item>'}: {'; '.join(problems)}")
    destination = Path(path)
    destination.parent.mkdir(parents=True, exist_ok=True)
    staging = destination.with_name(destination.name + ".staging")
    try:
        with staging.open("w", encoding="utf-8", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=MANIFEST_COLUMNS,
                                    delimiter="\t", lineterminator="\n")
            writer.writeheader()
            for row in sorted(rows, key=lambda entry: entry.item_id):
                values = asdict(row)
                values["seconds"] = repr(row.seconds)
                writer.writerow(values)
        data = staging.read_bytes()
        os.replace(staging, destination)
        return hashlib.sha256(data).hexdigest()
    finally:
        if staging.exists():
            staging.unlink()


def load_dataset_manifest(path: str | Path) -> list[DatasetRow]:
    with Path(path).open("r", encoding="utf-8", newline="") as stream:
        reader = csv.DictReader(stream, delimiter="\t")
        if tuple(reader.fieldnames or ()) != MANIFEST_COLUMNS:
            raise ValueError("manifest columns do not match the required schema")
        result = []
        for line_number, values in enumerate(reader, start=2):
            try:
                row = DatasetRow(**{**values, "seconds": float(values["seconds"])})
            except (TypeError, ValueError) as error:
                raise ValueError(f"invalid manifest row at line {line_number}: {error}") from error
            problems = row.problems()
            if problems:
                raise ValueError(f"invalid manifest row at line {line_number}: {'; '.join(problems)}")
            result.append(row)
    return result


@dataclass(frozen=True)
class ComponentSpec:
    name: str
    version: str
    parameters: dict

    def fingerprint(self) -> str:
        encoded = json.dumps((self.name, self.version, self.parameters),
                             ensure_ascii=False, sort_keys=True,
                             separators=(",", ":"), allow_nan=False).encode("utf-8")
        return hashlib.sha256(encoded).hexdigest()


class PipelineComponent(ABC):
    spec: ComponentSpec

    @abstractmethod
    def validate_inputs(self, inputs: object) -> list[str]:
        raise NotImplementedError

    @abstractmethod
    def run(self, inputs: object) -> object:
        raise NotImplementedError
