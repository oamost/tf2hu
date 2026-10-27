"""Isolate pretrained candidates from canonical models until validation passes.

Training and validation are separate operations so an interrupted ASR gate never
requires repeating expensive, already-completed training. Provenance and the
gate are bound to the candidate's content hash and training identity.
"""

from __future__ import annotations

import argparse
import ast
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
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


def artifact_fingerprint(path: Path) -> dict:
    """Cheap but honest identity of a historical artifact.

    Small files are hashed by content. Large binaries (checkpoints, exported
    weights) are recorded by size inside a directory fingerprint so migrating a
    1.8 GB experiment stays fast; a standalone export file is always hashed in
    full, because that file is the evidence.
    """
    path = Path(path)
    if path.is_file():
        stat = path.stat()
        return {"kind": "file", "sha256": file_hash(path), "size": stat.st_size,
                "mtime_ns": stat.st_mtime_ns, "files": 1}
    if not path.is_dir():
        raise FileNotFoundError(f"artifact not found: {path}")
    entries, total, newest = [], 0, 0
    for item in sorted(entry for entry in path.rglob("*") if entry.is_file()):
        stat = item.stat()
        relative = item.relative_to(path).as_posix()
        total += stat.st_size
        newest = max(newest, stat.st_mtime_ns)
        if stat.st_size <= SMALL_FILE_LIMIT:
            entries.append(f"{relative}\t{stat.st_size}\t{file_hash(item)}")
        else:
            entries.append(f"{relative}\t{stat.st_size}")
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
    if (not isinstance(document, dict)
            or document.get("migration_version") != LEGACY_MIGRATION_VERSION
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


def discover_legacy_artifacts(speaker: str, *, experiment_root: Path | None = None,
                              export_root: Path | None = None,
                              model_root: Path | None = None,
                              identity: str | None = None,
                              dataset_digest: str | None = None,
                              parameters: dict | None = None) -> list[Path]:
    """Pre-marker experiments, exports and stale installed bundles the guard cannot verify."""
    experiment_root = (ROOT / "thirdparty/rvc/logs" if experiment_root is None
                       else Path(experiment_root))
    export_root = (ROOT / "thirdparty/rvc/assets/weights" if export_root is None
                   else Path(export_root))
    prefix = f"tf2hu_{speaker}_ft_"
    found: list[Path] = []
    if model_root is not None and identity and dataset_digest and parameters:
        # Installed models and candidates whose identity moved under unchanged
        # data and recipe. Without this the guard refuses retraining forever.
        roots = [Path(model_root) / speaker]
        candidate_root = Path(model_root) / "_candidates" / speaker
        if candidate_root.is_dir():
            roots.extend(sorted(path for path in candidate_root.iterdir() if path.is_dir()))
        for path in roots:
            if identity_migration_needed(path, identity, dataset_digest, parameters):
                found.append(path)
    if export_root.is_dir():
        for export in sorted(export_root.glob(f"{prefix}*.pth")):
            experiment_name = re.sub(r"_e[0-9]+_s[0-9]+$", "", export.stem)
            if not (experiment_root / experiment_name / "attempt.json").is_file():
                found.append(export)
    if experiment_root.is_dir():
        for experiment in sorted(entry for entry in experiment_root.iterdir()
                                 if entry.is_dir() and entry.name.startswith(prefix)):
            if not (experiment / "attempt.json").is_file() and any(experiment.iterdir()):
                found.append(experiment)
    return found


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
    pending, recorded = [], {}
    for artifact in discover_legacy_artifacts(speaker, experiment_root=experiment_root,
                                              export_root=export_root,
                                              model_root=model_root, identity=identity,
                                              dataset_digest=dataset_digest,
                                              parameters=parameters):
        key = str(artifact)
        if key in document["artifacts"]:
            continue
        pending.append(artifact)
        if dry_run:
            continue
        if model_root is not None and Path(model_root) in artifact.parents:
            kind = "installed-model" if artifact.parent == Path(model_root) else "candidate"
        else:
            kind = "experiment" if artifact.is_dir() else "export"
        recorded[key] = {**artifact_fingerprint(artifact), "kind": kind,
                         "speaker": speaker,
                         "recorded_at": datetime.now(timezone.utc).isoformat(timespec="seconds")}
    if recorded:
        document["artifacts"].update(recorded)
        write_record(path, document)
    return {"speaker": speaker, "recorded": len(recorded), "would_record": len(pending),
            "dry_run": dry_run, "artifacts": sorted(recorded)}


def _require_migrated(migration: dict, artifact: Path, *, kind: str | None = None) -> None:
    entry = migration["artifacts"].get(str(artifact))
    if entry is None:
        kind = kind or ("experiment" if artifact.is_dir() else "export")
        raise ValueError(
            f"unmarked historical RVC {kind}; explicit migration required: {artifact}")
    if entry.get("sha256") != artifact_fingerprint(artifact)["sha256"]:
        raise ValueError(
            f"legacy RVC artifact changed since migration; re-migrate explicitly: {artifact}")


def guard_identity_migration(root: Path, speaker: str, identity: str,
                             dataset_digest: str, parameters: dict, *,
                             experiment_root: Path | None = None,
                             export_root: Path | None = None,
                             migration_path: Path | None = None) -> None:
    """Refuse implicit retraining when code-hash migration changes identity."""
    root = Path(root)
    migration = load_legacy_migration(
        DEFAULT_MIGRATION_PATH if migration_path is None else Path(migration_path))
    paths = [root / speaker]
    candidate_root = root / "_candidates" / speaker
    if candidate_root.is_dir():
        paths.extend(sorted(path for path in candidate_root.iterdir() if path.is_dir()))
    for path in paths:
        if identity_migration_needed(path, identity, dataset_digest, parameters):
            _require_migrated(migration, path, kind="installed model")

    experiment_root = (ROOT / "thirdparty/rvc/logs" if experiment_root is None
                       else Path(experiment_root))
    export_root = (ROOT / "thirdparty/rvc/assets/weights" if export_root is None
                   else Path(export_root))
    prefix = f"tf2hu_{speaker}_ft_"
    if export_root.is_dir():
        for export in sorted(export_root.glob(f"{prefix}*.pth")):
            experiment_name = re.sub(r"_e[0-9]+_s[0-9]+$", "", export.stem)
            marker_path = experiment_root / experiment_name / "attempt.json"
            if not marker_path.is_file():
                _require_migrated(migration, export)
    if not experiment_root.is_dir():
        return
    for experiment in sorted(path for path in experiment_root.iterdir()
                             if path.is_dir() and path.name.startswith(prefix)):
        marker_path = experiment / "attempt.json"
        if not marker_path.is_file():
            if any(experiment.iterdir()):
                _require_migrated(migration, experiment)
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
            dataset = (args.dataset_root / name).resolve()
            digest = dataset_hash(dataset)
            identity = training_identity(
                digest, PARAMETERS,
                [ROOT / "run/rvc_train.py", ROOT / "run/rvc_step.py",
                 PRETRAINED / "f0G48k.pth", PRETRAINED / "f0D48k.pth"])
            summary[name] = migrate_legacy_artifacts(
                name, model_root=args.model_root, identity=identity,
                dataset_digest=digest, parameters=PARAMETERS, dry_run=args.dry_run)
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
                guard_identity_migration(root, speaker, identity, digest, PARAMETERS)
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
