"""Isolate pretrained candidates from canonical models until validation passes.

Training and validation are separate operations so an interrupted ASR gate never
requires repeating expensive, already-completed training. Provenance and the
gate are bound to the candidate's content hash and training identity.
"""

from __future__ import annotations

import argparse
import ast
from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import time

from run.rvc_train import dataset_hash, file_hash


ROOT = Path(__file__).resolve().parents[1]
PRETRAINED = ROOT / "thirdparty/rvc/assets/pretrained_v2"
PINNED = {
    "f0G48k.pth": "b5d51f589cc3632d4eae36a315b4179397695042edc01d15312e1bddc2b764a4",
    "f0D48k.pth": "2269b73c7a4cf34da09aea99274dabf99b2ddb8a42cbfb065fb3c0aa9a2fc748",
}
PARAMETERS = {"epochs": 40, "batch": 32, "save_every": 10,
              "cache_gpu": 1, "rate": "48k", "version": "v2", "f0": 1}
GATE_CLIP_MANIFESTS = {"pyro": ROOT / "mapping/rvc_pyro_gate.tsv"}
LEGACY_MIGRATION_VERSION = 1
DEFAULT_MIGRATION_PATH = ROOT / "state/rvc_legacy_migration.json"
SMALL_FILE_LIMIT = 1 << 20
# The document version above is the file format and stays 1 so existing records
# remain readable. The per-entry fingerprint scheme is versioned separately: v1
# entries were written before member-level content hashing existed, v2 entries
# hash every regular member byte and are the only ones treated as content proof.
FINGERPRINT_SCHEME = "tf2hu-rvc-artifact"
FINGERPRINT_VERSION = 2
FINGERPRINT_HEADER = b"rvc-artifact-v2\0"
READ_CHUNK = 1 << 20
ARTIFACT_KINDS = frozenset({"experiment", "export", "installed-model", "candidate"})
SPEAKER_PATTERN = re.compile(r"[a-z][a-z0-9_-]*\Z")
DEFAULT_EXPERIMENT_ROOT = ROOT / "thirdparty/rvc/logs"
DEFAULT_EXPORT_ROOT = ROOT / "thirdparty/rvc/assets/weights"
EVALUATION_ENVIRONMENT = ("CUDA_VISIBLE_DEVICES", "RVC_CUDA_GRAPH",
                          "RVC_CUDA_GRAPH_MAX_CACHE", "PYTORCH_CUDA_ALLOC_CONF",
                          "PYTORCH_ALLOC_CONF")


