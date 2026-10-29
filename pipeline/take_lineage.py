"""Versioned, content-bound lineage records for synthesis attempts and stages.

This module is deliberately game- and engine-agnostic: callers supply the
component name, stage name and version.  A record never carries audio bytes,
only measured hashes, byte counts and a reference to the runner-owned artifact.

Two record kinds exist:

* :class:`AttemptRecord` — one actual generation attempt, including its
  effective request identity, actual seed, part, completion/failure status and
  the hash of the produced artifact (when the artifact exists).
* :class:`StageRecord` — one pipeline stage (raw synthesis, conversion, ...),
  including the actual options used and content-bound input/output identities.

Unknown historical values are represented as ``None``; a record with
``status == "unknown"`` may not claim an output identity it never measured.
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, field, fields
from pathlib import Path
from typing import Any

LINEAGE_VERSION = 1
SCHEMA = f"take_lineage/{LINEAGE_VERSION}"
STATUSES = ("complete", "failed", "skipped", "unknown")
_HASH_RE = re.compile(r"^[0-9a-f]{64}$")


def canonical_json(value: Any) -> str:
    """Byte-stable JSON for hashing and round-trip evidence."""
    return json.dumps(_plain(value), ensure_ascii=False, sort_keys=True,
                      separators=(",", ":"), allow_nan=False)


def sha256_json(value: Any) -> str:
    return hashlib.sha256(canonical_json(value).encode("utf-8")).hexdigest()


def aggregate_request_identity(request_sha256s: list[str]) -> str:
    """Hash the ordered selected per-request identities of one produced line.

    The raw post-concatenation stage uses this: chunk order is speaking order,
    so the same set of request identities in a different order is a different
    aggregate identity.  An empty aggregate is rejected rather than invented.
    """
    values = list(request_sha256s)
    if not values:
        raise ValueError("at least one request identity is required")
    for value in values:
        _check_hash("request identity", value)
    return sha256_json(values)


@dataclass(frozen=True)
class ArtifactEvidence:
    """A measured file identity: content hash plus byte count."""

    sha256: str
    bytes: int


def artifact_evidence(path: str | Path | None) -> ArtifactEvidence | None:
    """Measure a file, or return ``None`` when there are no bytes to measure."""
    if path is None:
        return None
    target = Path(path)
    if not target.is_file():
        return None
    digest = hashlib.sha256()
    size = 0
    with target.open("rb") as source:
        for block in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(block)
            size += len(block)
    return ArtifactEvidence(digest.hexdigest(), size)


def _plain(value: Any) -> Any:
    if hasattr(value, "__dataclass_fields__"):
        return {item.name: _plain(getattr(value, item.name))
                for item in fields(value)}
    if isinstance(value, Path):
        return str(value)
    if isinstance(value, dict):
        return {str(key): _plain(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_plain(item) for item in value]
    return value


def _check_hash(name: str, value: str | None) -> None:
    if value is not None and not (isinstance(value, str) and _HASH_RE.match(value)):
        raise ValueError(f"{name} must be a lowercase SHA-256 hex digest or None")


def _check_bytes(name: str, value: int | None) -> None:
    if value is not None and (type(value) is not int or value < 0):
        raise ValueError(f"{name} must be a non-negative integer or None")


def _check_seed(value: int | None) -> None:
    if value is not None and (type(value) is not int or not 0 <= value <= 2**32 - 1):
        raise ValueError("seed must be an integer between 0 and 4294967295 or None")


def _jsonable(name: str, value: Any) -> None:
    try:
        json.dumps(value, sort_keys=True, ensure_ascii=False, allow_nan=False)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{name} must be JSON-serialisable") from exc


@dataclass(frozen=True)
class ReferenceEvidence:
    """One ordered reference: text identity plus the bytes handed to the engine."""

    index: int
    text_sha256: str
    audio_sha256: str
    audio_bytes: int

    def problems(self) -> list[str]:
        issues = []
        if type(self.index) is not int or self.index < 0:
            issues.append("index must be a non-negative integer")
        for name in ("text_sha256", "audio_sha256"):
            try:
                _check_hash(name, getattr(self, name))
            except ValueError as exc:
                issues.append(str(exc))
        if type(self.audio_bytes) is not int or self.audio_bytes < 0:
            issues.append("audio_bytes must be a non-negative integer")
        return issues


def reference_evidence(index: int, text: str, audio: bytes) -> ReferenceEvidence:
    """Build reference evidence from the actual text and audio bytes."""
    if not isinstance(text, str):
        raise ValueError("reference text must be a string")
    if not isinstance(audio, (bytes, bytearray)):
        raise ValueError("reference audio must be bytes")
    record = ReferenceEvidence(index=index,
                               text_sha256=hashlib.sha256(text.encode("utf-8")).hexdigest(),
                               audio_sha256=hashlib.sha256(bytes(audio)).hexdigest(),
                               audio_bytes=len(audio))
    if record.problems():
        raise ValueError("; ".join(record.problems()))
    return record


def _reference_from_dict(data: dict) -> ReferenceEvidence:
    return ReferenceEvidence(index=int(data["index"]),
                             text_sha256=str(data["text_sha256"]),
                             audio_sha256=str(data["audio_sha256"]),
                             audio_bytes=int(data["audio_bytes"]))


@dataclass(frozen=True)
class RequestEvidence:
    """Content-bound identity of one effective engine request.

    ``identity_sha256`` excludes path-only fields (reference paths and output
    path) so equal reference bytes and text produce an equal identity.  The
    path-bearing serialized request is hashed separately when supplied.
    """

    task: str
    text: str
    options: dict
    references: tuple[ReferenceEvidence, ...]
    identity_sha256: str
    serialized_sha256: str | None = None

    def problems(self) -> list[str]:
        issues = []
        if not isinstance(self.task, str) or not self.task:
            issues.append("task must not be empty")
        if not isinstance(self.text, str) or not self.text:
            issues.append("text must not be empty")
        if not isinstance(self.options, dict):
            issues.append("options must be a mapping")
        if not isinstance(self.references, tuple):
            issues.append("references must be an ordered tuple")
        for expected, reference in enumerate(self.references):
            if reference.index != expected:
                issues.append("references must be ordered without gaps")
            issues.extend(reference.problems())
        for name in ("identity_sha256", "serialized_sha256"):
            try:
                _check_hash(name, getattr(self, name))
            except ValueError as exc:
                issues.append(str(exc))
        return issues


def request_evidence(*, task: str, text: str, options: dict | None = None,
                     references: tuple[ReferenceEvidence, ...] = (),
                     serialized: Any = None) -> RequestEvidence:
    """Build and validate a request identity from the actual effective request."""
    options = dict(options or {})
    projected = {key: value for key, value in options.items()
                 if key not in ("multi_reference_cond", "output_path")}
    document = {"task": task, "text": text, "options": projected,
                "references": [{"index": item.index,
                                "text_sha256": item.text_sha256,
                                "audio_sha256": item.audio_sha256,
                                "audio_bytes": item.audio_bytes}
                               for item in references]}
    record = RequestEvidence(
        task=task, text=text, options=options, references=tuple(references),
        identity_sha256=sha256_json(document),
        serialized_sha256=None if serialized is None else sha256_json(serialized))
    if record.problems():
        raise ValueError("; ".join(record.problems()))
    _jsonable("options", record.options)
    return record


def _request_from_dict(data: dict) -> RequestEvidence:
    return RequestEvidence(
        task=str(data["task"]), text=str(data["text"]),
        options=dict(data.get("options") or {}),
        references=tuple(_reference_from_dict(item)
                         for item in data.get("references") or ()),
        identity_sha256=str(data["identity_sha256"]),
        serialized_sha256=data.get("serialized_sha256"))


@dataclass(frozen=True)
class StageRecord:
    """One producer stage with actual options and content-bound identities."""

    stage: str
    component: str
    component_version: str
    status: str
    options: dict | None = None
    seed: int | None = None
    input_sha256: str | None = None
    input_bytes: int | None = None
    output_sha256: str | None = None
    output_bytes: int | None = None
    artifact: str | None = None
    request_sha256: str | None = None
    detail: dict = field(default_factory=dict)

    def problems(self) -> list[str]:
        issues = []
        for name in ("stage", "component", "component_version"):
            if not isinstance(getattr(self, name), str) or not getattr(self, name).strip():
                issues.append(f"{name} must not be empty")
        if self.status not in STATUSES:
            issues.append(f"status must be one of {', '.join(STATUSES)}")
        if self.options is not None and not isinstance(self.options, dict):
            issues.append("options must be a mapping or None")
        for name, value in (("options", self.options), ("detail", self.detail)):
            if value is not None:
                try:
                    _jsonable(name, value)
                except ValueError as exc:
                    issues.append(str(exc))
        try:
            _check_seed(self.seed)
        except ValueError as exc:
            issues.append(str(exc))
        for name in ("input_sha256", "output_sha256", "request_sha256"):
            try:
                _check_hash(name, getattr(self, name))
            except ValueError as exc:
                issues.append(str(exc))
        for name in ("input_bytes", "output_bytes"):
            try:
                _check_bytes(name, getattr(self, name))
            except ValueError as exc:
                issues.append(str(exc))
        if self.output_bytes is not None and self.output_sha256 is None:
            issues.append("output_bytes requires output_sha256")
        if self.status == "complete":
            if self.input_sha256 is None:
                issues.append("a complete stage requires an input identity")
            if self.output_sha256 is None or self.output_bytes is None:
                issues.append("a complete stage requires measured output bytes")
            if self.artifact is None:
                issues.append("a complete stage requires an artifact reference")
        if self.status == "unknown":
            if self.output_sha256 is not None or self.output_bytes is not None:
                issues.append("an unknown stage may not claim output bytes")
            if self.seed is not None or self.options is not None:
                issues.append("an unknown stage may not invent seed/options")
        if self.status == "skipped":
            if self.output_sha256 is not None or self.output_bytes is not None:
                issues.append("a skipped stage produced no output")
        return issues


def stage_record(**values: Any) -> StageRecord:
    record = StageRecord(**values)
    issues = record.problems()
    if issues:
        raise ValueError("; ".join(issues))
    return record


def unknown_stage(*, stage: str, component: str, component_version: str,
                  input_sha256: str | None = None,
                  request_sha256: str | None = None,
                  detail: dict | None = None) -> StageRecord:
    """An explicitly unknown historical stage: no invented bytes, seed or options."""
    return stage_record(stage=stage, component=component,
                        component_version=component_version, status="unknown",
                        input_sha256=input_sha256, request_sha256=request_sha256,
                        detail=detail or {"reason": "historical stage unavailable"})


def _stage_from_dict(data: dict) -> StageRecord:
    record = StageRecord(
        stage=str(data["stage"]), component=str(data["component"]),
        component_version=str(data["component_version"]), status=str(data["status"]),
        options=(None if data.get("options") is None else dict(data["options"])),
        seed=data.get("seed"), input_sha256=data.get("input_sha256"),
        input_bytes=data.get("input_bytes"), output_sha256=data.get("output_sha256"),
        output_bytes=data.get("output_bytes"), artifact=data.get("artifact"),
        request_sha256=data.get("request_sha256"),
        detail=dict(data.get("detail") or {}))
    issues = record.problems()
    if issues:
        raise ValueError("; ".join(issues))
    return record


@dataclass(frozen=True)
class BatchRecord:
    """One generation batch and its parentage in a retry split tree.

    A batch is the caller's durable claim about *why* a group of attempts
    exists: a whole take (part 1 of 1) or one part of a parent batch split into
    several retries. ``parent_batch_id`` is the only lineage edge, so a failed
    parent can be reopened and its children listed without guessing from names
    or timestamps.
    """

    batch_id: str
    take_id: str
    status: str
    part: int = 1
    part_count: int = 1
    parent_batch_id: str | None = None
    request_sha256: str | None = None
    detail: dict = field(default_factory=dict)

    def problems(self) -> list[str]:
        issues = []
        for name in ("batch_id", "take_id"):
            value = getattr(self, name)
            if not isinstance(value, str) or not value.strip():
                issues.append(f"{name} must not be empty")
        if self.status not in STATUSES:
            issues.append(f"status must be one of {', '.join(STATUSES)}")
        if type(self.part) is not int or self.part < 1:
            issues.append("part must be a positive integer")
        if type(self.part_count) is not int or self.part_count < 1:
            issues.append("part_count must be a positive integer")
        elif type(self.part) is int and self.part > self.part_count:
            issues.append("part may not exceed part_count")
        if self.parent_batch_id is not None:
            if not isinstance(self.parent_batch_id, str) or not self.parent_batch_id.strip():
                issues.append("parent_batch_id must be a non-empty string or None")
            elif self.parent_batch_id == self.batch_id:
                issues.append("a batch cannot be its own parent")
        try:
            _check_hash("request_sha256", self.request_sha256)
        except ValueError as exc:
            issues.append(str(exc))
        try:
            _jsonable("detail", self.detail)
        except ValueError as exc:
            issues.append(str(exc))
        if self.status == "unknown" and self.request_sha256 is not None:
            issues.append("an unknown batch may not claim a request identity")
        return issues


def batch_record(**values: Any) -> BatchRecord:
    record = BatchRecord(**values)
    issues = record.problems()
    if issues:
        raise ValueError("; ".join(issues))
    return record


def batch_to_dict(record: BatchRecord) -> dict:
    """Serialise a batch record together with the contract schema version."""
    if not isinstance(record, BatchRecord):
        raise TypeError("record must be a BatchRecord")
    data = _plain(record)
    data["schema"] = SCHEMA
    return data


def batch_from_dict(data: dict) -> BatchRecord:
    """Rebuild and validate a batch record; raises ``ValueError`` when it lies."""
    if not isinstance(data, dict):
        raise ValueError("record must be a mapping")
    if data.get("schema", SCHEMA) != SCHEMA:
        raise ValueError(f"unsupported lineage schema: {data.get('schema')}")
    record = BatchRecord(
        batch_id=str(data["batch_id"]), take_id=str(data["take_id"]),
        status=str(data["status"]), part=int(data.get("part", 1)),
        part_count=int(data.get("part_count", 1)),
        parent_batch_id=data.get("parent_batch_id"),
        request_sha256=data.get("request_sha256"),
        detail=dict(data.get("detail") or {}))
    issues = record.problems()
    if issues:
        raise ValueError("; ".join(issues))
    return record


@dataclass(frozen=True)
class AttemptRecord:
    """One actual generation attempt, including its failed artifact if any."""

    component: str
    component_version: str
    stage: str
    status: str
    outcome: str
    attempt: int
    seed: int | None
    part: int
    part_count: int
    request: RequestEvidence | None
    output_sha256: str | None = None
    output_bytes: int | None = None
    artifact: str | None = None
    selected: bool = False
    failure: str | None = None
    options: dict | None = None
    detail: dict = field(default_factory=dict)

    def problems(self) -> list[str]:
        issues = []
        for name in ("component", "component_version", "stage", "outcome"):
            if not isinstance(getattr(self, name), str) or not getattr(self, name).strip():
                issues.append(f"{name} must not be empty")
        if self.status not in STATUSES:
            issues.append(f"status must be one of {', '.join(STATUSES)}")
        if type(self.attempt) is not int or self.attempt < 0:
            issues.append("attempt must be a non-negative integer")
        if type(self.part) is not int or self.part < 1:
            issues.append("part must be a positive integer")
        if type(self.part_count) is not int or self.part_count < 1:
            issues.append("part_count must be a positive integer")
        elif self.part > self.part_count:
            issues.append("part may not exceed part_count")
        try:
            _check_seed(self.seed)
        except ValueError as exc:
            issues.append(str(exc))
        try:
            _check_hash("output_sha256", self.output_sha256)
        except ValueError as exc:
            issues.append(str(exc))
        try:
            _check_bytes("output_bytes", self.output_bytes)
        except ValueError as exc:
            issues.append(str(exc))
        try:
            _jsonable("detail", self.detail)
        except ValueError as exc:
            issues.append(str(exc))
        if self.options is not None:
            if not isinstance(self.options, dict):
                issues.append("options must be a mapping or None")
            else:
                try:
                    _jsonable("options", self.options)
                except ValueError as exc:
                    issues.append(str(exc))
        if self.request is not None:
            issues.extend(self.request.problems())
        elif self.status in ("complete", "failed"):
            issues.append("a produced or failed attempt requires a request identity")
        if self.output_bytes is not None and self.output_sha256 is None:
            issues.append("output_bytes requires output_sha256")
        if self.status == "complete":
            if self.output_sha256 is None or self.output_bytes is None:
                issues.append("a complete attempt requires measured output bytes")
            if self.artifact is None:
                issues.append("a complete attempt requires an artifact reference")
        if self.status == "unknown":
            if self.output_sha256 is not None or self.output_bytes is not None:
                issues.append("an unknown attempt may not claim output bytes")
        if self.selected and self.status != "complete":
            issues.append("only a complete attempt can be selected")
        if self.status == "failed" and not self.failure:
            issues.append("a failed attempt requires a failure reason")
        return issues


def attempt_record(**values: Any) -> AttemptRecord:
    record = AttemptRecord(**values)
    issues = record.problems()
    if issues:
        raise ValueError("; ".join(issues))
    return record


def _attempt_from_dict(data: dict) -> AttemptRecord:
    request = data.get("request")
    record = AttemptRecord(
        component=str(data["component"]),
        component_version=str(data["component_version"]),
        stage=str(data["stage"]), status=str(data["status"]),
        outcome=str(data["outcome"]), attempt=int(data["attempt"]),
        seed=data.get("seed"), part=int(data["part"]),
        part_count=int(data["part_count"]),
        request=None if request is None else _request_from_dict(request),
        output_sha256=data.get("output_sha256"),
        output_bytes=data.get("output_bytes"), artifact=data.get("artifact"),
        selected=bool(data.get("selected", False)), failure=data.get("failure"),
        options=(None if data.get("options") is None else dict(data["options"])),
        detail=dict(data.get("detail") or {}))
    issues = record.problems()
    if issues:
        raise ValueError("; ".join(issues))
    return record


def record_to_dict(record: StageRecord | AttemptRecord) -> dict:
    """Serialise a record together with its contract schema version."""
    if not isinstance(record, (StageRecord, AttemptRecord)):
        raise TypeError("record must be a StageRecord or AttemptRecord")
    data = _plain(record)
    data["schema"] = SCHEMA
    return data


def record_from_dict(data: dict) -> StageRecord | AttemptRecord:
    """Rebuild and validate a record; raises ``ValueError`` when it lies."""
    if not isinstance(data, dict):
        raise ValueError("record must be a mapping")
    schema = data.get("schema", SCHEMA)
    if schema != SCHEMA:
        raise ValueError(f"unsupported lineage schema: {schema}")
    if "part_count" in data:
        return _attempt_from_dict(data)
    return _stage_from_dict(data)


stage_to_dict = record_to_dict
attempt_to_dict = record_to_dict


def stage_from_dict(data: dict) -> StageRecord:
    record = record_from_dict(data)
    if not isinstance(record, StageRecord):
        raise ValueError("not a stage record")
    return record


def attempt_from_dict(data: dict) -> AttemptRecord:
    record = record_from_dict(data)
    if not isinstance(record, AttemptRecord):
        raise ValueError("not an attempt record")
    return record