def write_record(path: Path, record: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    partial = path.with_name(path.name + ".partial")
    partial.write_text(json.dumps(record, sort_keys=True, allow_nan=False) + "\n")
    partial.replace(path)


def checked_record(directory: Path) -> dict:
    record = json.loads((directory / "provenance.txt").read_text())
    if record.get("model_hash") != file_hash(directory / "model.pth"):
        raise ValueError(f"model hash differs from provenance: {directory}")
    if not record.get("dataset_hash"):
        raise ValueError(f"dataset hash missing: {directory}")
    return record


def training_identity(dataset_digest: str, parameters: dict,
                      dependencies: list[Path]) -> str:
    record = {"dataset": dataset_digest, "parameters": parameters,
              "dependencies": {str(path): file_hash(path) for path in dependencies}}
    return hashlib.sha256(json.dumps(record, sort_keys=True).encode()).hexdigest()


def candidate_training_command(speaker: str, dataset: Path, candidate: Path,
                               identity: str, dataset_digest: str) -> list[str]:
    """Build a checkpoint-safe command for one identity-bound RVC attempt."""
    experiment = f"tf2hu_{speaker}_ft_{identity[:16]}"
    return [str(ROOT / "thirdparty/rvc_env/bin/python"),
            str(ROOT / "run/rvc_step.py"), "--speaker", speaker,
            "--dataset", str(dataset), "--output", str(candidate),
            "--exp", experiment, "--attempt-id", identity,
            "--dataset-hash", dataset_digest,
            "--attempt-parameters", json.dumps(PARAMETERS, sort_keys=True),
            "--epochs", "40", "--save-every", "10", "--batch", "32",
            "--cache-gpu", "1", "--pretrain-g",
            str(PRETRAINED / "f0G48k.pth"), "--pretrain-d",
            str(PRETRAINED / "f0D48k.pth")]




def pretrained_evidence(record: dict) -> bool:
    """Does the record itself prove the pinned pretrained pair was loaded?

    Early runs loaded the pair implicitly (``--pretrain-g`` did not exist then),
    so judging "pretrained" by that flag alone labelled a completed pretrained
    fine-tune as scratch training. Only the exact pinned digests count as proof.
    """
    recovered = record.get("recovered_training")
    candidates = [record.get("pretrained")]
    if isinstance(recovered, dict):
        candidates.insert(0, recovered.get("pretrained"))
    for evidence in candidates:
        if isinstance(evidence, dict) and all(
                evidence.get(name) == digest for name, digest in PINNED.items()):
            return True
    return False


def recorded_parameters(record: dict) -> dict | None:
    """The recipe a historical record was actually produced with.

    Older records predate the ``training_parameters`` key entirely, so defaulting
    to the *current* parameters made a 200-epoch scratch model look like the
    pretrained 40-epoch recipe and tripped the identity guard. Derive the recipe
    from the record's own command, and return ``None`` when it cannot be proven
    rather than guessing.
    """
    command = record.get("command")
    if not isinstance(command, list) or not command:
        return None

    def value(flag: str):
        if flag not in command:
            return None
        index = command.index(flag) + 1
        return command[index] if index < len(command) else None

    try:
        parameters = {"epochs": int(value("--epochs")),
                      "batch": int(value("--batch")),
                      "save_every": int(value("--save-every")),
                      "rate": value("--rate") or "48k",
                      "version": value("--version") or "v2",
                      "f0": 1,
                      "pretrained": ("--pretrain-g" in command
                                     or pretrained_evidence(record))}
    except (TypeError, ValueError):
        return None
    cache_gpu = value("--cache-gpu")
    if cache_gpu is not None:
        try:
            parameters["cache_gpu"] = int(cache_gpu)
        except ValueError:
            return None
    return parameters


def validated_speaker(speaker: str) -> str:
    """Reject traversal, separators and anything that is not a speaker slug."""
    if not isinstance(speaker, str) or not SPEAKER_PATTERN.fullmatch(speaker):
        raise ValueError(
            f"invalid RVC speaker name {speaker!r}; traversal and path separators "
            "are not speaker identities")
    return speaker


def _is_within(path: Path, root: Path) -> bool:
    return path == root or root in path.parents


def _assert_no_symlink(path: Path, *, label: str) -> Path:
    """Normalize without resolving, and refuse any symlink on the path.

    ``Path.resolve`` is deliberately never used here: resolving would follow the
    link and hide the very escape this guard exists to catch.
    """
    path = Path(path)
    absolute = path if path.is_absolute() else ROOT / path
    normalized = Path(os.path.normpath(str(absolute)))
    current = Path(normalized.anchor)
    for part in normalized.parts[1:]:
        current = current / part
        if current.is_symlink():
            raise ValueError(f"{label} traverses a symlink; refusing: {current}")
    return normalized


def normalized_root(path: Path, *, role: str) -> Path:
    """Absolute, ``..``-free root; relative roots are anchored at the repository."""
    raw = Path(path)
    if not raw.is_absolute():
        normalized = _assert_no_symlink(ROOT / raw, label=f"{role} root")
        if normalized != ROOT and ROOT not in normalized.parents:
            raise ValueError(
                f"relative {role} root escapes the repository; refusing: {path}")
    else:
        normalized = _assert_no_symlink(raw, label=f"{role} root")
    if normalized.exists() and not normalized.is_dir():
        raise ValueError(f"{role} root is not a directory: {normalized}")
    return normalized


def _assert_unambiguous_roots(roots: dict, *, speaker: str) -> None:
    """Refuse roots whose discovery namespaces could attribute one artifact twice."""
    namespaces = {"experiments": [roots["experiments"]],
                  "exports": [roots["exports"]]}
    if roots["models"] is not None:
        namespaces["models"] = [roots["models"] / speaker,
                                roots["models"] / "_candidates" / speaker]
    roles = list(namespaces)
    for index, first in enumerate(roles):
        for second in roles[index + 1:]:
            for left in namespaces[first]:
                for right in namespaces[second]:
                    if _is_within(left, right) or _is_within(right, left):
                        raise ValueError(
                            "ambiguous overlapping RVC roots; "
                            f"{first}={roots[first]} overlaps {second}={roots[second]}")


def _role_roots(*, experiment_root: Path | None, export_root: Path | None,
                model_root: Path | None, speaker: str) -> dict:
    roots = {
        "experiments": normalized_root(
            DEFAULT_EXPERIMENT_ROOT if experiment_root is None else experiment_root,
            role="experiment"),
        "exports": normalized_root(
            DEFAULT_EXPORT_ROOT if export_root is None else export_root,
            role="export"),
        "models": (None if model_root is None
                   else normalized_root(model_root, role="model")),
    }
    _assert_unambiguous_roots(roots, speaker=speaker)
    return roots


@dataclass(frozen=True)
class ObservedArtifact:
    """One artifact with the speaker, kind and role root it was discovered under.

    Writer and guard share this single derivation so a recorded entry cannot
    claim a speaker or kind that discovery did not observe.
    """

    path: Path
    speaker: str
    kind: str
    role: str
    root: Path


def _observed_artifact(path: Path, *, root: Path, kind: str, speaker: str,
                       role: str) -> ObservedArtifact:
    if kind not in ARTIFACT_KINDS:
        raise ValueError(f"unknown RVC artifact kind {kind!r}: {path}")
    path = _assert_no_symlink(path, label=f"RVC {kind} artifact")
    if not _is_within(path, root):
        raise ValueError(
            f"RVC {kind} artifact escapes its {role} root {root}; refusing: {path}")
    prefix = f"tf2hu_{speaker}_ft_"
    if role in ("experiments", "exports") and not path.name.startswith(prefix):
        raise ValueError(
            f"RVC {kind} artifact name is not bound to speaker {speaker!r}: {path}")
    if kind == "installed-model" and path.name != speaker:
        raise ValueError(f"installed RVC model is not speaker {speaker!r}: {path}")
    if kind == "candidate" and path.parent.name != speaker:
        raise ValueError(f"RVC candidate is not under speaker {speaker!r}: {path}")
    return ObservedArtifact(path=path, speaker=speaker, kind=kind, role=role,
                            root=root)


def _artifact_stat(path: Path):
    info = os.lstat(path)
    if stat.S_ISLNK(info.st_mode):
        raise ValueError(f"RVC artifact is a symlink; refusing: {path}")
    if not (stat.S_ISREG(info.st_mode) or stat.S_ISDIR(info.st_mode)):
        raise ValueError(f"RVC artifact is not a regular file or directory: {path}")
    return info


def _sha256_file(path: Path) -> tuple[str, int]:
    digest = hashlib.sha256()
    total = 0
    with open(path, "rb") as stream:
        while True:
            chunk = stream.read(READ_CHUNK)
            if not chunk:
                break
            digest.update(chunk)
            total += len(chunk)
    return digest.hexdigest(), total


def _directory_members(path: Path) -> list[tuple[str, Path, os.stat_result]]:
    """Every regular member, sorted, refusing symlinks and special files."""
    members = []

    def walk(directory: Path, prefix: str) -> None:
        with os.scandir(directory) as entries:
            for entry in entries:
                item = Path(entry.path)
                if entry.is_symlink():
                    raise ValueError(
                        f"RVC artifact contains a symlink member; refusing: {item}")
                if entry.is_dir(follow_symlinks=False):
                    walk(item, prefix + entry.name + "/")
                elif entry.is_file(follow_symlinks=False):
                    members.append((prefix + entry.name, item,
                                    entry.stat(follow_symlinks=False)))
                else:
                    raise ValueError(
                        f"RVC artifact contains a non-regular member; refusing: {item}")

    walk(path, "")
    members.sort(key=lambda member: member[0])
    return members


def artifact_fingerprint(path: Path) -> dict:
    """Full-content identity, scheme version 2.

    Every regular member byte is hashed, streamed, with a deterministic
    length-framed ``relative path / size / sha256`` record. There is no size-only
    shortcut: a same-size edit of a large checkpoint changes the fingerprint.
    """
    path = Path(path)
    info = _artifact_stat(path)
    scheme = {"scheme": FINGERPRINT_SCHEME, "version": FINGERPRINT_VERSION}
    if stat.S_ISREG(info.st_mode):
        sha256, size = _sha256_file(path)
        return {"kind": "file", "sha256": sha256, "size": size,
                "mtime_ns": info.st_mtime_ns, "files": 1, "fingerprint": scheme}
    digest = hashlib.sha256()
    digest.update(FINGERPRINT_HEADER)
    total = 0
    members = _directory_members(path)
    for relative, item, _ in members:
        sha256, size = _sha256_file(item)
        total += size
        frame = f"{relative}\0{size}\0{sha256}\n".encode("utf-8")
        digest.update(str(len(frame)).encode("ascii") + b"\0" + frame)
    digest.update(f"members\0{len(members)}\0{total}\n".encode("ascii"))
    newest = max((member[2].st_mtime_ns for member in members),
                 default=info.st_mtime_ns)
    return {"kind": "directory", "size": total, "mtime_ns": newest,
            "files": len(members), "sha256": digest.hexdigest(),
            "fingerprint": scheme}


def legacy_artifact_fingerprint(path: Path) -> dict:
    """The pre-v2 (v1) algorithm, reproduced exactly for compatibility checks.

    v1 hashed standalone files in full and directory members only up to
    ``SMALL_FILE_LIMIT``; larger members contributed their size alone.
    """
    path = Path(path)
    info = _artifact_stat(path)
    if stat.S_ISREG(info.st_mode):
        return {"kind": "file", "sha256": file_hash(path), "size": info.st_size,
                "mtime_ns": info.st_mtime_ns, "files": 1}
    entries, total, newest = [], 0, info.st_mtime_ns
    # HEAD sorted ``Path.rglob`` results by path parts, which differs from
    # sorting their relative-name strings (``sub/a`` after ``sub.txt``) as soon
    # as a sibling and a directory share a prefix. Historical digests depend on
    # this exact order, so legacy verification must reproduce it.
    members = sorted(_directory_members(path),
                     key=lambda member: Path(member[0]).parts)
    for relative, item, member_info in members:
        total += member_info.st_size
        newest = max(newest, member_info.st_mtime_ns)
        if member_info.st_size <= SMALL_FILE_LIMIT:
            entries.append(f"{relative}\t{member_info.st_size}\t{file_hash(item)}")
        else:
            entries.append(f"{relative}\t{member_info.st_size}")
    return {"kind": "directory", "size": total, "mtime_ns": newest,
            "files": len(entries),
            "sha256": hashlib.sha256("\n".join(entries).encode()).hexdigest()}


def load_legacy_migration(path: Path) -> dict:
    path = Path(path)
    if not path.is_file():
        return {"migration_version": LEGACY_MIGRATION_VERSION, "artifacts": {}}
    try:
        document = json.loads(path.read_text())
    except (OSError, ValueError) as error:
        raise ValueError(f"unreadable legacy migration file: {path}") from error
    version = document.get("migration_version") if isinstance(document, dict) else None
    if (not isinstance(document, dict)
            or not isinstance(version, int) or isinstance(version, bool)
            or version != LEGACY_MIGRATION_VERSION
            or not isinstance(document.get("artifacts"), dict)):
        raise ValueError(f"unknown legacy migration version in {path}")
    return document


def identity_migration_needed(path: Path, identity: str, dataset_digest: str,
                              parameters: dict) -> bool:
    """Does this bundle look retrained only because the training code moved?

    Same staged corpus, same recipe, a different recorded identity: retraining it
    would silently replace a validated model with different bytes. That is a
    migration decision, never an implicit one.
    """
    path = Path(path)
    if path.name == identity or not (path / "provenance.txt").is_file():
        return False
    record = checked_record(path)
    recorded = record.get("training_parameters")
    if not isinstance(recorded, dict):
        # Records written before training_parameters existed must be judged by
        # their own command, never by the recipe in force today.
        recorded = recorded_parameters(record)
    same_recipe = (recorded is not None
                   and all(recorded.get(key) == value
                           for key, value in parameters.items()))
    return bool(record.get("training_identity") != identity
                and record.get("dataset_hash") == dataset_digest
                and record.get("model_hash")
                and same_recipe)


def _observe_legacy(speaker: str, roots: dict, *, identity: str | None,
                    dataset_digest: str | None,
                    parameters: dict | None) -> list[ObservedArtifact]:
    prefix = f"tf2hu_{speaker}_ft_"
    found: list[ObservedArtifact] = []
    model_root = roots["models"]
    if (model_root is not None and identity and dataset_digest and parameters):
        # Installed models and candidates whose identity moved under unchanged
        # data and recipe. Without this the guard refuses retraining forever.
        candidate_root = model_root / "_candidates" / speaker
        _assert_no_symlink(candidate_root, label="RVC candidate root")
        scan = [model_root / speaker]
        if candidate_root.is_dir():
            scan.extend(sorted(path for path in candidate_root.iterdir()
                               if path.is_dir()))
        for path in scan:
            _assert_no_symlink(path, label="RVC model artifact")
            if identity_migration_needed(path, identity, dataset_digest, parameters):
                kind = ("installed-model" if path.parent == model_root
                        else "candidate")
                found.append(_observed_artifact(path, root=model_root, kind=kind,
                                                speaker=speaker, role="models"))
    export_root = roots["exports"]
    if export_root.is_dir():
        for export in sorted(export_root.glob(f"{prefix}*.pth")):
            experiment_name = re.sub(r"_e[0-9]+_s[0-9]+$", "", export.stem)
            if not (roots["experiments"] / experiment_name / "attempt.json").is_file():
                found.append(_observed_artifact(export, root=export_root,
                                                kind="export", speaker=speaker,
                                                role="exports"))
    experiment_root = roots["experiments"]
    if experiment_root.is_dir():
        for experiment in sorted(entry for entry in experiment_root.iterdir()
                                 if entry.is_dir() and entry.name.startswith(prefix)):
            _assert_no_symlink(experiment, label="RVC experiment artifact")
            if (experiment / "attempt.json").is_file():
                continue
            if not any(experiment.iterdir()):
                continue
            found.append(_observed_artifact(experiment, root=experiment_root,
                                            kind="experiment", speaker=speaker,
                                            role="experiments"))
    return found


def observe_legacy_artifacts(speaker: str, *, experiment_root: Path | None = None,
                             export_root: Path | None = None,
                             model_root: Path | None = None,
                             identity: str | None = None,
                             dataset_digest: str | None = None,
                             parameters: dict | None = None) -> list[ObservedArtifact]:
    """Unmarked history as observed descriptors: the one derivation for writer and guard."""
    speaker = validated_speaker(speaker)
    roots = _role_roots(experiment_root=experiment_root, export_root=export_root,
                        model_root=model_root, speaker=speaker)
    return _observe_legacy(speaker, roots, identity=identity,
                           dataset_digest=dataset_digest, parameters=parameters)


def discover_legacy_artifacts(speaker: str, *, experiment_root: Path | None = None,
                              export_root: Path | None = None,
                              model_root: Path | None = None,
                              identity: str | None = None,
                              dataset_digest: str | None = None,
                              parameters: dict | None = None) -> list[Path]:
    """Pre-marker experiments, exports and stale installed bundles the guard cannot verify."""
    return [observed.path for observed in observe_legacy_artifacts(
        speaker, experiment_root=experiment_root, export_root=export_root,
        model_root=model_root, identity=identity, dataset_digest=dataset_digest,
        parameters=parameters)]


def migrate_legacy_artifacts(speaker: str, *, experiment_root: Path | None = None,
                             export_root: Path | None = None,
                             model_root: Path | None = None,
                             identity: str | None = None,
                             dataset_digest: str | None = None,
                             parameters: dict | None = None,
                             migration_path: Path | None = None,
                             dry_run: bool = False) -> dict:
    """Record unmarked history as legacy-complete. Never deletes or rewrites it."""
    path = DEFAULT_MIGRATION_PATH if migration_path is None else Path(migration_path)
    document = load_legacy_migration(path)
    observed = observe_legacy_artifacts(
        speaker, experiment_root=experiment_root, export_root=export_root,
        model_root=model_root, identity=identity, dataset_digest=dataset_digest,
        parameters=parameters)
    pending, recorded = [], {}
    for item in observed:
        key = str(item.path)
        if key in document["artifacts"]:
            # Existing evidence is history: never rebaselined, never rewritten.
            continue
        pending.append(item.path)
        if dry_run:
            continue
        fingerprint = artifact_fingerprint(item.path)
        recorded[key] = {
            "sha256": fingerprint["sha256"], "size": fingerprint["size"],
            "mtime_ns": fingerprint["mtime_ns"], "files": fingerprint["files"],
            "shape": fingerprint["kind"], "fingerprint": fingerprint["fingerprint"],
            "kind": item.kind, "speaker": item.speaker, "role": item.role,
            "recorded_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        }
    if recorded:
        document["artifacts"].update(recorded)
        write_record(path, document)
    return {"speaker": speaker, "recorded": len(recorded), "would_record": len(pending),
            "dry_run": dry_run, "artifacts": sorted(recorded)}


def _validated_entry(entry, observed: ObservedArtifact) -> tuple[dict, int]:
    """Shape, speaker, kind and role must describe the artifact actually observed."""
    path = observed.path

    def malformed(reason: str) -> ValueError:
        return ValueError(
            f"malformed RVC migration entry ({reason}); explicit migration required: {path}")

    if not isinstance(entry, dict):
        raise malformed("not an object")
    kind = entry.get("kind")
    if kind not in ARTIFACT_KINDS:
        raise malformed(f"unknown kind {kind!r}")
    if kind != observed.kind:
        raise ValueError(
            f"RVC migration entry kind {kind!r} does not match discovered "
            f"{observed.kind!r}; refusing stale or forged evidence: {path}")
    speaker = entry.get("speaker")
    if (not isinstance(speaker, str) or not SPEAKER_PATTERN.fullmatch(speaker)
            or speaker != observed.speaker):
        raise ValueError(
            f"RVC migration entry speaker {speaker!r} does not match discovered "
            f"{observed.speaker!r}; refusing stale or forged evidence: {path}")
    sha256 = entry.get("sha256")
    if not isinstance(sha256, str) or not re.fullmatch(r"[0-9a-f]{64}", sha256):
        raise malformed("sha256")
    for field in ("files", "size"):
        value = entry.get(field)
        if not isinstance(value, int) or isinstance(value, bool) or value < 0:
            raise malformed(field)
    if entry.get("recorded_at") is not None and not isinstance(entry["recorded_at"], str):
        raise malformed("recorded_at")
    fingerprint = entry.get("fingerprint")
    if fingerprint is not None and not isinstance(fingerprint, dict):
        raise malformed("fingerprint")
    role = entry.get("role")
    if fingerprint is None:
        # v1 evidence predates the role field; absent is valid, wrong is forged.
        if role is not None and role != observed.role:
            raise ValueError(
                f"RVC migration entry role {role!r} does not match discovered "
                f"{observed.role!r}; refusing stale or forged evidence: {path}")
        return entry, 1
    # v2 entries must name the role root they were observed under.
    if role not in ("experiments", "exports", "models"):
        raise malformed("role")
    if role != observed.role:
        raise ValueError(
            f"RVC migration entry role {role!r} does not match discovered "
            f"{observed.role!r}; refusing stale or forged evidence: {path}")
    if fingerprint.get("scheme") != FINGERPRINT_SCHEME:
        raise ValueError(
            f"unknown RVC migration fingerprint scheme "
            f"{fingerprint.get('scheme')!r}; refusing: {path}")
    if fingerprint.get("version") != FINGERPRINT_VERSION:
        raise ValueError(
            f"unknown RVC migration fingerprint version "
            f"{fingerprint.get('version')!r}; refusing: {path}")
    if entry.get("shape") not in ("file", "directory"):
        raise malformed("shape")
    return entry, FINGERPRINT_VERSION


def _compare_recorded(entry: dict, current: dict, path: Path) -> None:
    if (entry["sha256"] != current["sha256"]
            or entry["files"] != current["files"]
            or entry["size"] != current["size"]):
        raise ValueError(
            f"legacy RVC artifact changed since migration; re-migrate explicitly: {path}")


def _legacy_members(path: Path) -> tuple[list, list, list, int]:
    """Non-following enumeration that reports what the v1 walk could not prove."""
    files, links, special, total = [], [], [], 0

    def walk(directory: Path, prefix: str) -> None:
        nonlocal total
        with os.scandir(directory) as entries:
            for entry in entries:
                item = Path(entry.path)
                relative = prefix + entry.name
                if entry.is_symlink():
                    links.append(item)
                elif entry.is_dir(follow_symlinks=False):
                    walk(item, relative + "/")
                elif entry.is_file(follow_symlinks=False):
                    info = entry.stat(follow_symlinks=False)
                    files.append((relative, item, info))
                    total += info.st_size
                else:
                    special.append(item)

    walk(path, "")
    files.sort(key=lambda member: member[0])
    return files, links, special, total


def _verify_legacy_entry(entry: dict, observed: ObservedArtifact) -> None:
    """Verify a v1 entry under the algorithm it was actually written with.

    Old size-only directory evidence is never promoted to a content proof: if any
    recorded member was above the v1 hashing limit, identity is unproven and the
    caller must produce explicit new attestation.
    """
    path = observed.path
    info = _artifact_stat(path)
    if stat.S_ISREG(info.st_mode):
        _compare_recorded(entry, legacy_artifact_fingerprint(path), path)
        return
    files, links, special, total = _legacy_members(path)
    if links or special:
        raise ValueError(
            f"legacy RVC migration entry cannot attest content identity: artifact "
            f"contains symlink or non-regular members; original content identity "
            f"is unproven and explicit new attestation is required: {path}")
    if len(files) != entry["files"] or total != entry["size"]:
        raise ValueError(
            f"legacy RVC artifact changed since migration; re-migrate explicitly: {path}")
    large = [relative for relative, _, info in files
             if info.st_size > SMALL_FILE_LIMIT]
    if large:
        raise ValueError(
            f"legacy RVC migration entry used size-only evidence for {len(large)} "
            f"member(s) over {SMALL_FILE_LIMIT} bytes; original content identity is "
            f"unproven and explicit new attestation is required: {path}")
    _compare_recorded(entry, legacy_artifact_fingerprint(path), path)


def _require_migrated(migration: dict, observed: ObservedArtifact) -> None:
    entry = migration["artifacts"].get(str(observed.path))
    if entry is None:
        raise ValueError(
            f"unmarked historical RVC {observed.kind}; explicit migration "
            f"required: {observed.path}")
    entry, version = _validated_entry(entry, observed)
    if version == 1:
        _verify_legacy_entry(entry, observed)
        return
    current = artifact_fingerprint(observed.path)
    if entry["shape"] != current["kind"]:
        raise ValueError(
            f"RVC migration entry shape {entry['shape']!r} differs from observed "
            f"{current['kind']!r}; refusing stale or forged evidence: {observed.path}")
    _compare_recorded(entry, current, observed.path)



def guard_identity_migration(root: Path, speaker: str, identity: str,
                             dataset_digest: str, parameters: dict, *,
                             experiment_root: Path | None = None,
                             export_root: Path | None = None,
                             migration_path: Path | None = None) -> None:
    """Refuse implicit retraining when code-hash migration changes identity."""
    speaker = validated_speaker(speaker)
    migration = load_legacy_migration(
        DEFAULT_MIGRATION_PATH if migration_path is None else Path(migration_path))
    roots = _role_roots(experiment_root=experiment_root, export_root=export_root,
                        model_root=root, speaker=speaker)
    # Unmarked experiments, exports and stale bundles: exactly the descriptors the
    # writer records, so speaker/kind/role can never be forged in an entry.
    for observed in _observe_legacy(speaker, roots, identity=identity,
                                    dataset_digest=dataset_digest,
                                    parameters=parameters):
        _require_migrated(migration, observed)

    experiment_root = roots["experiments"]
    export_root = roots["exports"]
    prefix = f"tf2hu_{speaker}_ft_"
    if not experiment_root.is_dir():
        return
    for experiment in sorted(path for path in experiment_root.iterdir()
                             if path.is_dir() and path.name.startswith(prefix)):
        marker_path = experiment / "attempt.json"
        if not marker_path.is_file():
            continue
        try:
            marker = json.loads(marker_path.read_text())
        except (OSError, ValueError) as error:
            raise ValueError(f"ambiguous RVC attempt marker; refusing retraining: {marker_path}") from error
        recorded_identity = marker.get("identity")
        if (not isinstance(recorded_identity, str)
                or not re.fullmatch(r"[0-9a-f]{64}", recorded_identity)
                or experiment.name != prefix + recorded_identity[:16]
                or not isinstance(marker.get("dataset_hash"), str)
                or not re.fullmatch(r"[0-9a-f]{64}", marker["dataset_hash"])
                or not isinstance(marker.get("parameters"), dict)
                or not isinstance(marker.get("config_hash"), str)
                or not re.fullmatch(r"[0-9a-f]{64}", marker["config_hash"])):
            raise ValueError(f"ambiguous RVC attempt marker; refusing retraining: {marker_path}")
        if (recorded_identity == identity or marker["dataset_hash"] != dataset_digest
                or marker["parameters"] != parameters):
            continue
        if marker.get("status") == "complete":
            export = export_root / f"{experiment.name}.pth"
            export_hash = marker.get("export_hash")
            if (not isinstance(export_hash, str)
                    or not re.fullmatch(r"[0-9a-f]{64}", export_hash)
                    or not export.is_file() or file_hash(export) != export_hash):
                raise ValueError(
                    f"RVC completed-attempt export hash/missing mismatch; "
                    f"explicit migration required: {export}")
        elif marker.get("status") not in (None, "in_progress"):
            raise ValueError(f"ambiguous RVC attempt status; refusing retraining: {marker_path}")
        raise ValueError(
            f"existing RVC experiment identity changed for {speaker}; "
            "explicit migration is required before retraining")


def validation_identity(dependencies: list[Path], runtime: dict) -> str:
    return training_identity("", {"gate": "idx0-.80-.75-envelope-.50", "runtime": runtime},
                             dependencies)


def evaluation_environment(environment=None) -> dict:
    """Capture only environment settings that can change validation execution."""
    environment = os.environ if environment is None else environment
    return {name: {"set": name in environment, "value": environment.get(name)}
            for name in EVALUATION_ENVIRONMENT}


def evaluation_dependencies(asr_snapshot: list[Path], inference_root: Path,
                           *, root: Path = ROOT) -> list[Path]:
    dependencies = [root / "qa/rvc_roundtrip.py", root / "qa/audio_qa.py",
                    root / "pipeline/rvc_convert.py", root / "pipeline/rvc_seed.py",
                    root / "run/rvc_retrain.py", root / "thirdparty/rvc/tools/cuda_graph.py"]
    dependencies += sorted(path for path in asr_snapshot if path.is_file())
    dependencies += sorted(path for path in Path(inference_root).rglob("*.py") if path.is_file())
    return dependencies


def current_validation_identity() -> str:
    from qa.rvc_roundtrip import local_asr_snapshot
    dependencies = evaluation_dependencies(
        list(local_asr_snapshot().rglob("*")), ROOT / "thirdparty/rvc/infer")
    script = ("import importlib.metadata as m,json,sys; "
              "print(json.dumps({'python':sys.version, **{n:m.version(n) for n in "
              "('faster-whisper','ctranslate2','av','numpy')}}))")
    runtime = subprocess.run([str(ROOT / "thirdparty/venv/bin/python"), "-c", script],
                             cwd=ROOT, capture_output=True, text=True, check=True)
    infer_script = ("import importlib.metadata as m,json,sys,torch; "
                    "cuda={'available':torch.cuda.is_available(),'devices':[]}; "
                    "cuda['devices']=[{'name':torch.cuda.get_device_name(i),"
                    "'capability':torch.cuda.get_device_capability(i)} "
                    "for i in range(torch.cuda.device_count())] if cuda['available'] else []; "
                    "print(json.dumps({'python':sys.version,'cuda':cuda, **{n:m.version(n) for n in "
                    "('torch','numpy')}}))")
    infer_runtime = subprocess.run([str(ROOT / "thirdparty/rvc_env/bin/python"), "-c",
                                    infer_script], cwd=ROOT, capture_output=True, text=True,
                                   check=True)
    return validation_identity(dependencies, {"validator": json.loads(runtime.stdout),
                                               "inference": json.loads(infer_runtime.stdout),
                                                "seed": 42,
                                                "evaluation_environment": evaluation_environment()})


def validation_command(model: Path, dataset: Path, out: Path,
                       clips: Path | None = None) -> list[str]:
    command = [str(ROOT / "thirdparty/venv/bin/python"), "-m", "qa.rvc_roundtrip",
               "--model", str(model.resolve()), "--dataset", str(dataset.resolve()),
                "--out", str(out.resolve()), "--seed", "42"]
    if clips is not None:
        command += ["--clips", str(clips.resolve())]
    return command


def check_adoption(directory: Path, dataset_digest: str) -> dict:
    """An existing bundle may be re-validated instead of retrained.

    The recipe is derived from the record's own command (``recorded_parameters``)
    rather than matched against one experiment-name shape: current runs name the
    experiment ``..._ft_<identity>``, so an ``--exp`` string test rejected every
    model the current tooling produced.
    """
    record = checked_record(directory)
    if record["dataset_hash"] != dataset_digest:
        raise ValueError("adopted dataset differs from staged dataset")
    command = record.get("command") or []
    if "--allow-scratch" in command:
        raise ValueError("adoption refuses a record that allowed scratch training")
    if "--f0" in command and command[command.index("--f0") + 1] != "1":
        raise ValueError("adoption recipe differs from the current one: f0")
    parameters = recorded_parameters(record)
    if parameters is None or parameters.get("pretrained") is not True:
        raise ValueError("adoption requires a completed pretrained fine-tune")
    if parameters != dict(PARAMETERS, pretrained=True):
        raise ValueError(f"adoption recipe differs from the current one: {parameters}")
    return record


def recover_training_evidence(rvc: Path, experiment: str, weight: Path) -> dict:
    """Recover original training lineage, not a claim that validation passed."""
    if not re.fullmatch(r"[A-Za-z0-9_-]+", experiment):
        raise ValueError("invalid experiment name")
    directory = rvc / "logs" / experiment
    lines = (directory / "train.log").read_text().splitlines()
    starts = [(index, line.split("\t")[-1]) for index, line in enumerate(lines)
              if "'pretrainG':" in line and line.split("\t")[-1].startswith("{")]
    if not starts:
        raise ValueError("no pretrained training record")
    index, raw = starts[-1]
    settings = ast.literal_eval(raw)
    final_run = "\n".join(lines[index + 1:])
    if (settings.get("total_epoch") != 40 or settings.get("version") != "v2"
            or settings.get("sample_rate") != "48k"
            or final_run.count("<All keys matched successfully>") < 2
            or "====> Epoch: 40" not in final_run
            or "Training completed; saving the final model" not in final_run):
        raise ValueError("last pretrained run is not completed at epoch 40")
    pretrained = {}
    for key, name in (("pretrainG", "f0G48k.pth"), ("pretrainD", "f0D48k.pth")):
        declared = settings.get(key)
        if not declared:
            raise ValueError("pretrained pair not loaded")
        path = (rvc / declared).resolve()
        expected = (rvc / "assets/pretrained_v2" / name).resolve()
        if path != expected:
            raise ValueError("different pretrained pair was loaded")
        pretrained[name] = file_hash(path)
    export = rvc / "assets/weights" / f"{experiment}.pth"
    if file_hash(export) != file_hash(weight):
        raise ValueError("completed export differs from recovered model hash")
    return {"experiment": experiment, "settings": settings,
            "pretrained": pretrained, "training_log_hash": file_hash(directory / "train.log"),
            "filelist_hash": file_hash(directory / "filelist.txt")}


def recover_promotion(root: Path, speaker: str) -> None:
    active = root / speaker
    journal = root / "_promotions" / f"{speaker}.json"
    if journal.exists():
        record = json.loads(journal.read_text())
        backup = root / record["backup"]
        if not active.exists() and backup.is_dir():
            shutil.copytree(backup, active)
        if not active.is_dir():
            raise ValueError(f"cannot recover model promotion: {speaker}")
        journal.unlink()
    # Also recover the interrupted predecessor's backup-and-replace protocol.
    scratch = root / "_retired_scratch" / speaker
    if not active.exists() and scratch.is_dir():
        shutil.copytree(scratch, active)


def promote(root: Path, speaker: str, candidate: Path) -> None:
    active = root / speaker
    journal = root / "_promotions" / f"{speaker}.json"
    if active.exists():
        scratch = root / "_retired_scratch" / speaker
        backup = scratch if not scratch.exists() else (
            root / "_retired_models" / speaker / file_hash(active / "model.pth"))
        if backup.exists():
            raise ValueError(f"promotion backup already exists: {backup}")
        backup.parent.mkdir(parents=True, exist_ok=True)
        write_record(journal, {"backup": backup.relative_to(root).as_posix()})
        active.rename(backup)
    try:
        candidate.rename(active)
    except BaseException:
        recover_promotion(root, speaker)
        raise
    journal.unlink(missing_ok=True)


def adoption_source(root: Path, speaker: str, identity: str) -> Path | None:
    """The installed bundle that a run re-validates instead of retraining.

    ``process_candidate`` decides this at run time, so the dry run must use the
    same predicate or it announces hours of training that will not happen.
    """
    active = Path(root) / speaker
    if not (active / "provenance.txt").is_file():
        return None
    return active if checked_record(active).get("training_identity") == identity else None


def process_candidate(speaker: str, root: Path, identity: str, train, validate,
                      *, adopt: Path | None = None,
                      validation_identity: str = "") -> dict:
    """Train once, revalidate safely, then replace the complete model bundle.

    ``train(candidate_dir)`` must emit a hashed model and provenance;
    ``validate(candidate_dir)`` returns hash-bound evidence with ``passed``.
    Only an explicit pass for the exact weight may promote. Callers must bind
    identity to dataset, pretrained pair, parameters, code and evaluation rules.
    """
    if not re.fullmatch(r"[a-z][a-z0-9_-]*", speaker):
        raise ValueError("invalid speaker slug")
    if not re.fullmatch(r"[A-Za-z0-9_-]+", identity):
        raise ValueError("invalid candidate identity")
    root = Path(root).resolve()
    recover_promotion(root, speaker)
    active = root / speaker
    if (active / "provenance.txt").is_file():
        current = checked_record(active)
        verdict = current.get("validation", {})
        if (current.get("training_identity") == identity
                and verdict.get("passed") is True
                and verdict.get("validation_identity", "") == validation_identity
                and verdict.get("model_hash") == current["model_hash"]):
            return verdict
        if current.get("training_identity") == identity and adopt is None:
            adopt = active
    candidate = root / "_candidates" / speaker / identity
    ready = False
    if (candidate / "provenance.txt").is_file():
        record = checked_record(candidate)
        ready = record.get("training_identity") == identity
    if not ready:
        if adopt is not None:
            checked_record(Path(adopt))
            if candidate.exists():
                raise ValueError("cannot adopt over an unfinished candidate")
            candidate.parent.mkdir(parents=True, exist_ok=True)
            shutil.copytree(adopt, candidate)
        else:
            train(candidate)
        record = checked_record(candidate)
        record["training_identity"] = identity
        write_record(candidate / "provenance.txt", record)
    before = checked_record(candidate)
    try:
        verdict = validate(candidate)
    except Exception as error:
        verdict = {"status": "ERROR", "passed": False, "model_hash": before["model_hash"],
                   "error": repr(error), "validation_identity": validation_identity}
        failed = checked_record(candidate)
        history = failed.get("validation_history", [])
        if failed.get("validation"):
            history.append(failed["validation"])
        failed["validation_history"] = history
        failed["validation"] = verdict
        write_record(candidate / "provenance.txt", failed)
        if active.is_dir() and file_hash(active / "model.pth") == before["model_hash"]:
            current = checked_record(active)
            history = current.get("validation_history", [])
            if current.get("validation"):
                history.append(current["validation"])
            current["validation_history"] = history
            current["validation"] = verdict
            write_record(active / "provenance.txt", current)
        raise
    verdict["validation_identity"] = validation_identity
    after = checked_record(candidate)
    if after["model_hash"] != before["model_hash"]:
        raise ValueError("model hash changed during validation")
    verdict.setdefault("model_hash", after["model_hash"])
    if verdict.get("passed") is not True:
        if verdict.get("model_hash") not in (None, after["model_hash"]):
            raise ValueError("gate hash differs from candidate model hash")
        history = after.get("validation_history", [])
        if after.get("validation"):
            history.append(after["validation"])
        if active.is_dir() and file_hash(active / "model.pth") == after["model_hash"]:
            current = checked_record(active)
            history = current.get("validation_history", [])
            if current.get("validation"):
                history.append(current["validation"])
            current["validation_history"] = history
            current["validation"] = verdict
            write_record(active / "provenance.txt", current)
        after["validation_history"] = history
        after["validation"] = verdict
        write_record(candidate / "provenance.txt", after)
    if verdict.get("passed") is True:
        if verdict.get("model_hash") != after["model_hash"]:
            raise ValueError("gate hash differs from candidate model hash")
        history = list(after.get("validation_history", []))
        if after.get("validation"):
            history.append(after["validation"])
        after["validation_history"] = history
        after["validation"] = verdict
        write_record(candidate / "provenance.txt", after)
        def index_hash(directory):
            index = directory / "index.faiss"
            return file_hash(index) if index.is_file() else None
        if (active.is_dir() and file_hash(active / "model.pth") == after["model_hash"]
                and index_hash(active) == index_hash(candidate)):
            # Revalidation of an unchanged bundle updates evidence, not weights.
            # Repeated protocol revisions must not collide with model backups.
            write_record(active / "provenance.txt", after)
        else:
            promote(root, speaker, candidate)
    return verdict


def log(level: str, event: str, **fields) -> None:
    stamp = datetime.now(timezone.utc).isoformat(timespec="seconds")
    body = " ".join(f"{key}={str(value).replace(chr(10), ' ')!r}"
                    for key, value in fields.items())
    line = f"[{stamp}] [rvc-recovery] [RETRAIN] [{level}] {event} {body}\n"
    with (ROOT / "log.txt").open("a", encoding="utf-8") as stream:
        stream.write(line)
    print(line, end="", flush=True)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("speakers", nargs="+")
    parser.add_argument("--dataset-root", type=Path, required=True)
    parser.add_argument("--model-root", type=Path, default=Path("/prod/audiomodels/tf2hu"))
    parser.add_argument("--adopt", action="append", default=[], metavar="SPEAKER=MODEL_DIR")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--experiment-root", type=Path, default=None,
                        help="legacy experiment root (defaults to thirdparty/rvc/logs)")
    parser.add_argument("--export-root", type=Path, default=None,
                        help="legacy export root (defaults to thirdparty/rvc/assets/weights)")
    parser.add_argument("--migration-path", type=Path, default=None,
                        help="legacy migration record (defaults to state/rvc_legacy_migration.json)")
    parser.add_argument("--migrate-legacy", action="store_true",
                        help="record unmarked historical experiments/exports as "
                             "legacy-complete, then exit without training")
    args = parser.parse_args(argv)
    adopted = {}
    for value in args.adopt:
        name, separator, path = value.partition("=")
        if not separator or name not in args.speakers:
            parser.error("--adopt must be a requested SPEAKER=MODEL_DIR")
        adopted[name] = Path(path).resolve()
    if args.migrate_legacy:
        summary = {}
        for name in args.speakers:
            name = validated_speaker(name)
            dataset = (args.dataset_root / name).resolve()
            digest = dataset_hash(dataset)
            identity = training_identity(
                digest, PARAMETERS,
                [ROOT / "run/rvc_train.py", ROOT / "run/rvc_step.py",
                 PRETRAINED / "f0G48k.pth", PRETRAINED / "f0D48k.pth"])
            summary[name] = migrate_legacy_artifacts(
                name, model_root=args.model_root, identity=identity,
                dataset_digest=digest, parameters=PARAMETERS,
                experiment_root=args.experiment_root,
                export_root=args.export_root,
                migration_path=args.migration_path, dry_run=args.dry_run)
        print(json.dumps(summary, indent=1, sort_keys=True))
        return 0
    for name, expected in PINNED.items():
        if file_hash(PRETRAINED / name) != expected:
            raise ValueError(f"pretrained checksum mismatch: {name}")
    dependencies = [ROOT / "run/rvc_train.py", ROOT / "run/rvc_step.py",
                    PRETRAINED / "f0G48k.pth", PRETRAINED / "f0D48k.pth"]
    evaluation_identity = current_validation_identity()
    root = args.model_root.resolve()
    env = os.environ.copy()
    env.update(PYTHONDONTWRITEBYTECODE="1", TMPDIR=str(ROOT / "thirdparty/tmp"),
               PYTHONPATH=str(ROOT))
    results = {}
    for speaker in dict.fromkeys(args.speakers):
        if not re.fullmatch(r"[a-z][a-z0-9_-]*", speaker):
            parser.error(f"invalid speaker slug: {speaker}")
        dataset = (args.dataset_root / speaker).resolve()
        digest = dataset_hash(dataset)
        identity = training_identity(digest, PARAMETERS, dependencies)
        if args.dry_run:
            planned = adopted.get(speaker) or adoption_source(root, speaker, identity)
            print(f"{speaker}: {'ADOPT + VALIDATE' if planned else 'TRAIN + VALIDATE'} "
                  f"candidate={root / '_candidates' / speaker / identity} "
                  f"training_identity={identity}")
            continue
        started = time.monotonic()
        try:
            recovery = None
            if speaker in adopted:
                source = adopted[speaker]
                original = check_adoption(source, digest)
                command = original["command"]
                experiment = command[command.index("--exp") + 1]
                recovery = recover_training_evidence(ROOT / "thirdparty/rvc", experiment,
                                                      source / "model.pth")

            def train(candidate):
                command = candidate_training_command(speaker, dataset, candidate,
                                                     identity, digest)
                from run.rvc_train import run_speaker
                code = run_speaker(speaker, dataset, candidate, command, candidate / "model.pth",
                                   digest, ROOT / "log.txt", "rvc-recovery")
                if code:
                    raise RuntimeError(f"training exited {code}")
                record = checked_record(candidate)
                record["training_parameters"] = PARAMETERS
                record["pretrained"] = {name: file_hash(PRETRAINED / name) for name in PINNED}
                record["training_code"] = {str(path.relative_to(ROOT)): file_hash(path)
                                           for path in dependencies[:2]}
                write_record(candidate / "provenance.txt", record)

            def validate(candidate):
                if recovery is not None:
                    record = checked_record(candidate)
                    record["recovered_training"] = recovery
                    write_record(candidate / "provenance.txt", record)
                out = ROOT / "bin/staging/rvc_gate" / speaker / identity
                log("START", "validate", speaker=speaker)
                proc = subprocess.run(validation_command(
                    candidate, dataset, out, clips=GATE_CLIP_MANIFESTS.get(speaker)), cwd=ROOT,
                                      env=env, capture_output=True, text=True)
                if proc.stderr:
                    log("INFO", "validator-stderr", speaker=speaker, text=proc.stderr)
                try:
                    report = json.loads(proc.stdout.strip().splitlines()[-1],
                                        parse_constant=lambda value: (_ for _ in ()).throw(
                                            ValueError(f"nonfinite JSON value: {value}")))
                except (ValueError, IndexError) as error:
                    raise RuntimeError("validator did not return JSON") from error
                if proc.returncode not in (0, 1) or "gate" not in report:
                    raise RuntimeError(f"validator execution failed: {report}")
                return {**report, "passed": report["gate"]["status"] == "PASS"}

            log("START", "speaker", speaker=speaker, identity=identity)
            if speaker not in adopted:
                guard_identity_migration(
                    root, speaker, identity, digest, PARAMETERS,
                    experiment_root=args.experiment_root,
                    export_root=args.export_root,
                    migration_path=args.migration_path)
            verdict = process_candidate(speaker, root, identity, train, validate,
                                        adopt=adopted.get(speaker),
                                        validation_identity=evaluation_identity)
            results[speaker] = verdict.get("passed") is True
            status = verdict.get("gate", {}).get("status")
            level = "PASS" if results[speaker] else ("FAIL" if status == "FAIL" else "BLOCKED")
            log(level, "speaker-result", speaker=speaker,
                elapsed_s=round(time.monotonic() - started, 1),
                model_hash=verdict.get("model_hash"), gate=verdict.get("gate"))
        except Exception as error:
            results[speaker] = False
            log("FAIL", "speaker-error", speaker=speaker, error=repr(error))
            # One failed speaker must not silently cancel the owner's request
            # to retrain all the others. Its candidate and canonical survive.
            continue
    return 0 if all(results.values()) else 1


if __name__ == "__main__":
    raise SystemExit(main())
