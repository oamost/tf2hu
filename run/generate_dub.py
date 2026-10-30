"""Incremental per-speaker Hungarian voice-line production runner."""

from __future__ import annotations

import argparse
import copy
import csv
from dataclasses import replace
from datetime import datetime, timezone
from functools import lru_cache
import hashlib
import inspect
import json
import math
import os
from pathlib import Path, PurePosixPath
import shutil
import subprocess
import sys
import tempfile
import wave

from run.production_recipe import PlanningSnapshot

ROOT = Path(__file__).resolve().parents[1]

# Versioned shape of the evidence the encoder must return before a final
# artifact may be recorded as published. A digest alone is not a verdict.
FINAL_CHECKS_VERSION = "final_publication/1"
_FINAL_VERDICTS = ("pass", "review", "fail")
_FINAL_MEASUREMENT_KEYS = frozenset((
    "container", "container_ok", "readable", "silent", "duration_s",
    "sample_rate", "sample_rate_ok", "channels", "channels_ok",
    "rms_dbfs", "peak_dbfs", "clipping_ratio"))


def _hash_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _input_hash_file(path: Path, snapshot: PlanningSnapshot | None = None) -> str:
    """Only planning inputs may share measurements; outputs always hash fresh."""
    return snapshot.sha256(path, measure=_hash_file) if snapshot is not None else _hash_file(path)


def _drama_model_identity(snapshot: PlanningSnapshot | None = None) -> dict:
    """Measure the main GGUF and enforce the adapter's declared model pin.

    Match ``verify_pinned_assets``' model identity semantics, but do not repeat
    unrelated CLI/runtime validation here. The caller owns the planning-scope
    cache: neither an adapter size check nor a prior plan proves current bytes.
    """
    from pipeline.drama3_adapter import (DEFAULT_MODEL_PATH, EXPECTED_MODEL_BYTES,
                                         EXPECTED_MODEL_SHA256)

    model = Path(DEFAULT_MODEL_PATH)
    if not model.is_file():
        raise FileNotFoundError(model)
    size = model.stat().st_size
    if size != EXPECTED_MODEL_BYTES:
        raise ValueError(
            f"model size mismatch: expected {EXPECTED_MODEL_BYTES}, got {size}")
    measured = _input_hash_file(model, snapshot)
    if measured != EXPECTED_MODEL_SHA256:
        raise ValueError(
            f"model SHA-256 mismatch: expected {EXPECTED_MODEL_SHA256}, got {measured}")
    return {"expected_sha256": EXPECTED_MODEL_SHA256,
            "verified_sha256": measured, "verified": True,
            "bytes": size, "bytes_expected": EXPECTED_MODEL_BYTES}


def _resume_evidence_matches(old: dict, target: Path) -> bool:
    """Whether the delivered take is still the take the ledger recorded.

    Presence is not proof: a crash, a damaged file or a hand-copied output can
    leave a file that exists but is not the finished line. Resume therefore
    compares the bytes with the digest the ledger recorded, and fails closed
    when the record cannot prove the file.
    """
    recorded = old.get("output_sha256")
    if not recorded or not target.is_file() or target.stat().st_size == 0:
        return False
    try:
        return _hash_file(target) == recorded
    except OSError:
        return False


def _line_hash(line_id: str, rel_path: str, text: str, tags: str,
               tts_text: str, style: str) -> str:
    joined = "\0".join((line_id, rel_path, text, tags, tts_text, style))
    return hashlib.sha256(joined.encode("utf-8")).hexdigest()


def _valid_sha256(value) -> bool:
    return (isinstance(value, str) and len(value) == 64
            and all(char in "0123456789abcdef" for char in value))


class FinalPublicationError(RuntimeError):
    """A final encoded artifact failed the publication boundary checks."""


def _validate_output_target(target: str | Path, *, output_root: str | Path,
                            rel_path: str | None = None) -> Path:
    """Reject escaping or malformed overlay targets before any filesystem write.

    ``output_root`` is the installable output tree. A target must resolve inside
    it, and when a relative game path is supplied it must be exactly the
    ``sound/vo/<rel_path>`` mapping used by the runner. Symlinked parents are
    resolved, so a link pointing outside the output tree is rejected too.
    """
    target = Path(target)
    if "\x00" in str(target):
        raise ValueError("invalid output target: NUL byte")
    root = Path(output_root)
    if rel_path is not None:
        if not isinstance(rel_path, str) or not rel_path:
            raise ValueError(f"invalid line path: {rel_path!r}")
        if "\\" in rel_path:
            raise ValueError(f"invalid line path with backslash: {rel_path!r}")
        pure = PurePosixPath(rel_path)
        if pure.is_absolute() or any(part in ("..", "") for part in pure.parts):
            raise ValueError(f"invalid line path: {rel_path!r}")
        expected = root / "sound" / "vo" / Path(*pure.parts)
        if target.resolve(strict=False) != expected.resolve(strict=False):
            raise ValueError(
                f"output target does not match line path {rel_path!r}: {target}")
    resolved_root = root.resolve(strict=False)
    resolved_target = target.resolve(strict=False)
    if resolved_target == resolved_root or not resolved_target.is_relative_to(resolved_root):
        raise ValueError(f"output target escapes output root: {str(target)!r}")
    return resolved_target


def _grade_final_candidate(candidate: Path, *, target_seconds: float | None,
                           expected_container: str, sample_rate: int,
                           runner) -> dict:
    """Measure the decoded encoded artifact with the existing audio-QA policy.

    These are the existing file-level checks, not a calibrated true-peak or
    full perceptual gate. They detect unreadable/empty output, silence,
    channel/rate/container drift, clipping and duration drift in the bytes that
    would actually be installed.
    """
    from qa.audio_qa import QaThresholds, inspect_audio_file, score_take
    thresholds = replace(QaThresholds(), expected_sample_rate=int(sample_rate),
                         expected_channels=1)
    measurements = inspect_audio_file(
        candidate, target_seconds=target_seconds,
        expected_container=expected_container, thresholds=thresholds, runner=runner)
    scored = score_take(measurements, thresholds)
    return {"passed": scored["verdict"] == "pass", "verdict": scored["verdict"],
            "score": scored["score"],
            "problems": list(scored["failures"]) + list(scored["warnings"]),
            "measurements": measurements}


def _require_final_checks(checks, *, sha256: str, require_pass: bool,
                          output_path=None, rel_path: str | None = None) -> dict:
    """Reject any encoder result that is not a complete, bound final verdict.

    The runner may not infer publication success from a returned hash: the
    encoder has to hand back a versioned record with an explicit boolean
    ``passed``, the grade/validator evidence behind it, and a digest matching
    the bytes actually written. Production additionally requires ``passed`` to
    be true; an explicit isolated audition may carry a false verdict so the
    failure stays visible in the ledger.
    """
    def reject(reason):
        raise FinalPublicationError("final_publication_rejected: " + reason)

    if not isinstance(checks, dict):
        reject("encoder returned no final verdict")
    if checks.get("version") != FINAL_CHECKS_VERSION:
        reject(f"final verdict version is not {FINAL_CHECKS_VERSION!r}")
    if not _valid_sha256(checks.get("sha256")) or checks["sha256"] != sha256:
        reject("final verdict is not bound to published bytes")
    passed = checks.get("passed")
    if not isinstance(passed, bool):
        reject("final verdict has no explicit boolean pass/fail")
    if checks.get("verdict") not in _FINAL_VERDICTS:
        reject("final verdict label is malformed")
    if (passed and checks["verdict"] != "pass") or (
            not passed and checks["verdict"] == "pass"):
        reject("final verdict label contradicts its pass/fail")
    if not isinstance(checks.get("problems"), list):
        reject("final verdict problems are malformed")
    grade = checks.get("grade")
    if not isinstance(grade, dict):
        reject("final grade evidence is missing")
    if not isinstance(grade.get("passed"), bool):
        reject("final grade evidence has no explicit boolean pass/fail")
    if grade.get("verdict") not in _FINAL_VERDICTS:
        reject("final grade verdict label is malformed")
    if (grade["passed"] and grade["verdict"] != "pass") or (
            not grade["passed"] and grade["verdict"] == "pass"):
        reject("final grade verdict label contradicts its pass/fail")
    if not isinstance(grade.get("problems"), list):
        reject("final grade problems are malformed")
    measurements = grade.get("measurements")
    if (not isinstance(measurements, dict)
            or not _FINAL_MEASUREMENT_KEYS <= set(measurements)):
        reject("final grade measurements are incomplete")
    validator = checks.get("validator")
    if not isinstance(validator, dict):
        reject("final validator evidence is missing")
    if not isinstance(validator.get("passed"), bool):
        reject("final validator evidence has no explicit boolean pass/fail")
    # The production validator currently exposes `passed` plus a gate and an
    # optional verifier, but no verdict label. If a producer supplies a label,
    # validate it rather than silently accepting contradictory extra evidence.
    if "verdict" in validator:
        if validator["verdict"] not in _FINAL_VERDICTS:
            reject("final validator verdict label is malformed")
        if (validator["passed"] and validator["verdict"] != "pass") or (
                not validator["passed"] and validator["verdict"] == "pass"):
            reject("final validator verdict label contradicts its pass/fail")
    if not isinstance(validator.get("problems"), list):
        reject("final validator problems are malformed")
    gate = validator.get("gate")
    if not isinstance(gate, dict):
        reject("final validator gate evidence is missing")
    if not isinstance(gate.get("passed"), bool):
        reject("final validator gate has no explicit boolean pass/fail")
    if "verdict" in gate:
        if gate["verdict"] not in _FINAL_VERDICTS:
            reject("final validator gate verdict label is malformed")
        if (gate["passed"] and gate["verdict"] != "pass") or (
                not gate["passed"] and gate["verdict"] == "pass"):
            reject("final validator gate verdict label contradicts its pass/fail")
    if not isinstance(gate.get("path"), str) or not gate["path"]:
        reject("final validator gate path is missing")
    if "verifier" not in validator:
        reject("final validator identity evidence is missing")
    verifier = validator["verifier"]
    if isinstance(verifier, dict) and "verdict" in verifier:
        if not isinstance(verifier.get("passed"), bool):
            reject("final verifier verdict has no explicit boolean pass/fail")
        if verifier["verdict"] not in _FINAL_VERDICTS:
            reject("final verifier verdict label is malformed")
        if (verifier.get("passed") is True and verifier["verdict"] != "pass") or (
                verifier.get("passed") is False and verifier["verdict"] == "pass"):
            reject("final verifier verdict label contradicts its pass/fail")
    if passed != (grade["passed"] and validator["passed"]):
        reject("final verdict contradicts its own evidence")
    if passed and checks["verdict"] == "fail":
        reject("final verdict is labelled fail but marked passed")

    normalized = copy.deepcopy(checks)
    if output_path is not None:
        declared = normalized.get("output_path")
        target = Path(output_path)
        if declared is not None:
            if (not isinstance(declared, str)
                    or Path(declared).resolve(strict=False)
                    != target.resolve(strict=False)):
                reject("final verdict describes a different output")
        normalized["output_path"] = str(target)
    if rel_path is not None:
        declared_rel = normalized.get("output_rel_path")
        if declared_rel is not None and declared_rel != rel_path:
            reject("final verdict describes a different line path")
        normalized["output_rel_path"] = rel_path
    identity = (rel_path or normalized.get("output_rel_path")
                or (str(output_path) if output_path is not None else None)
                or normalized.get("output_path"))
    if not identity:
        reject("final verdict has no output identity")
    normalized["version"] = FINAL_CHECKS_VERSION
    # The staging candidate is deleted after publication, so durable evidence
    # must identify the installed artifact instead of a dead temporary path.
    normalized["validator"]["gate"]["path"] = identity
    if require_pass and not passed:
        reject("final verdict did not pass: " + "; ".join(
            checks.get("problems") or ["no reason recorded"]))
    return normalized


def _ledger_final_checks(checks: dict, sha256: str, *, output_path=None,
                         output_rel_path: str | None = None) -> dict:
    """Keep a bounded, hash-bound final verdict for the ledger."""
    grade = checks.get("grade") or {}
    measurements = grade.get("measurements") or {}
    validator = checks.get("validator") or {}
    gate = dict(validator.get("gate") or {})
    identity = (output_rel_path
                or (str(output_path) if output_path is not None else None)
                or gate.get("path"))
    if identity:
        gate["path"] = identity
    return {
        "version": checks.get("version", FINAL_CHECKS_VERSION),
        "sha256": sha256,
        "passed": checks.get("passed"),
        "verdict": checks.get("verdict"),
        "problems": list(checks.get("problems") or []),
        "measurements": {key: measurements.get(key) for key in (
            "container", "container_ok", "readable", "silent", "duration_s",
            "duration_ratio", "sample_rate", "sample_rate_ok", "channels",
            "channels_ok", "rms_dbfs", "peak_dbfs", "clipping_ratio")},
        "gate": gate,
        "verifier": validator.get("verifier"),
        "output_path": (str(output_path) if output_path is not None
                        else checks.get("output_path")),
        "output_rel_path": output_rel_path,
    }


def _rvc_stage_capture(item: dict) -> dict | None:
    """RVC stage boundary capture for the ledger.

    Persists the exact converted RVC bytes/hash, seed and the effective
    selected model/index identity from the producer's stage record.  Skipped
    or unknown stages are preserved as-is; an item without an RVC stage
    carries no capture instead of invented measurements.
    """
    for record in item.get("stages") or []:
        if not isinstance(record, dict) or record.get("stage") != "rvc.converted":
            continue
        options = record.get("options") or {}
        detail = record.get("detail") or {}
        return {
            "stage": record.get("stage"),
            "status": record.get("status"),
            "output_sha256": record.get("output_sha256"),
            "output_bytes": record.get("output_bytes"),
            "artifact": record.get("artifact"),
            "seed": record.get("seed"),
            "index_rate": options.get("index_rate"),
            "model_sha256": detail.get("model_sha256"),
            "index_sha256": detail.get("index_sha256"),
            "index_present": detail.get("index_present"),
            "reason": detail.get("reason"),
        }
    return None


def _dsp_stage_capture(row: dict, take: Path | None,
                       dsp_metadata: dict | None) -> dict:
    """DSP stage boundary capture for the ledger.

    Persists the processed DSP bytes/hash and the effective effect profile.
    Variants without a DSP stage are recorded as not applied, never as an
    accepted processing; a failed stage aborts the batch before any capture
    is written.
    """
    from mapping import variant_profiles
    variant = row["variant"]
    applied = variant in ("mvm_normal", "mvm_giant", "pyro_mask")
    capture = {"variant": variant, "applied": applied,
               "output_sha256": None, "output_bytes": None, "profile": None}
    if not applied:
        return capture
    take = Path(take)
    profile: dict = {}
    if isinstance(dsp_metadata, dict):
        for key in ("pitch_ratio", "english_f0_hz"):
            if dsp_metadata.get(key) is not None:
                profile[key] = dsp_metadata[key]
    spec = variant_profiles.VARIANT_SPECS[variant]
    if "pitch_ratio" in profile:
        profile["ffmpeg_filter"] = variant_profiles.build_mvm_ffmpeg_filter(
            profile["pitch_ratio"], giant=(variant == "mvm_giant"))
    else:
        profile["ffmpeg_filter"] = spec.ffmpeg_filter
    capture.update({
        "output_sha256": _hash_file(take),
        "output_bytes": take.stat().st_size,
        "profile": profile})
    return capture


def _final_stage_capture(target: Path, actual_sha256: str, final_checks: dict,
                         previous_entry: dict | None) -> dict:
    """Final stage boundary capture for the ledger.

    Persists the actual encoded identity (sha256/bytes/container) and the
    decoded-final measurements bound to that hash, plus the retry parent
    link when this take replaces an earlier one.  Absent historical values
    stay ``None``; nothing is invented.
    """
    grade = final_checks.get("grade") or {}
    measurements = grade.get("measurements") or {}
    capture = {
        "encoded": {
            "sha256": actual_sha256,
            "bytes": target.stat().st_size,
            "container": target.suffix.lower().lstrip("."),
        },
        "decoded": {
            "sha256": final_checks.get("sha256"),
            "measurements": {key: measurements.get(key) for key in (
                "container", "readable", "silent", "duration_s",
                "duration_ratio", "sample_rate", "channels",
                "rms_dbfs", "peak_dbfs", "clipping_ratio")},
        },
        "parent_sha256": None,
    }
    if isinstance(previous_entry, dict) and previous_entry.get("output_sha256"):
        capture["parent_sha256"] = previous_entry["output_sha256"]
    return capture


@lru_cache(maxsize=1)
def _source_by_path() -> dict[str, dict]:
    from mapping.build_lines import build
    return {row["id"]: row for row in build()}


def load_speaker_lines(speaker: str, *, apply_accents: bool = True,
                       delivery_match_refs: bool = False, ref_count: int = 3,
                       input_root: str | Path = ROOT / "input") -> list[dict]:
    path = ROOT / "translation" / f"{speaker}.tsv"
    from mapping import path_map
    sources = _source_by_path()
    from mapping.reference_set import (mann_brothers_text, references_for_line,
                                       voice_owner_for_path)
    from mapping.variant_profiles import resolve_line_dsp_variant
    accents = None
    if apply_accents:
        from qa.accent_directions import prefix_for
        accents = prefix_for
    result = []
    with path.open(encoding="utf-8", newline="") as stream:
        for row in csv.DictReader(stream, delimiter="\t"):
            if row["id"] in path_map.DROPPED_TRANSLATED_IDS:
                continue
            line_id, rel_path = row["id"], row["path"]
            style = (accents(speaker, line_id) or "") if accents else ""
            tts_text = (row.get("tts_text") or "").strip()
            if speaker == "mann_brothers" and tts_text:
                # Shared Redmond/Blutarch lines: engine speaker slots, one
                # reference per slot (mapping owns the TF2 binding).
                tts_text = mann_brothers_text(tts_text)
            source = sources.get(rel_path, {})
            owner = voice_owner_for_path(rel_path, speaker)
            variant = resolve_line_dsp_variant(rel_path, speaker=speaker)
            line = {"line_id": line_id, "rel_path": rel_path,
                           "hungarian": row["hungarian"], "tags": row["tags"],
                           "tts_text": tts_text,
                           "style": style, "seconds": float(source.get("seconds", -1.0)),
                           "english": source.get("english", ""),
                           "delivery": source.get("delivery", ""),
                           "voice_speaker": owner, "variant": variant,
                           "target_output_path": str(Path("sound/vo") / rel_path),
                           "line_hash": _line_hash(line_id, rel_path, row["hungarian"],
                                                   row["tags"], tts_text,
                                                   style + "\0" + owner + "\0" + variant)}
            if delivery_match_refs:
                line["references"] = references_for_line(
                    owner, delivery=line["delivery"], tags=line["tags"], path=rel_path,
                    count=ref_count, input_root=input_root)
            result.append(line)
    return sorted(result, key=lambda row: (row["line_id"], row["rel_path"]))


def _refs_hash(references, *, snapshot: PlanningSnapshot | None = None) -> str:
    """Bind a reference pack to audio bytes, not just filenames/transcripts.

    Older ledgers hashed only path and text, so their entries intentionally cannot
    match this version. An absent source is represented explicitly (for synthetic
    fixtures and diagnostics) rather than mistaken for a real audio digest.
    """
    value = []
    for ref in references:
        path = Path(ref.audio_path)
        value.append({"audio_path": ref.audio_path, "text": ref.text,
                      "audio_sha256": _input_hash_file(path, snapshot) if path.is_file() else None})
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True,
                                     separators=(",", ":")).encode("utf-8")).hexdigest()


def _recipe_code_hash(*, snapshot: PlanningSnapshot | None = None) -> str:
    """Fingerprint the pinned local stages used to produce final dub bytes.

    This is calculated per planning process, not stored as a mutable global
    config. Editing a quality-relevant stage invalidates old production takes.
    """
    from run.production_recipe import fingerprint_paths
    sources = ("run/generate_dub.py", "run/production_recipe.py", "pipeline/voice_synth.py",
               "pipeline/synthesis_request.py", "pipeline/drama3_binding.py",
               "pipeline/drama3_adapter.py",
               "pipeline/audio_mastering.py", "pipeline/take_lineage.py",
               "mapping/variant_profiles.py", "mapping/reference_set.py",
               "qa/audio_qa.py")
    return fingerprint_paths({name: ROOT / name for name in sources}, snapshot=snapshot)


def _rvc_code_hash(*, snapshot: PlanningSnapshot | None = None) -> str:
    """The seeded RVC wrapper is not executed by Drama-only takes."""
    from run.production_recipe import fingerprint_paths
    return fingerprint_paths({"pipeline/rvc_seed.py": ROOT / "pipeline/rvc_seed.py",
                              "pipeline/rvc_convert.py": ROOT / "pipeline/rvc_convert.py"}, snapshot=snapshot)


def _python_runtime_inventory(executable: Path, *, packages: tuple[str, ...],
                              env: dict[str, str], script_dir: Path | None = None,
                              search_path: list[str] | None = None) -> dict[str, Path | None]:
    """Locate code using the selected interpreter, without importing ML packages.

    A seeded RVC process starts at pipeline/rvc_seed.py, not at its venv's
    lexically first site-packages directory. PathFinder respects that process's
    PYTHONPATH, .pth files and namespace packages without initializing Torch/CUDA.
    The host uses its current sys.path, including any explicit caller additions.
    """
    probe = '''
import importlib.machinery, json, pathlib, sys, sysconfig
options = json.loads(sys.argv[1])
if options["search_path"] is not None:
    sys.path[:] = options["search_path"]
elif options["script_dir"] is not None:
    sys.path[0] = options["script_dir"]
paths = {"stdlib": sysconfig.get_path("stdlib"),
         "python_environment": str(pathlib.Path(sys.prefix) / "pyvenv.cfg")}
for entry in sys.path:
    path = pathlib.Path(entry)
    if path.is_file() and path.suffix == ".zip":
        paths["stdlib_zip/" + str(path)] = str(path)
    if path.name in ("site-packages", "dist-packages") and path.is_dir():
        for startup in path.glob("*.pth"):
            paths["startup/" + str(startup)] = str(startup)
for name in options["packages"] + ["sitecustomize", "usercustomize"]:
    spec = importlib.machinery.PathFinder.find_spec(name, sys.path)
    key = "package/" + name
    paths[key] = None
    if spec is None:
        continue
    locations = list(spec.submodule_search_locations or ())
    if locations:
        paths[key] = locations[0]
        for index, location in enumerate(locations[1:], 1):
            paths[key + "/namespace/" + str(index)] = location
    elif spec.origin and pathlib.Path(spec.origin).is_file():
        paths[key] = spec.origin
    if paths[key]:
        parent = pathlib.Path(paths[key]).parent
        for library_name in (name + ".libs", name + "_cpu.libs", "_" + name + "_data"):
            library = parent / library_name
            paths["package/" + library_name] = str(library) if library.is_dir() else None
print(json.dumps(paths))
'''
    try:
        result = subprocess.run(
            [str(executable), "-c", probe, json.dumps({"packages": list(packages),
                "script_dir": str(script_dir) if script_dir else None,
                "search_path": search_path})],
            env=env, capture_output=True, text=True, check=True, timeout=30)
        payload = json.loads(result.stdout)
        if not isinstance(payload, dict) or not payload.get("stdlib"):
            raise ValueError("missing stdlib inventory")
        if any(not isinstance(name, str) or (path is not None and not isinstance(path, str))
               for name, path in payload.items()):
            raise ValueError("malformed runtime paths")
    except (OSError, subprocess.SubprocessError, ValueError) as exc:
        raise ValueError(f"cannot inspect selected Python runtime {executable}: {exc}") from exc
    return {name: Path(path) if path is not None else None for name, path in payload.items()}


def _runtime_code_paths(inventory: dict[str, Path | None]) -> dict[str, Path | None]:
    """Exclude disposable bytecode/caches, not package code, native libs or data."""
    files = {}
    for name, path in inventory.items():
        if path is None or not path.is_dir():
            files[name] = path
            continue
        # Bind installed empty namespaces too, without hashing disposable caches.
        files[f"{name}/directory:{path.resolve()}"] = None
        walked = set()
        tree = path.resolve()
        for directory, subdirs, members in os.walk(path, followlinks=True):
            resolved = Path(directory).resolve()
            if not resolved.is_relative_to(tree):
                raise ValueError(f"selected runtime directory escapes its tree: {directory}")
            if resolved in walked:
                raise ValueError(f"selected runtime directory has a cycle/alias: {directory}")
            walked.add(resolved)
            subdirs[:] = sorted(item for item in subdirs if item not in (
                "__pycache__", ".cache", "site-packages", "dist-packages"))
            for member in sorted(members):
                selected = Path(directory) / member
                if selected.suffix in (".pyc", ".pyo"):
                    continue
                if name == "stdlib" and not (selected.suffix == ".py" or ".so" in member):
                    continue
                if selected.is_symlink() and (not selected.resolve().is_relative_to(tree)
                                              or not selected.is_file()):
                    raise ValueError(f"selected runtime member escapes/is missing: {selected}")
                files[f"{name}/{selected.relative_to(path).as_posix()}"] = selected
    return files


def _hubert_index_shards(index_path: Path) -> dict[str, Path]:
    """Bind local Transformers weight_map targets, never filename guesses."""
    try:
        root = index_path.parent.resolve(strict=True)
        if not index_path.resolve(strict=True).is_relative_to(root):
            raise ValueError("index symlink escapes the HuBERT asset directory")
        index = json.loads(index_path.read_text(encoding="utf-8"))
        weight_map = index.get("weight_map") if isinstance(index, dict) else None
        if not isinstance(weight_map, dict) or not weight_map:
            raise ValueError("weight_map must be a nonempty object")
        if any(not isinstance(value, str) or not value.strip() for value in weight_map.values()):
            raise ValueError("weight_map targets must be nonempty strings")
        shards = {}
        for filename in sorted(set(weight_map.values())):
            relative = Path(filename)
            if relative.is_absolute() or ".." in relative.parts:
                raise ValueError(f"shard target must be relative and cannot escape: {filename!r}")
            shard = index_path.parent / relative
            resolved = shard.resolve(strict=True)
            if not resolved.is_relative_to(root):
                raise ValueError(f"shard symlink escapes the HuBERT asset directory: {filename!r}")
            if not resolved.is_file():
                raise ValueError(f"shard target must be a regular file: {filename!r}")
            shards[f"hubert/shard/{relative.as_posix()}"] = shard
        return shards
    except (OSError, UnicodeError, ValueError, RuntimeError) as exc:
        raise ValueError(f"invalid HuBERT weight index {index_path}: {exc}") from exc


def _external_tool_fingerprint(*, ffmpeg: str = "ffmpeg", with_rvc: bool = True,
                                cli_path: Path | None = None, spec_path: Path | None = None,
                                 runtime_dir: Path | None = None, host_python: Path | None = None,
                                 rvc_python: Path | None = None, rvc_root: Path | None = None,
                                 snapshot: PlanningSnapshot | None = None) -> str:
    """Hash the *installed* native tools selected by the production adapters.

    Main GGUF bytes and their declared pin are measured separately once per
    planning scope, not once per tool/RVC selection. Required files fail closed;
    optional packages carry explicit absence. Defaults come from the executed
    adapters' bound arguments, never a guessed root-relative Python installation.
    """
    from pipeline import drama3_adapter
    from run.production_recipe import fingerprint_paths, linked_libraries
    drama_defaults = inspect.signature(drama3_adapter.run_sequence).parameters
    cli_path = Path(cli_path or drama_defaults["cli_path"].default)
    spec_path = Path(spec_path or drama_defaults["spec_path"].default)
    runtime_dir = Path(runtime_dir or drama_defaults["runtime_dir"].default)
    current_host = host_python is None
    host_python = Path(host_python or sys.executable)
    host_env = dict(os.environ)
    drama_env = drama3_adapter.build_env(runtime_dir=runtime_dir)
    if with_rvc:
        from pipeline import rvc_convert
        rvc_defaults = inspect.signature(rvc_convert.convert_batch).parameters
        rvc_root = Path(rvc_root or rvc_defaults["rvc_root"].default)
        rvc_python = Path(rvc_python or rvc_defaults["rvc_python"].default)
        rvc_env = rvc_convert.build_rvc_env(rvc_root=rvc_root)
    else:
        rvc_env = {}
    selection = ("external-tools", ffmpeg, with_rvc, str(cli_path), str(spec_path),
                 str(runtime_dir), str(host_python), current_host,
                 str(rvc_python) if with_rvc else None, str(rvc_root) if with_rvc else None,
                 tuple(sorted(host_env.items())), tuple(sorted(drama_env.items())),
                 tuple(sorted(rvc_env.items())), tuple(sys.path), str(Path.cwd()), str(ROOT),
                 tuple(drama3_adapter.REQUIRED_RUNTIME_LIBS))
    if snapshot is not None and selection in snapshot.values:
        return snapshot.values[selection]

    def memoize(key, measure):
        return snapshot.memoize(key, measure) if snapshot is not None else measure()

    files = {
        "drama3_cli": cli_path, "drama3_spec": spec_path, "planner_python": host_python,
    }
    required = set(files)

    def bind_python(prefix, executable, env, packages, required_packages, **options):
        key = ("python-inventory", str(executable.resolve()), packages, tuple(sorted(env.items())),
               str(options.get("script_dir")), tuple(options.get("search_path") or ()))
        inventory = dict(memoize(key, lambda: _python_runtime_inventory(
            executable, packages=packages, env=env, **options)))
        if prefix == "host_runtime" and current_host:
            # Python reuses an imported module even after sys.path is changed.
            # Bind the NumPy the DSP will actually use, not a newly discovered shadow.
            import numpy
            numpy_dir = Path(numpy.__file__).parent
            inventory["package/numpy"] = numpy_dir
            libraries = numpy_dir.parent / "numpy.libs"
            inventory["package/numpy.libs"] = libraries if libraries.is_dir() else None
        for package in required_packages:
            path = inventory.get(f"package/{package}")
            if path is None or not path.exists():
                raise ValueError(f"required {prefix} package {package!r} is missing")
        key = ("runtime-code-paths", tuple(sorted((name, str(path) if path is not None else None)
                                                 for name, path in inventory.items())))
        for name, path in memoize(key, lambda: _runtime_code_paths(inventory)).items():
            files[f"{prefix}/{name}"] = path
        # NumPy's extensions can select BLAS/Fortran/system libraries outside
        # numpy.libs. Inspect their ELF dependencies in this Python's loader env.
        numpy_dir = inventory.get("package/numpy")
        if numpy_dir is not None and numpy_dir.is_dir():
            for extension in sorted(numpy_dir.rglob("*.so")):
                relative = extension.relative_to(numpy_dir).as_posix()
                bind_links(f"{prefix}/numpy_native/{relative}", extension, env)

    def bind_links(prefix, executable, env):
        key = ("linked-libraries", str(executable.resolve()), tuple(sorted(env.items())))
        for name, path in memoize(key, lambda: linked_libraries(executable, env=env)).items():
            files[f"{prefix}_link/{name}"] = path

    def bind_tool(prefix, command, env, *, cwd=None):
        search = env.get("PATH", os.defpath)
        if cwd is not None:
            search = os.pathsep.join(str(Path(item) if Path(item).is_absolute() else cwd / item)
                                     for item in search.split(os.pathsep))
        resolved = shutil.which(str(command), path=search)
        if resolved is None:
            raise ValueError(f"required executable {prefix!r} is missing: {command}")
        files[prefix] = Path(resolved)
        required.add(prefix)
        loader_env = dict(env)
        if cwd is not None and "LD_LIBRARY_PATH" in loader_env:
            # ldd runs in the planner's cwd; the RVC codec subprocess starts
            # after infer/cli.py chdirs. Preserve $ORIGIN expansion by ld.so.
            loader_env["LD_LIBRARY_PATH"] = os.pathsep.join(
                item if Path(item).is_absolute() or item.startswith(("$ORIGIN", "${ORIGIN}"))
                else str(cwd / item)
                for item in loader_env["LD_LIBRARY_PATH"].replace(";", os.pathsep).split(os.pathsep))
        bind_links(prefix, files[prefix], loader_env)

    bind_python("host_runtime", host_python, host_env, ("numpy",), ("numpy",),
                search_path=list(sys.path))
    bind_tool("ffmpeg", ffmpeg, host_env)
    bind_links("drama3_cli", cli_path, drama_env)
    bind_links("planner_python", host_python, host_env)
    for name in drama3_adapter.REQUIRED_RUNTIME_LIBS:
        key = f"drama3_runtime/{name}"
        files[key] = runtime_dir / name
        required.add(key)
    # Exact imports are discovered structurally; do not import configs.config:
    # its module initialization probes CUDA and can mutate runtime state.
    if with_rvc:
        rvc = rvc_root
        for name in ("infer/cli.py", "infer/audio.py", "infer/hubert.py",
                     "infer/rmvpe.py", "infer/fcpe.py", "infer/vc/pipeline.py",
                     "infer/vc/modules.py", "infer/vc/utils.py", "infer/module/models.py",
                     "infer/module/modules.py", "infer/module/commons.py",
                     "infer/module/attentions.py", "infer/module/transforms.py",
                     "configs/config.py", "tools/file_io.py", "tools/cuda_graph.py",
                     "tools/progress.py", "i18n/i18n.py", "configs/config.json",
                     "configs/v1/32k.json", "configs/v1/40k.json", "configs/v1/48k.json",
                     "configs/v2/32k.json", "configs/v2/48k.json",
                     "i18n/locale/en_US.json"):
            files[f"rvc/{name}"] = rvc / name
            if name not in ("infer/fcpe.py", "configs/config.json"):
                required.add(f"rvc/{name}")
        for package in ("infer", "infer/vc", "infer/module", "configs", "tools", "i18n"):
            files[f"rvc/{package}/__init__.py"] = rvc / package / "__init__.py"
        auxiliary = {f"hubert/{name}": rvc / "assets/hubert_base" / name
                     for name in ("config.json", "preprocessor_config.json")}
        # infer/cli.py uses setdefault, preserving an inherited override. Relative
        # overrides resolve after the CLI chdirs to PROJECT_ROOT.
        rmvpe = Path(rvc_env.get("rmvpe_root", str(rvc / "assets/rmvpe")))
        if not rmvpe.is_absolute():
            rmvpe = rvc / rmvpe
        auxiliary["rmvpe/rmvpe.pt"] = rmvpe / "rmvpe.pt"
        for name, path in auxiliary.items():
            if not path.is_file():
                raise ValueError(f"required RVC auxiliary asset {name!r} must be a regular file: {path}")
        files.update(auxiliary)
        required.update(auxiliary)
        # Transformers prefers safetensors when present. Bind those optional
        # representations (and sharded inventories) as well as today's .bin.
        hubert = rvc / "assets/hubert_base"
        representations = ("pytorch_model.bin", "model.safetensors", "model.safetensors.index.json",
                           "pytorch_model.bin.index.json")
        for name in representations:
            path = hubert / name
            if (path.exists() or path.is_symlink()) and not path.is_file():
                raise ValueError(f"HuBERT representation must be a regular file: {path}")
            files[f"hubert/{name}"] = path
            if name.endswith(".index.json") and path.is_file():
                shards = _hubert_index_shards(path)
                files.update(shards)
                required.update(shards)
        if not any((hubert / name).is_file() for name in representations):
            raise ValueError(f"required HuBERT weights are missing: {hubert}")
        for pattern in ("model-*.safetensors", "pytorch_model-*.bin"):
            for shard in sorted(hubert.glob(pattern)):
                if not shard.is_file():
                    raise ValueError(f"required HuBERT weight shard must be a regular file: {shard}")
                files[f"hubert/{shard.name}"] = shard
        files["rvc_python"] = rvc_python
        required.update(("rvc_python", "rvc/infer/cli.py"))
        bind_python("rvc_runtime", rvc_python, rvc_env,
                    ("torch", "torchaudio", "nvidia", "numpy", "scipy", "librosa", "faiss",
                     "soundfile", "_soundfile", "av", "transformers", "ffmpeg", "numba",
                     "llvmlite", "sklearn", "safetensors", "tokenizers", "huggingface_hub",
                     "packaging", "requests", "pydub", "decorator", "parselmouth",
                     "cffi", "_cffi_backend", "soxr", "joblib", "threadpoolctl", "tqdm",
                     "yaml", "regex", "filelock", "fsspec", "networkx", "sympy", "jinja2",
                     "mpmath", "markupsafe", "audioread", "lazy_loader", "pooch", "msgpack",
                     "typing_extensions", "past", "future"),
                     ("torch", "numpy", "scipy", "librosa", "faiss", "soundfile", "av",
                     "transformers", "parselmouth", "typing_extensions", "past", "future"),
                    script_dir=ROOT / "pipeline")
        bind_links("rvc_python", rvc_python, rvc_env)
        # RVC's ffmpeg-python uses PATH in its own subprocess environment.
        bind_tool("rvc_ffmpeg", "ffmpeg", rvc_env, cwd=rvc.resolve())
        bind_tool("rvc_ffprobe", "ffprobe", rvc_env, cwd=rvc.resolve())
    for name in required:
        if files[name] is None or not files[name].is_file():
            raise ValueError(f"required runtime asset {name!r} must be a regular file: {files[name]}")
    result = fingerprint_paths(files, required=frozenset(required), snapshot=snapshot)
    if snapshot is not None:
        snapshot.values[selection] = result
    return result


def _production_recipe_hash(*, owner: str, references, refs_hash: str,
                            variant: str, model_dir: Path | None,
                            model_hash: str | None, seed: int,
                            cpu_expert_layers: int, index_sha256: str | None,
                            source_sha256: str | None,
                            source_seconds: float | None,
                             external_tools_sha256: str,
                             drama_model_identity: dict,
                             code_sha256: str | None = None) -> str:
    """Stable, versioned resume identity distinct from the historical profile hash.

    Profile hashing describes synthesis inputs; this record additionally binds
    reference bytes, selected RVC index, downstream code, and runtime options.
    An absent/old recipe hash must never match a current production recipe.
    """
    from pipeline.synthesis_request import Sampling
    from pipeline.voice_synth import SpeakerVoiceProfile, profile_fingerprint

    profile = SpeakerVoiceProfile(speaker_id=owner, references=references,
                                  sampling=Sampling(seed=seed, max_tokens=512),
                                  rvc_model_dir=model_dir if model_hash else None)
    # The per-line original is used for English-matched DSP, loudness and
    # duration QA, independently of the speaker's TTS reference pack.
    payload = {"version": "production-recipe-v5", "profile": profile_fingerprint(profile),
               "drama_model_identity": drama_model_identity,
               "references_sha256": refs_hash, "source_sha256": source_sha256,
               "source_seconds": source_seconds, "model_sha256": model_hash,
               "index_sha256": index_sha256 if model_hash else None,
               "variant": variant, "cpu_expert_layers": cpu_expert_layers,
                "context_length": 2048, "code_sha256": code_sha256 or _recipe_code_hash(),
               "external_tools_sha256": external_tools_sha256}
    canonical = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _checked_candidate(owner: str, path: str | Path, *, model_store: str | Path,
                       dataset_root: str | Path) -> tuple[Path, str]:
    """Check an explicit preview bundle without accepting or promoting its gate."""
    from run.rvc_retrain import PARAMETERS, PINNED, PRETRAINED, check_adoption
    from run.rvc_train import dataset_hash

    store = Path(model_store).absolute()
    directory = Path(path).absolute()
    identity = directory.name
    if (len(identity) != 64 or any(char not in "0123456789abcdef" for char in identity)
            or directory != store / "_candidates" / owner / identity):
        raise ValueError(f"{owner}: candidate must be under model_store/_candidates/{owner}/<training_identity>")
    # Inspect the original spelling, not resolve(): resolving first erases evidence
    # that a path component or selected inference input redirected to other bytes.
    for item in (store, directory, *directory.parents):
        if item.is_symlink():
            raise ValueError(f"{owner}: symlink in candidate path or bundle: {item}")
    # The converter selects these exact names, not archival aliases elsewhere in
    # the bundle. An unused alias may be a symlink; a selected input may not.
    for item in (directory / name for name in ("model.pth", "provenance.txt", "index.faiss")):
        if item.is_symlink():
            raise ValueError(f"{owner}: symlink in candidate path or bundle: {item}")
    for name in ("model.pth", "provenance.txt"):
        if not (directory / name).is_file():
            raise ValueError(f"{owner}: missing candidate {name}: {directory}")
    try:
        digest = dataset_hash(Path(dataset_root) / owner)
        record = check_adoption(directory, digest)
    except (OSError, ValueError, UnicodeError, TypeError, IndexError) as exc:
        raise ValueError(f"{owner}: candidate lineage invalid: {exc}") from exc
    if record.get("training_identity") != identity:
        raise ValueError(f"{owner}: candidate training_identity differs from directory")
    if record.get("pretrained") != PINNED:
        raise ValueError(f"{owner}: candidate pinned pretrained hashes differ")
    if record.get("training_parameters") != PARAMETERS:
        raise ValueError(f"{owner}: candidate recorded training parameters differ")
    code = record.get("training_code")
    code_files = ("run/rvc_train.py", "run/rvc_step.py")
    if not isinstance(code, dict) or set(code) != set(code_files):
        raise ValueError(f"{owner}: candidate training code lineage differs")
    # rvc_step.py is the recipe: it loads the data, runs the epochs and exports the
    # weights, so a candidate made by different bytes of it is not previewable. The
    # supervisor only launches that exact command and collects evidence, and the
    # command itself is verified below, so a later edit there (a log detail, say)
    # does not change what produced the weights. Tolerating it silently would hide
    # drift, so it is logged instead.
    step_file, supervisor_file = "run/rvc_step.py", "run/rvc_train.py"
    if code[step_file] != _hash_file(ROOT / step_file):
        raise ValueError(f"{owner}: candidate training step lineage differs")
    if code[supervisor_file] != _hash_file(ROOT / supervisor_file):
        _log("candidate-lineage-supervisor", owner=owner,
             recorded=code[supervisor_file][:12], current=_hash_file(ROOT / supervisor_file)[:12])
    dependencies = {str(ROOT / name): code[name] for name in code_files}
    dependencies.update({str(PRETRAINED / name): digest for name, digest in PINNED.items()})
    payload = {"dataset": digest, "parameters": record["training_parameters"],
               "dependencies": dependencies}
    expected_identity = hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()
    if identity != expected_identity:
        raise ValueError(f"{owner}: candidate training_identity differs from dataset and pinned lineage")
    command = record["command"]

    def value(flag):
        if command.count(flag) != 1 or command.index(flag) + 1 >= len(command):
            raise ValueError(f"{owner}: candidate training command missing {flag}")
        return command[command.index(flag) + 1]

    expected = {"--speaker": owner, "--output": str(directory),
                "--attempt-id": identity, "--dataset-hash": digest,
                "--pretrain-g": str(PRETRAINED / "f0G48k.pth"),
                "--pretrain-d": str(PRETRAINED / "f0D48k.pth")}
    for flag, target in expected.items():
        if value(flag) != target:
            raise ValueError(f"{owner}: candidate training command differs: {flag}")
    return directory, record["model_hash"]


def plan_speaker(speaker: str, *, output_root: str | Path = ROOT / "output",
                 model_store: str | Path = Path("/prod/audiomodels/tf2hu"),
                 ledger: dict | None = None, ref_count: int = 3,
                 seed: int = 42, cpu_expert_layers: int = 14,
                 apply_accents: bool = True, require_rvc: bool = False,
                 delivery_match_refs: bool = False,
                 input_root: str | Path = ROOT / "input",
                 allow_unvalidated: bool = False,
                 signoff_record: str | Path | None = None,
                 production_record: str | Path | None = None,
                 production_store=None,
                 explicit_preview: bool = False,
                 candidate_models: dict[str, str | Path] | None = None,
                 candidate_dataset_root: str | Path = ROOT / "bin/staging/rvc/dataset",
                 _model_identity_cache: dict | None = None,
                 snapshot: PlanningSnapshot | None = None) -> dict:
    """Plan one speaker's work.

    The voice path is part of a line's identity: a take produced through RVC is
    not interchangeable with one that is not, so the recorded model hash must
    match the path requested now. Without this, switching the production path
    would leave previously converted lines looking complete.
    Keep the line's own voice speaker when borrowing a model so robot DSP is unaffected.
    An omitted snapshot starts a fresh scope. An injected snapshot is exclusively
    for this immutable planning pass, never rendering or final/output QA.
    """
    from mapping.reference_set import (references_for, references_for_line,
                                       voice_donor_for, voice_owner_for_path,
                                       PRODUCTION_SPEAKERS)
    from mapping.variant_profiles import resolve_line_dsp_variant
    from qa.signoff import (DEFAULT_PRODUCTION_RECORD, ProductionDecisionStore,
                            ProductionEligibility,
                            evaluate_production_eligibility)

    snapshot = snapshot if snapshot is not None else PlanningSnapshot()

    def model_evidence(directory):
        from run.rvc_readiness import _evidence
        key = ("model-evidence", str(directory.resolve()))
        if key not in snapshot.values:
            evidence = _evidence(directory, None)
            if evidence["model_hash"] is not None:
                snapshot.record_sha256(directory / "model.pth", evidence["model_hash"])
            snapshot.values[key] = evidence
        return snapshot.values[key]

    if production_store is not None and production_record is not None:
        raise ValueError("provide only one of production_record or production_store")
    if production_store is None:
        # Standalone planning gets one content-validated snapshot for this pass.
        # The orchestrator may instead pass one refreshed store reused across
        # speakers; an injected store is never re-read per line.
        production_store = ProductionDecisionStore(
            production_record or DEFAULT_PRODUCTION_RECORD)
        production_store.refresh()
    if not isinstance(explicit_preview, bool):
        raise ValueError("explicit_preview must be an explicit bool")
    # The established preview flag is the same authority: an unvalidated model
    # may be sampled only as an explicit, isolated preview.
    explicit_preview = bool(explicit_preview or allow_unvalidated)

    candidates = candidate_models or {}
    if candidate_models is not None and not isinstance(candidate_models, dict):
        raise ValueError("candidate_models must be a speaker-to-directory mapping")
    if candidates and not (require_rvc and allow_unvalidated):
        raise ValueError("candidate_models require require_rvc=True and allow_unvalidated=True")
    if any(not isinstance(owner, str) or owner not in PRODUCTION_SPEAKERS for owner in candidates):
        raise ValueError("candidate_models contains an unknown voice owner")

    def validated_digest(directory):
        """The digest of a bundle whose own record proves this exact model passed.

        Presence is not acceptance: a borrowed voice model is used in production,
        so the donor has to meet the same bar as an own model instead of relying
        on a verdict some other run recorded for different bytes.
        """
        evidence = model_evidence(directory)
        return evidence["model_hash"] if evidence["blocked_reason"] is None else None

    def own_evidence(owner, directory):
        model = directory / "model.pth"
        provenance = directory / "provenance.txt"
        if not model.is_file() or not provenance.is_file():
            return None, "missing trained RVC model"
        try:
            digest = _input_hash_file(model, snapshot)
            record = json.loads(provenance.read_text(encoding="utf-8"))
            if not isinstance(record, dict):
                raise ValueError("provenance is not a record")
        except (OSError, ValueError, UnicodeError):
            return None, "unreadable provenance or model bytes"
        if record.get("model_hash") != digest:
            return None, "provenance model hash differs from current model bytes"
        return digest, None

    def resolve_model(owner):
        if owner in candidates:
            directory, digest = _checked_candidate(owner, candidates[owner],
                                                   model_store=model_store,
                                                   dataset_root=candidate_dataset_root)
            return (directory, digest, False, None, owner,
                    "candidate unvalidated; owner-ear audition only (no production PASS)", None)
        donor = voice_donor_for(owner)
        directory = Path(model_store) / owner
        own_digest = validated_digest(directory)
        selected_donor = donor if donor and own_digest is None else None
        model_owner = selected_donor or owner
        if selected_donor:
            directory = Path(model_store) / selected_donor
            donor_digest = validated_digest(directory)
            reason = None if donor_digest else "missing hash-bound validation PASS for donor"
            if donor_digest:
                from qa.signoff import DEFAULT_RECORD, SignoffStore
                try:
                    veto = SignoffStore(ROOT, signoff_record or DEFAULT_RECORD).donor_veto_for(owner, donor_digest)
                except (OSError, ValueError, UnicodeError) as exc:
                    reason = f"unreadable sign-off record: {exc}"
                    veto = True
                if veto and reason is None:
                    reason = f"owner-ear veto of {selected_donor} donor for current model bytes"
            ready = donor_digest is not None and reason is None
            return directory, donor_digest if ready and require_rvc else None, ready, selected_donor, model_owner, reason, None
        if own_digest:
            return directory, own_digest if require_rvc else None, True, None, owner, None, None
        digest, reason = own_evidence(owner, directory)
        if digest is None:
            return directory, None, False, None, owner, reason, None
        # Only the owner of these bytes may use an ear verdict; donors are
        # resolved above and must independently prove a hash-bound PASS.
        from qa.signoff import DEFAULT_RECORD, SignoffStore
        try:
            acceptance = SignoffStore(ROOT, signoff_record or DEFAULT_RECORD).owner_ear_acceptance_for(owner, digest)
        except (OSError, ValueError, UnicodeError) as exc:
            return directory, None, False, None, owner, f"unreadable sign-off record: {exc}", None
        if acceptance:
            explanation = (f"{acceptance['basis']} acceptance signed {acceptance['date']} "
                           f"for model {digest[:12]}…")
            return directory, digest if require_rvc else None, True, None, owner, None, explanation
        reason = model_evidence(directory)["blocked_reason"]
        if allow_unvalidated:
            return directory, digest if require_rvc else None, False, None, owner, reason, None
        return directory, None, False, None, owner, reason, None

    models = {speaker: resolve_model(speaker)}
    model_dir, model_hash, rvc_ready, voice_donor, model_owner, reason, acceptance_reason = models[speaker]
    references = references_for(speaker, count=ref_count, input_root=input_root)
    refs_hash = _refs_hash(references, snapshot=snapshot)
    # The same default pack may be used by thousands of lines. Hash each distinct
    # pack only once within this planning pass, without persisting a stale cache
    # across invocations or relying on mtimes for content identity.
    reference_hashes = {
        tuple((ref.audio_path, ref.text) for ref in references): refs_hash
    }
    recipe_hashes = {}
    # Standalone planning owns a fresh cache; run_dub shares one only across
    # speakers in this invocation. Keep GGUF hashing independent of RVC mode.
    model_identity_cache = (snapshot.values if _model_identity_cache is None
                            else _model_identity_cache)
    from pipeline.drama3_adapter import (DEFAULT_MODEL_PATH, EXPECTED_MODEL_BYTES,
                                         EXPECTED_MODEL_SHA256)
    model_identity_key = ("drama3", str(Path(DEFAULT_MODEL_PATH).resolve()),
                          EXPECTED_MODEL_BYTES, EXPECTED_MODEL_SHA256)
    tool_hashes = {}
    code_hashes = {}
    index_hashes = {}
    source_hashes = {}
    ledger = ledger or {}
    lines = load_speaker_lines(speaker, apply_accents=apply_accents,
                               delivery_match_refs=delivery_match_refs,
                               ref_count=ref_count, input_root=input_root)
    pending, pending_review, completed = [], [], 0
    production_block_reasons = []
    from mapping.reference_set import exclude_target_references
    owner_refs = {speaker: references}
    missing_models = [model_owner] if require_rvc and not rvc_ready else []
    model_reasons = {model_owner: reason} if require_rvc and not rvc_ready else {}

    def blocked_approval(reason, *, model_state="not-ready"):
        """No fabricated hashes: an unavailable model cannot be evaluated."""
        return ProductionEligibility(model_state=model_state, recipe_state="unknown",
                                     take_state="unknown", take_source="none",
                                     generation_permitted=False, eligible=False,
                                     reason=reason)

    for row in lines:
        row = dict(row)
        owner = row.get("voice_speaker") or voice_owner_for_path(row["rel_path"], speaker)
        row["voice_speaker"] = owner
        row["variant"] = row.get("variant") or resolve_line_dsp_variant(row["rel_path"], speaker=speaker)
        if delivery_match_refs:
            row_refs = row.get("references") or references_for_line(
                owner, delivery=row.get("delivery", ""), tags=row.get("tags", ""),
                path=row["rel_path"], count=ref_count, input_root=input_root)
        else:
            if owner not in owner_refs:
                owner_refs[owner] = references_for(owner, count=ref_count, input_root=input_root)
            row_refs = exclude_target_references(
                owner, target_path=row["rel_path"], references=owner_refs[owner],
                input_root=input_root)
        row["references"] = row_refs
        pack_key = tuple((ref.audio_path, ref.text) for ref in row_refs)
        if pack_key not in reference_hashes:
            reference_hashes[pack_key] = _refs_hash(row_refs, snapshot=snapshot)
        row["refs_hash"] = reference_hashes[pack_key]
        if owner not in models:
            models[owner] = resolve_model(owner)
        directory, digest, ready, donor, model_owner, reason, _ = models[owner]
        if require_rvc and not ready:
            missing_models.append(model_owner)
            model_reasons[model_owner] = reason
        row["rvc_model_hash"] = digest
        row["rvc_model_dir"] = directory
        row["voice_donor"] = donor
        source_path = Path(input_root) / "sound/vo" / row["rel_path"]
        if source_path not in source_hashes:
            # A missing source has its own recipe identity, not the identity of
            # the last audio that happened to occupy that filename.
            source_hashes[source_path] = (_input_hash_file(source_path, snapshot)
                                          if source_path.is_file() else None)
        row["source_sha256"] = source_hashes[source_path]
        # Distinct profiles may occur inside one nominal speaker (donors, variant
        # DSP and per-line reference packs). Memoize immutable recipe identities.
        recipe_key = (owner, pack_key, row["refs_hash"], row["variant"],
                      str(directory) if digest else None, digest,
                      row["source_sha256"], row.get("seconds"))
        if recipe_key not in recipe_hashes:
            if model_identity_key not in model_identity_cache:
                model_identity_cache[model_identity_key] = _drama_model_identity(snapshot)
            if digest and str(directory) not in index_hashes:
                index_path = Path(directory) / "index.faiss"
                index_hashes[str(directory)] = (_input_hash_file(index_path, snapshot)
                                               if index_path.is_file() else None)
            if bool(digest) not in tool_hashes:
                tool_hashes[bool(digest)] = _external_tool_fingerprint(with_rvc=bool(digest), snapshot=snapshot)
            if bool(digest) not in code_hashes:
                code_hashes[bool(digest)] = _recipe_code_hash(snapshot=snapshot)
                if digest:
                    code_hashes[True] += _rvc_code_hash(snapshot=snapshot)
            recipe_hashes[recipe_key] = _production_recipe_hash(
                owner=owner, references=row_refs, refs_hash=row["refs_hash"],
                variant=row["variant"], model_dir=directory if digest else None,
                model_hash=digest, seed=seed, cpu_expert_layers=cpu_expert_layers,
                index_sha256=index_hashes.get(str(directory)) if digest else None,
                source_sha256=row["source_sha256"], source_seconds=row.get("seconds"),
                external_tools_sha256=tool_hashes[bool(digest)],
                drama_model_identity=model_identity_cache[model_identity_key],
                code_sha256=code_hashes[bool(digest)])
        row["recipe_hash"] = recipe_hashes[recipe_key]
        target = Path(output_root) / "sound/vo" / row["rel_path"]
        old = ledger.get(speaker, {}).get(row["line_id"], {})
        # Production decisions are keyed to the actual voice owner, not the
        # nominal translation speaker: a borrowed/foreign line is judged on the
        # model that really speaks it.
        audio_sha256 = (old.get("output_sha256")
                        if _resume_evidence_matches(old, target) else None)
        if digest is None and require_rvc:
            approval = blocked_approval(
                reason or "missing trained RVC model", model_state="not-ready")
        elif not require_rvc:
            # drama3-only is a diagnostic path, never a production approval.
            approval = blocked_approval(
                "drama3-only path is diagnostic; explicit preview is required",
                model_state="diagnostic")
        elif not _valid_sha256(row["line_hash"]) or not _valid_sha256(row["recipe_hash"]):
            approval = blocked_approval(
                "line or recipe identity is not a SHA-256; production decisions "
                "cannot match it", model_state="ready")
        else:
            approval = evaluate_production_eligibility(
                production_store, speaker=owner, line_id=row["line_id"],
                line_hash=row["line_hash"], model_sha256=digest,
                voice_donor=donor or "", recipe_hash=row["recipe_hash"],
                audio_sha256=audio_sha256, model_ready=ready,
                explicit_preview=explicit_preview)
        row["production"] = dict(approval._asdict())
        row["production_permitted"] = approval.generation_permitted
        row["production_eligible"] = approval.eligible
        row["production_reason"] = approval.reason
        # Content identity of the delivered take, independent of whether a
        # decision accepts it. Only bytes that actually match the ledger count.
        content_matches = (
            old.get("line_hash") == row["line_hash"]
            and old.get("refs_hash") == row["refs_hash"]
            and old.get("rvc_model_hash") == row["rvc_model_hash"]
            and old.get("recipe_hash") == row["recipe_hash"]
            and audio_sha256 is not None)
        if explicit_preview:
            # Explicit previews can reuse their own proven bytes without making
            # an unapproved model or recipe production-ready.
            reusable_preview = allow_unvalidated and digest is not None and donor is None
            if ((not require_rvc or ready or reusable_preview) and not old.get("rejected")
                    and (allow_unvalidated or not old.get("audition_only"))
                    and content_matches):
                completed += 1
            else:
                pending.append(row)
        elif (not require_rvc and content_matches
              and not old.get("rejected") and not old.get("audition_only")):
            # drama3-only planning remains a diagnostic content-resume view; it
            # never becomes production permission, which run_dub enforces before
            # any write.
            completed += 1
        elif (content_matches and approval.eligible
              and not old.get("audition_only")):
            completed += 1
        elif (content_matches and not old.get("rejected")
              and not old.get("audition_only")
              and approval.generation_permitted
              and approval.recipe_state == "accepted"
              and approval.take_state == "pending"
              and not approval.eligible):
            # The current bytes are complete but no decision accepts this exact
            # take yet. Keep them for review instead of silently re-rendering or
            # treating them as accepted.
            row["pending_review"] = True
            pending_review.append(row)
        else:
            pending.append(row)
    for row in pending:
        production_block_reasons.append({
            "line_id": row["line_id"], "voice_speaker": row["voice_speaker"],
            "model_state": row["production"]["model_state"],
            "recipe_state": row["production"]["recipe_state"],
            "take_state": row["production"]["take_state"],
            "reason": row["production_reason"]})
    for row in pending_review:
        production_block_reasons.append({
            "line_id": row["line_id"], "voice_speaker": row["voice_speaker"],
            "model_state": row["production"]["model_state"],
            "recipe_state": row["production"]["recipe_state"],
            "take_state": row["production"]["take_state"],
            "reason": "existing take is pending production acceptance"})
    denied = [row for row in pending if not row["production_permitted"]]
    production_blocked = None
    if pending_review:
        production_blocked = "existing take is pending production acceptance"
    elif denied:
        production_blocked = denied[0]["production_reason"]
    blocked = ("; ".join(f"{owner}: {model_reasons[owner]}" for owner in sorted(set(missing_models)))
               if missing_models else None)
    preview_only = bool(require_rvc and allow_unvalidated and blocked and all(
        ready or (digest is not None and donor is None
                  and reason.startswith(("missing validation verdict", "candidate unvalidated")))
        for _, digest, ready, donor, _, reason, _ in models.values()))
    if preview_only:
        blocked = "not production-ready (preview only): " + blocked
    return {"speaker": speaker, "total_lines": len(lines), "completed_lines": completed,
            "pending_lines": pending, "pending_review_lines": pending_review,
            "rvc_ready": rvc_ready, "preview_only": preview_only,
            "rvc_model_hash": model_hash, "rvc_model_dir": model_dir,
            "voice_donor": voice_donor, "refs_hash": refs_hash,
            "references": references, "blocked_reason": blocked,
            "production_blocked_reason": production_blocked,
            "production_block_reasons": production_block_reasons,
            "production_ready": not denied and not pending_review,
            "acceptance_reason": acceptance_reason}


def encode_to_output(source_wav: str | Path, target_output_path: str | Path, *,
                     reference_audio_path: str | Path | None = None,
                     rel_path: str | None = None, speaker: str | None = None,
                     sample_rate: int = 44100, ffmpeg: str = "ffmpeg",
                     target_seconds: float | None = None,
                     output_root: str | Path | None = None,
                     validator=None,
                     allow_failed_final_checks: bool = False,
                     runner=subprocess.run) -> dict:
    """Encode, check and only then atomically publish one final artifact.

    The returned digest is measured from the bytes that were actually moved into
    place, never from an encoder's self-report. ``validator`` runs against the
    decoded final candidate (for example the existing intelligibility/full
    verifier) before publication, so a pre-encode verdict cannot stand for the
    installed file.
    """
    source, target = Path(source_wav), Path(target_output_path)
    root = Path(output_root) if output_root is not None else target.parent
    _validate_output_target(target, output_root=root, rel_path=rel_path)
    container = target.suffix.lower().lstrip(".")
    if container not in ("wav", "mp3"):
        raise ValueError(f"unsupported output extension: {target.suffix}")
    staging_root = ROOT / "bin/staging/encode"
    staging_root.mkdir(parents=True, exist_ok=True)
    workdir = Path(tempfile.mkdtemp(prefix=f"{target.stem or 'line'}.", dir=staging_root))
    candidate = workdir / target.name
    mastering_result = {}
    try:
        reference = Path(reference_audio_path) if reference_audio_path is not None else None
        mastered = False
        if reference is not None and reference.is_file():
            try:
                with wave.open(str(source), "rb") as handle:
                    readable_wav = handle.getsampwidth() == 2
            except (wave.Error, EOFError, OSError):
                readable_wav = False
            if readable_wav:
                from pipeline.audio_mastering import MasteringPolicy, master_audio
                master_source = source
                dsp_staging = None
                if rel_path:
                    from mapping.variant_profiles import apply_variant_dsp, classify_line_variant
                    variant = classify_line_variant(rel_path, speaker=speaker)
                    if variant in ("mvm_normal", "mvm_giant"):
                        dsp_staging = ROOT / "bin/staging" / f"{source.stem}.{variant}.wav"
                        master_source = apply_variant_dsp(source, dsp_staging, variant,
                                                          ffmpeg=ffmpeg, runner=runner)
                try:
                    mastering_result = master_audio(
                        master_source, candidate, reference_audio=reference,
                        target_seconds=target_seconds,
                        reject_unfittable=target_seconds is not None,
                        mastering=MasteringPolicy(sample_rate=sample_rate),
                        tmp_dir=workdir, ffmpeg=ffmpeg, runner=runner)
                    mastered = True
                finally:
                    if dsp_staging is not None:
                        dsp_staging.unlink(missing_ok=True)
        if not mastered:
            # Without a decoded PCM mastering pass, no evidence exists that
            # source-slot timing was respected. Do not silently route timed
            # production through the legacy fallback encoder.
            if target_seconds is not None:
                raise ValueError("timing_review_required: no readable PCM for timed mastering")
            if container == "mp3":
                codec = ["-c:a", "libmp3lame", "-q:a", "2"]
            else:
                codec = ["-c:a", "pcm_s16le"]
            result = runner([ffmpeg, "-y", "-v", "error", "-i", str(source), "-ac", "1",
                             "-ar", str(sample_rate), *codec, str(candidate)],
                            capture_output=True, text=True)
            if getattr(result, "returncode", 0):
                raise RuntimeError(f"ffmpeg conversion failed: {getattr(result, 'stderr', '')}")
            if not candidate.is_file() or candidate.stat().st_size == 0:
                raise FinalPublicationError(
                    "final_publication_rejected: encoder did not create a non-empty staged output")
        if not candidate.is_file() or candidate.stat().st_size == 0:
            raise FinalPublicationError(
                "final_publication_rejected: final encoded candidate is missing or empty")

        candidate_sha = _hash_file(candidate)
        grade = _grade_final_candidate(
            candidate, target_seconds=target_seconds,
            expected_container=container, sample_rate=sample_rate, runner=runner)
        if grade["verdict"] == "fail":
            raise FinalPublicationError(
                "final_publication_rejected: " + "; ".join(grade["problems"]))
        if grade["verdict"] == "review" and not allow_failed_final_checks:
            raise FinalPublicationError(
                "final_publication_review: " + "; ".join(grade["problems"]))

        validator_result = {"passed": True, "problems": []}
        if validator is not None:
            validator_result = validator(candidate)
            if not isinstance(validator_result, dict) or "passed" not in validator_result:
                raise FinalPublicationError(
                    "final_publication_rejected: final validator returned no verdict")
            if not validator_result.get("passed") and not allow_failed_final_checks:
                prefix = ("final_publication_review"
                          if validator_result.get("verdict") == "review"
                          else "final_publication_rejected")
                raise FinalPublicationError(
                    prefix + ": " + "; ".join(validator_result.get("problems") or []))
        passed = bool(grade["passed"] and validator_result.get("passed"))
        verdict = ("fail" if grade["verdict"] == "fail" or not validator_result.get("passed")
                   else grade["verdict"])

        # Publish only now, from the checked candidate, and verify the bytes
        # that actually landed. A backup lets an anomalous post-replace mismatch
        # restore the previous accepted file instead of destroying it.
        target.parent.mkdir(parents=True, exist_ok=True)
        previous = workdir / ("previous" + target.suffix)
        had_previous = target.is_file()
        if had_previous:
            shutil.copy2(target, previous)
        os.replace(candidate, target)
        published_sha = _hash_file(target)
        if published_sha != candidate_sha:
            if had_previous:
                os.replace(previous, target)
            else:
                target.unlink(missing_ok=True)
            raise FinalPublicationError(
                "final_publication_rejected: published digest changed during atomic replacement")

        # Durable identity is the installed artifact, not the staging candidate
        # this method is about to delete.
        durable_gate = dict(validator_result.get("gate") or {})
        durable_gate["path"] = rel_path or str(target)
        final_checks = {
            "version": FINAL_CHECKS_VERSION,
            "sha256": published_sha,
            "passed": passed,
            "verdict": verdict,
            "problems": grade["problems"] + list(validator_result.get("problems") or []),
            "grade": grade,
            "validator": {
                "passed": bool(validator_result.get("passed")),
                "problems": list(validator_result.get("problems") or []),
                "gate": durable_gate,
                "verifier": validator_result.get("verifier"),
            },
            "output_path": str(target),
            "output_rel_path": rel_path,
        }
        published = dict(mastering_result) if isinstance(mastering_result, dict) else {}
        published.update({"output_path": str(target), "bytes": target.stat().st_size,
                          "sha256": published_sha, "container": container,
                          "final_checks": final_checks})
        return published
    finally:
        shutil.rmtree(workdir, ignore_errors=True)


def _write_ledger(path: Path, ledger: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    staging = path.with_name(path.name + ".staging")
    staging.write_text(json.dumps(ledger, ensure_ascii=False, sort_keys=True, indent=2) + "\n",
                       encoding="utf-8")
    os.replace(staging, path)


def _log(event: str, **fields) -> None:
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    detail = " ".join(f"{key}={str(value).replace(' ', '_')}" for key, value in fields.items())
    with (ROOT / "log.txt").open("a", encoding="utf-8") as stream:
        stream.write(f"[{now}] [{os.environ.get('TF2HU_SESSION', 'dub')}] [DUB] [INFO] {event} {detail}\n")


class IntelligibilityGateError(RuntimeError):
    """The ASR gate could not provide a trustworthy verdict."""


def _default_intelligibility_gate(items, *, language: str, min_similarity: float,
                                  short_line_tokens: int) -> dict:
    from qa.audio_intel import gate_batch
    return gate_batch(items, language=language, min_similarity=min_similarity)


def _verifier_identity_gate(*, mode: str, input_root: str | Path, ref_count: int):
    from mapping.reference_set import (PRODUCTION_SPEAKERS, references_for,
                                       exclude_target_references)
    from qa.verifier import SPEAKER_IDENTITY_FLOORS, verify_take

    calibration = {}

    def reference_clips(speaker):
        if speaker not in calibration:
            calibration[speaker] = references_for(
                speaker, count=max(2, ref_count), input_root=input_root)
        return calibration[speaker]

    def reference_paths(speaker):
        return tuple(ref.audio_path for ref in reference_clips(speaker))

    def gate(row, take_wav_path):
        owner = row["voice_speaker"]
        if owner not in SPEAKER_IDENTITY_FLOORS:
            raise ValueError(f"missing calibrated identity floor for {owner}")
        english = Path(input_root) / "sound/vo" / row["rel_path"]
        if not english.is_file():
            raise ValueError(f"missing English source for identity verification: {english}")
        negatives = {other: reference_paths(other) for other in PRODUCTION_SPEAKERS
                     if other != owner and other in SPEAKER_IDENTITY_FLOORS}
        independent_refs = exclude_target_references(
            owner, target_path=row["rel_path"], references=reference_clips(owner),
            input_root=input_root)
        return verify_take(english, take_wav_path, row.get("english", ""),
                           row["hungarian"], owner,
                           speaker_references=tuple(ref.audio_path for ref in independent_refs),
                           negative_references=negatives,
                           is_mvm=row["variant"] in ("mvm_normal", "mvm_giant"),
                           kind=row.get("delivery", "") + " " + row.get("tags", ""), mode=mode)

    return gate


def _content_token_count(text: str) -> int:
    from qa.audio_qa import normalize_hu_for_asr
    return len(normalize_hu_for_asr(text).split())


def _attempt_seed(seed: int, attempt: int) -> int:
    """Use consecutive seeds: attempt 0 preserves today's seed; each retry adds one."""
    return seed + attempt


def _take_duration_seconds(path: str | Path) -> float | None:
    """Return a synthesized WAV's duration; tolerate legacy non-WAV test doubles."""
    try:
        with wave.open(str(path), "rb") as audio:
            return audio.getnframes() / audio.getframerate()
    except (wave.Error, EOFError, OSError):
        return None


def run_dub(*, speakers: list[str] | None = None, output_root: str | Path = ROOT / "output",
            staging_root: str | Path = ROOT / "bin/staging/dub",
            ledger_path: str | Path = ROOT / "state/dub_ledger.json",
            input_root: str | Path = ROOT / "input",
            model_store: str | Path = Path("/prod/audiomodels/tf2hu"),
            cpu_expert_layers: int = 14, ref_count: int = 3, seed: int = 42,
            batch_size: int = 100, limit_per_speaker: int | None = None,
            line_ids: dict[str, list[str]] | None = None,
            apply_accents: bool = True, use_rvc: bool = False,
             allow_unvalidated: bool = False,
             audition_only: bool = False,
            signoff_record: str | Path | None = None,
            production_record: str | Path | None = None,
            production_store=None,
            candidate_models: dict[str, str | Path] | None = None,
            candidate_dataset_root: str | Path = ROOT / "bin/staging/rvc/dataset",
            delivery_match_refs: bool = False,
            gate=None, intelligibility_gate=None, identity_gate=None,
            verifier_mode: str = "off", min_similarity: float = 0.65,
            short_line_tokens: int = 3,
            dry_run: bool = False, skip_gpu_check: bool = False,
            # Measured Drama 3 peak device usage 22,829 MiB (T3.8 spike,
            # state/spike_drama3_report.json); the gate must cover that peak.
            allow_shared_gpu: bool = False, gpu_min_free_mib: int = 22900,
            adapter_runner=subprocess.run, rvc_runner=subprocess.run,
            ffmpeg_runner=subprocess.run) -> dict:
    from mapping.reference_set import PRODUCTION_SPEAKERS
    from mapping.variant_profiles import apply_variant_dsp
    from pipeline.synthesis_request import Sampling
    from pipeline.voice_synth import SpeakerVoiceProfile, SynthLineSpec, synthesize_speaker_batch

    explicit_preview = bool(audition_only or allow_unvalidated)
    if explicit_preview:
        staging = (ROOT / "bin/staging").resolve()
        if (not allow_unvalidated or any(not Path(path).resolve().is_relative_to(staging)
                for path in (output_root, staging_root, ledger_path))):
            raise ValueError("preview writes require explicit preview and isolated staging paths")
    if production_store is not None and production_record is not None:
        raise ValueError("provide only one of production_record or production_store")
    if production_store is None:
        from qa.signoff import DEFAULT_PRODUCTION_RECORD, ProductionDecisionStore
        production_store = ProductionDecisionStore(
            production_record or DEFAULT_PRODUCTION_RECORD)
    # One explicit content reread per planning pass; every speaker reuses this
    # snapshot instead of re-parsing the decision ledger per line.
    production_store.refresh()
    if gate is not None and intelligibility_gate is not None:
        raise ValueError("provide only one of gate or intelligibility_gate")
    if verifier_mode not in ("off", "balanced", "high_precision"):
        raise ValueError(f"unknown verifier mode: {verifier_mode}")
    if identity_gate is not None and verifier_mode != "off":
        raise ValueError("provide only one of identity_gate or verifier_mode")
    if verifier_mode != "off":
        identity_gate = _verifier_identity_gate(mode=verifier_mode, input_root=input_root,
                                                ref_count=ref_count)
    active_gate = (gate if gate is not None else
                   intelligibility_gate if intelligibility_gate is not None else
                   _default_intelligibility_gate)
    if not 0 <= min_similarity <= 1:
        raise ValueError("min_similarity must be between 0 and 1")
    if short_line_tokens < 0:
        raise ValueError("short_line_tokens must be non-negative")
    if candidate_models and not (use_rvc and allow_unvalidated):
        raise ValueError("candidate_models require use_rvc=True and allow_unvalidated=True")

    selected = list(PRODUCTION_SPEAKERS) if speakers is None else speakers
    ledger_file = Path(ledger_path)
    ledger = json.loads(ledger_file.read_text(encoding="utf-8")) if ledger_file.is_file() else {}
    snapshot = PlanningSnapshot()
    plans = [plan_speaker(speaker, output_root=output_root, model_store=model_store,
                          ledger=ledger, ref_count=ref_count, seed=seed,
                          cpu_expert_layers=cpu_expert_layers, apply_accents=apply_accents,
                          require_rvc=use_rvc, delivery_match_refs=delivery_match_refs,
                          input_root=input_root, allow_unvalidated=allow_unvalidated,
                          signoff_record=signoff_record,
                          production_store=production_store,
                          explicit_preview=explicit_preview,
                          candidate_models=candidate_models,
                          candidate_dataset_root=candidate_dataset_root,
                          snapshot=snapshot) for speaker in selected]
    # No planning measurements may reach execution/publication/final QA. Those
    # paths continue to read the current candidate and published output bytes.
    del snapshot
    # Selection is applied consistently to both queues. An explicit line list
    # reaches review takes too (so they are reported, never re-rendered or
    # mistaken for a missing line); otherwise ``limit`` is one deterministic
    # per-speaker budget shared by pending and pending-review work.
    plans_with_work = {id(plan): bool(plan["pending_lines"] or plan["pending_review_lines"])
                       for plan in plans}
    for plan in plans:
        wanted = line_ids.get(plan["speaker"]) if line_ids is not None else None
        if wanted is not None:
            order = {line_id: index for index, line_id in enumerate(wanted)}
            available = {row["line_id"] for row in plan["pending_lines"]}
            available.update(row["line_id"] for row in plan["pending_review_lines"])
            missing_lines = [line_id for line_id in wanted if line_id not in available]
            if missing_lines:
                raise ValueError(
                    f"{plan['speaker']}: requested lines are not pending or awaiting "
                    "review: " + ", ".join(missing_lines[:5]))
            plan["pending_lines"] = sorted(
                (row for row in plan["pending_lines"] if row["line_id"] in order),
                key=lambda row: order[row["line_id"]])
            plan["pending_review_lines"] = sorted(
                (row for row in plan["pending_review_lines"] if row["line_id"] in order),
                key=lambda row: order[row["line_id"]])
        elif limit_per_speaker is not None:
            budget = max(int(limit_per_speaker), 0)
            plan["pending_lines"] = plan["pending_lines"][:budget]
            plan["pending_review_lines"] = plan["pending_review_lines"][
                :max(budget - len(plan["pending_lines"]), 0)]
    pending_count = sum(len(plan["pending_lines"]) for plan in plans)
    review_count = sum(len(plan["pending_review_lines"]) for plan in plans)
    selected_pending = [row for plan in plans for row in plan["pending_lines"]]

    def selected_blocked(plan):
        """Only the selected rows may name a blocked speaker.

        A plan-level model flag describes the whole speaker catalogue, so an
        unrelated unapproved or modelless line must not make an explicitly
        selected, renderable subset look blocked. A plan that had no work at all
        still reports its model flag: nothing was filtered out.
        """
        rows = plan["pending_lines"] + plan["pending_review_lines"]
        if rows:
            return use_rvc and any(row.get("rvc_model_hash") is None for row in rows)
        if plans_with_work[id(plan)]:
            return False
        return bool(plan["blocked_reason"])

    blocked = [plan["speaker"] for plan in plans if selected_blocked(plan)]
    report = {"plans": plans, "total_lines": sum(plan["total_lines"] for plan in plans),
              "pending_lines": pending_count, "blocked_speakers": blocked,
              "selected_lines": pending_count + review_count,
              "pending_review": review_count,
              "pending_review_lines": [
                  {"speaker": plan["speaker"], "line_id": row["line_id"]}
                  for plan in plans for row in plan["pending_review_lines"]],
              "completed_lines": 0, "failed_batches": [], "failed_lines": 0,
              "voice_path": "drama3+rvc" if use_rvc else "drama3",
              "gate": {"gated_lines": 0, "passed_lines": 0, "failed_lines": 0,
                       "short_lines": 0, "mean_similarity": None,
                       "min_similarity": None, "threshold": min_similarity,
                       "mean_short_similarity": None,
                       "failures": [], "short_line_verdicts": [],
                       "verdicts": [],
                       "duration_review_count": 0, "review_lines": []}}
    if dry_run:
        return report
    if not selected_pending:
        # Nothing to render (a review-only selection or an explicit no-op such as
        # limit 0). No render permission is needed, no GPU is touched, and no
        # take is generated or accepted; the report keeps the honest selection.
        return report
    if explicit_preview:
        if blocked and use_rvc and not (allow_unvalidated and all(
                not plan["blocked_reason"] or plan["preview_only"] for plan in plans)):
            raise RuntimeError("blocked speakers: " + ", ".join(blocked))
    else:
        # Production authority is enforced before the GPU, models or any output
        # write, and only for the selected lines: an unrelated unapproved line
        # must not prevent an explicitly approved subset. Disabling RVC is not an
        # approval bypass either.
        if not use_rvc:
            raise RuntimeError(
                "production dub generation requires RVC; drama3-only is diagnostic "
                "and needs an explicit isolated preview")
        model_denied = [row for row in selected_pending
                        if row.get("rvc_model_hash") is None]
        if model_denied:
            names = sorted({row["voice_speaker"] for row in model_denied})
            raise RuntimeError("blocked speakers: " + ", ".join(names))
        denied = [row for row in selected_pending
                  if not row.get("production_permitted")]
        if denied:
            first = denied[0]
            raise RuntimeError(
                "production approval required for "
                f"{first['voice_speaker']}/{first['line_id']}: "
                f"{first.get('production_reason') or 'no production decision for this recipe'}")
    if not skip_gpu_check:
        from run.spike_drama3 import check_gpu_capacity, check_gpu_exclusive
        if allow_shared_gpu:
            check_gpu_capacity(min_free_mib=gpu_min_free_mib)
        else:
            check_gpu_exclusive()

    def fail(chunk, offset, exc):
        stderr = getattr(exc, "stderr", None) or ""
        history = getattr(exc, "attempt_history", {})
        report["failed_batches"].append({"speaker": current["speaker"], "offset": offset,
                                         "lines": len(chunk), "error": str(exc)[:400],
                                         "generation_attempts": history,
                                         "stderr_tail": " ".join(str(stderr).split())[-400:]})
        # A limit-hit attempt is not an accepted take. Preserve its actual seeds
        # across restarts so the next invocation cannot repeat the same failed
        # request indefinitely, or mistake an older delivered take for success.
        # A final-publication failure is recorded even when synthesis produced no
        # attempt history: the candidate was never accepted, and the ledger must
        # not keep a success digest for it.
        publication_failure = isinstance(exc, FinalPublicationError)
        for row in chunk:
            if row["line_id"] not in history and not publication_failure:
                continue
            previous = ledger.setdefault(current["speaker"], {}).get(row["line_id"], {})
            # A rejected candidate must not inherit the active success identity
            # of the take it failed to replace. The old evidence is kept, but
            # behind explicit previous_* keys so no reader mistakes it for this
            # attempt's verdict.
            entry = {key: value for key, value in previous.items()
                     if key not in ("output_sha256", "final_checks")}
            if "output_sha256" in previous:
                entry["previous_output_sha256"] = previous["output_sha256"]
            if "final_checks" in previous:
                entry["previous_final_checks"] = previous["final_checks"]
            entry.update({
                "rejected": True,
                "attempts": previous.get("attempts", 0) + 1,
                "last_problems": [str(exc)],
                "generation_attempts": (
                    previous.get("generation_attempts", [])
                    + history.get(row["line_id"], []))})
            ledger[current["speaker"]][row["line_id"]] = entry
        if history or publication_failure:
            _write_ledger(ledger_file, ledger)
        report["failed_lines"] += len(chunk)
        _log("batch-failed", speaker=current["speaker"], offset=offset, lines=len(chunk),
             error=str(exc)[:200])

    _gate_scores = []
    _short_gate_scores = []
    rendered_review = []

    def render_variant(row, item):
        raw = Path(item["final_wav_path"])
        variant = row["variant"]
        if variant not in ("mvm_normal", "mvm_giant", "pyro_mask"):
            return raw, {}
        dsp = Path(staging_root) / current["speaker"] / "dsp" / f"{row['line_id']}.wav"
        english = Path(input_root) / "sound/vo" / row["rel_path"]
        kwargs = {}
        if english.is_file():
            func = getattr(apply_variant_dsp, "side_effect", None) or apply_variant_dsp
            signature = inspect.signature(func)
            if "english_reference_path" in signature.parameters or any(
                    param.kind == inspect.Parameter.VAR_KEYWORD
                    for param in signature.parameters.values()):
                kwargs = {"english_reference_path": english, "speaker": current["speaker"]}
        result = apply_variant_dsp(raw, dsp, variant, **kwargs)
        return (Path(result["output_path"]), result) if isinstance(result, dict) else (Path(result), {})

    def final_candidate_check(row, candidate):
        """Re-run the existing intelligibility/verifier checks on final bytes."""
        try:
            gate_result = active_gate([(row["hungarian"], candidate)], language="hu",
                                      min_similarity=min_similarity,
                                      short_line_tokens=short_line_tokens)
        except Exception as exc:
            raise IntelligibilityGateError(
                f"final intelligibility gate could not run: {exc}") from exc
        reports = gate_result.get("reports") if isinstance(gate_result, dict) else None
        if reports is None or len(reports) != 1:
            raise IntelligibilityGateError(
                "final intelligibility gate returned no complete per-line verdict")
        report = reports[0]
        problems = list(report.get("problems", []))
        if any(str(problem).startswith("transcription error:") for problem in problems):
            raise IntelligibilityGateError(
                f"final intelligibility gate transcription failed for {row['line_id']}: "
                f"{'; '.join(problems)}")
        short_line = _content_token_count(row["hungarian"]) < short_line_tokens
        passed = bool(report.get("passed")) or short_line
        verdict = {"passed": passed, "problems": problems,
                   "gate": {"path": str(candidate),
                            "similarity": report.get("similarity"),
                            "passed": bool(report.get("passed")),
                            "problems": problems}}
        if identity_gate is not None:
            check = identity_gate(row, candidate)
            verdict["verifier"] = {key: check.get(key) for key in (
                "passed", "reasons", "composite_badness")}
            if not check.get("passed"):
                verdict["passed"] = False
                verdict["problems"] = problems + list(check.get("reasons", []))
        return verdict

    def process(chunk, offset):
        """Synthesize and emit one chunk, halving it on failure to isolate a bad line."""
        def spec(row):
            attempts = ledger.get(current["speaker"], {}).get(row["line_id"], {}).get("attempts", 0)
            sampling = replace(current["profile"].sampling,
                               seed=_attempt_seed(seed, attempts))
            # tts_text already inlines the performance tags; do not pass the
            # tags column again or the engine hears them twice.
            text = row.get("tts_text") or row["hungarian"]
            tags = "" if row.get("tts_text") else row["tags"]
            return SynthLineSpec(
                row["line_id"], text, tags, row["style"],
                str(Path(staging_root) / current["speaker"] / "drama3" / f"{row['line_id']}.wav"),
                sampling=sampling)

        specs = [spec(row) for row in chunk]
        try:
            result = synthesize_speaker_batch(current["profile"], specs,
                                              staging_dir=Path(staging_root) / current["speaker"],
                                              cpu_expert_layers=cpu_expert_layers,
                                              adapter_runner=adapter_runner,
                                              rvc_runner=rvc_runner)
            items = {item["line_id"]: item for item in result["items"]}
            gate_items = [(row["hungarian"], items[row["line_id"]]["final_wav_path"])
                          for row in chunk]
            try:
                gate_result = active_gate(gate_items, language="hu",
                                          min_similarity=min_similarity,
                                          short_line_tokens=short_line_tokens)
            except Exception as exc:
                raise IntelligibilityGateError(
                    f"intelligibility gate could not run: {exc}") from exc
            gate_reports = gate_result.get("reports") if isinstance(gate_result, dict) else None
            if gate_reports is None or len(gate_reports) != len(chunk):
                raise IntelligibilityGateError("intelligibility gate returned no complete per-line verdicts")
            accepted = []
            duration_ratios = {}
            rendered = {}
            verifier_results = {}
            try:
                for row, gate_report in zip(chunk, gate_reports):
                    problems = list(gate_report.get("problems", []))
                    if any(str(problem).startswith("transcription error:") for problem in problems):
                        raise IntelligibilityGateError(
                            f"intelligibility gate transcription failed for {row['line_id']}: "
                            f"{'; '.join(problems)}")
                    similarity = float(gate_report["similarity"])
                    en_duration_s = float(row.get("seconds", -1.0))
                    take_duration_s = _take_duration_seconds(items[row["line_id"]]["final_wav_path"])
                    duration_ratio = (take_duration_s / en_duration_s
                                      if en_duration_s > 0 and take_duration_s is not None else None)
                    duration_problem = None
                    if duration_ratio is not None:
                        if duration_ratio >= 2.5:
                            duration_problem = "duration_runaway"
                        elif duration_ratio < 0.35:
                            duration_problem = "duration_truncated"
                        elif duration_ratio >= 1.6:
                            duration_problem = "duration_review"
                    if duration_problem:
                        problems.append(duration_problem)
                    short_line = _content_token_count(row["hungarian"]) < short_line_tokens
                    if identity_gate is not None and duration_problem not in (
                            "duration_runaway", "duration_truncated") and (
                            short_line or gate_report.get("passed")):
                        take, dsp_metadata = render_variant(row, items[row["line_id"]])
                        rendered[row["line_id"]] = (take, dsp_metadata)
                        verdict = identity_gate(row, take)
                        verifier_results[row["line_id"]] = verdict
                        if not verdict["passed"]:
                            problems.extend(verdict.get("reasons", []))
                    gate_summary = report["gate"]
                    gate_summary["gated_lines"] += 1
                    _gate_scores.append(similarity)
                    if short_line:
                        gate_summary["short_lines"] += 1
                        _short_gate_scores.append(similarity)
                        gate_summary["short_line_verdicts"].append(
                            {"line_id": row["line_id"], "similarity": similarity,
                             "verdict": "short_line"})
                    rejected = (duration_problem in ("duration_runaway", "duration_truncated")
                                or (not short_line and not gate_report.get("passed"))
                                or (row["line_id"] in verifier_results
                                    and not verifier_results[row["line_id"]]["passed"]))
                    gate_summary["verdicts"].append(
                        {"line_id": row["line_id"], "similarity": similarity,
                          "passed": not rejected, "written": not rejected or audition_only,
                         "short_line": short_line, "problems": problems,
                         "duration_ratio": duration_ratio,
                         "audition_passed": gate_report.get("audition_passed")})
                    if rejected and not audition_only:
                        gate_summary["failed_lines"] += 1
                        report["failed_lines"] += 1
                        previous = ledger.setdefault(current["speaker"], {}).get(row["line_id"], {})
                        rejection = {"attempts": previous.get("attempts", 0) + 1,
                                     "rejected": True, "last_similarity": similarity,
                                     "last_problems": problems}
                        failure = {"line_id": row["line_id"], "similarity": similarity,
                                   "problems": problems}
                        if row["line_id"] in verifier_results:
                            badness = verifier_results[row["line_id"]].get("composite_badness")
                            rejection["composite_badness"] = badness
                            failure["composite_badness"] = badness
                            failure["reasons"] = verifier_results[row["line_id"]].get("reasons", [])
                            failure["last_problems"] = problems
                        if duration_ratio is not None:
                            rejection["last_duration_ratio"] = duration_ratio
                            failure["duration_ratio"] = duration_ratio
                            failure["last_duration_ratio"] = duration_ratio
                            failure["last_problems"] = problems
                        ledger[current["speaker"]][row["line_id"]] = rejection
                        gate_summary["failures"].append(failure)
                    elif short_line:
                        if rejected:
                            gate_summary["failed_lines"] += 1
                        accepted.append(row)
                    else:
                        gate_summary["failed_lines" if rejected else "passed_lines"] += 1
                        accepted.append(row)
                    if row in accepted:
                        if duration_ratio is not None:
                            duration_ratios[row["line_id"]] = duration_ratio
                        if duration_problem == "duration_review":
                            gate_summary["duration_review_count"] += 1
                            gate_summary["review_lines"].append(
                                {"line_id": row["line_id"], "duration_ratio": duration_ratio,
                                 "problems": ["duration_review"]})
            except IntelligibilityGateError:
                raise
            except Exception as exc:
                raise IntelligibilityGateError(
                    f"intelligibility gate returned an invalid verdict: {exc}") from exc
            for row in accepted:
                item = items[row["line_id"]]
                source, dsp_metadata = rendered.get(row["line_id"], (None, None))
                if source is None:
                    source, dsp_metadata = render_variant(row, item)
                target = Path(output_root) / "sound/vo" / row["rel_path"]
                # Validate the installable destination before any write. The
                # player-relative path is checked even for DSP variants whose
                # encode call omits it.
                _validate_output_target(target, output_root=output_root,
                                        rel_path=row["rel_path"])
                reference_audio_path = Path(input_root) / "sound/vo" / row["rel_path"]
                seconds = row.get("seconds")
                # Only positive, finite durations from the original game source
                # are valid slot targets. Unknown source timing stays diagnostic,
                # never an invented zero-second fitting requirement.
                target_seconds = (float(seconds) if seconds is not None
                                  and float(seconds) > 0 and math.isfinite(float(seconds))
                                  else None)
                encoded = encode_to_output(source, target,
                                           target_seconds=(None if audition_only else target_seconds),
                                           reference_audio_path=reference_audio_path,
                                           rel_path=None if row["variant"] in ("mvm_normal", "mvm_giant", "pyro_mask") else row["rel_path"],
                                           speaker=current["speaker"],
                                           output_root=output_root,
                                           validator=lambda candidate, row=row: final_candidate_check(row, candidate),
                                           allow_failed_final_checks=audition_only,
                                           runner=ffmpeg_runner)
                if not target.is_file():
                    raise FinalPublicationError(
                        "final_publication_rejected: encoded target is missing")
                actual_sha256 = _hash_file(target)
                returned_sha256 = (encoded.get("sha256")
                                   if isinstance(encoded, dict) else None)
                if not _valid_sha256(returned_sha256) or returned_sha256 != actual_sha256:
                    raise FinalPublicationError(
                        "final_publication_rejected: encoder digest does not match "
                        "published bytes")
                raw_checks = (encoded.get("final_checks")
                              if isinstance(encoded, dict) else None)
                final_checks = _require_final_checks(
                    raw_checks, sha256=actual_sha256,
                    require_pass=not audition_only,
                    output_path=target, rel_path=row["rel_path"])
                previous_entry = (ledger.get(current["speaker"], {})
                                  .get(row["line_id"]))
                ledger.setdefault(current["speaker"], {})[row["line_id"]] = {
                    "line_hash": row["line_hash"], "refs_hash": row["refs_hash"],
                    "voice_speaker": row["voice_speaker"],
                    "voice_donor": row["voice_donor"],
                    "rvc_model_hash": (row["rvc_model_hash"]
                                       if current["use_rvc"] else None),
                    "rvc_stage": _rvc_stage_capture(item),
                    "dsp_stage": _dsp_stage_capture(row, source, dsp_metadata),
                    "final": _final_stage_capture(
                        target, actual_sha256, final_checks, previous_entry),
                    "output_sha256": actual_sha256,
                    "profile_hash": result["profile_hash"],
                    "recipe_hash": row["recipe_hash"],
                    "source_sha256": row["source_sha256"],
                    "generation_attempts": (
                        ledger.get(current["speaker"], {}).get(row["line_id"], {}).get("generation_attempts", [])
                        + item.get("attempt_history", [])),
                    "attempts": ledger.get(current["speaker"], {}).get(row["line_id"], {}).get("attempts", 0),
                    "production": row.get("production"),
                    "production_permitted": row.get("production_permitted", False),
                    "production_eligible": row.get("production_eligible", False)}
                entry = ledger[current["speaker"]][row["line_id"]]
                entry["final_checks"] = _ledger_final_checks(
                    final_checks, actual_sha256, output_path=target,
                    output_rel_path=row["rel_path"])
                if explicit_preview:
                    # Even a model-valid, gate-passing preview never becomes a
                    # production take.
                    ledger[current["speaker"]][row["line_id"]]["preview"] = True
                else:
                    # A production take is not accepted merely because it was
                    # written: it has no owner take decision yet and must be
                    # reported as awaiting review, never as final acceptance.
                    rendered_review.append({"speaker": current["speaker"],
                                            "line_id": row["line_id"]})
                if audition_only:
                    ledger[current["speaker"]][row["line_id"]]["audition_only"] = True
                if isinstance(dsp_metadata, dict):
                    for key in ("pitch_ratio", "english_f0_hz"):
                        if key in dsp_metadata:
                            ledger[current["speaker"]][row["line_id"]][key] = dsp_metadata[key]
                duration_ratio = duration_ratios.get(row["line_id"])
                if duration_ratio is not None:
                    entry = ledger[current["speaker"]][row["line_id"]]
                    entry["duration_ratio"] = duration_ratio
                    if duration_ratio >= 1.6:
                        entry["problems"] = ["duration_review"]
        except IntelligibilityGateError:
            raise
        except (OSError, RuntimeError, ValueError, KeyError, subprocess.SubprocessError) as exc:
            if len(chunk) > 1:
                middle = len(chunk) // 2
                _log("batch-split", speaker=current["speaker"], offset=offset,
                     lines=len(chunk), error=str(exc)[:120])
                process(chunk[:middle], offset)
                process(chunk[middle:], offset + middle)
            else:
                fail(chunk, offset, exc)
            return
        _write_ledger(ledger_file, ledger)
        report["completed_lines"] += len(accepted)
        _log("batch-complete", speaker=current["speaker"], completed=len(accepted), offset=offset)

    for plan in plans:
        speaker = plan["speaker"]
        pending = plan["pending_lines"]
        for offset in range(0, len(pending), batch_size):
            batch = pending[offset:offset + batch_size]
            while batch:
                first = batch[0]
                owner = first["voice_speaker"]
                refs = first["references"]
                matching = 1
                while matching < len(batch) and (batch[matching]["voice_speaker"] == owner
                                                 and batch[matching]["refs_hash"] == first["refs_hash"]):
                    matching += 1
                model_dir = first["rvc_model_dir"]
                with_rvc = bool(use_rvc) and first["rvc_model_hash"] is not None
                profile = SpeakerVoiceProfile(speaker_id=owner, references=refs,
                                              sampling=Sampling(seed=seed, max_tokens=512),
                                              rvc_model_dir=model_dir if with_rvc else None)
                current = {"speaker": speaker, "plan": plan, "profile": profile,
                           "use_rvc": with_rvc}
                process(batch[:matching], offset)
                offset += matching
                batch = batch[matching:]
    report["gate"]["mean_similarity"] = (round(sum(_gate_scores) / len(_gate_scores), 4)
                                                 if _gate_scores else None)
    report["gate"]["min_similarity"] = round(min(_gate_scores), 4) if _gate_scores else None
    report["gate"]["mean_short_similarity"] = (
        round(sum(_short_gate_scores) / len(_short_gate_scores), 4) if _short_gate_scores else None)
    if rendered_review:
        # Newly written production takes join the existing review queue; they
        # stay unaccepted until an owner decision binds their exact bytes.
        report["pending_review"] += len(rendered_review)
        report["pending_review_lines"].extend(rendered_review)
    return report


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--speakers", nargs="+")
    parser.add_argument("--limit", type=int)
    parser.add_argument("--line-ids",
                        help="JSON file mapping speaker to an explicit ordered list of line ids")
    parser.add_argument("--output-root", default=None,
                        help="where finalized takes land (default: output/)")
    parser.add_argument("--staging-root", default=None,
                        help="working directory for Drama 3 and RVC intermediates")
    parser.add_argument("--ledger-path", default=None,
                        help="ledger to read and update (default: state/dub_ledger.json)")
    parser.add_argument("--batch-size", type=int, default=100)
    parser.add_argument("--cpu-expert-layers", type=int, default=14)
    parser.add_argument("--ref-count", type=int, default=3)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--min-similarity", type=float, default=0.65)
    parser.add_argument("--short-line-tokens", type=int, default=3)
    parser.add_argument("--delivery-refs", action="store_true",
                        help="condition each line on delivery-matched voice references")
    parser.add_argument("--identity-gate", action="store_true",
                        help="enforce calibrated speaker identity via the balanced verifier")
    parser.add_argument("--verifier-mode", choices=("off", "balanced", "high_precision"),
                        default="off", help="multi-signal verifier acceptance mode")
    parser.add_argument("--apply-accents", action="store_true", default=True,
                        help="apply the per-speaker accent direction (default: on; the "
                             "owner ruled the accent is part of the character)")
    parser.add_argument("--no-accents", dest="apply_accents", action="store_false",
                        help="synthesize without the per-speaker accent direction")
    parser.add_argument("--use-rvc", dest="use_rvc", action="store_true", default=True,
                        help="convert the Drama 3 output through RVC (default: on, this is "
                             "the owner-ruled production path)")
    parser.add_argument("--drama3-only", dest="use_rvc", action="store_false",
                        help="diagnostic only: skip RVC conversion")
    parser.add_argument("--allow-shared-gpu", action="store_true",
                        help="require enough free VRAM instead of an otherwise idle GPU")
    parser.add_argument("--gpu-min-free-mib", type=int, default=22900,
                        help="free VRAM the shared-GPU gate requires (default covers "
                             "the measured Drama 3 peak of 22,829 MiB)")
    parser.add_argument("--staging-pass", action="store_true",
                        help="explicit isolated staging pass (owner-authorized "
                             "2026-10-30): diagnostic render to an isolated "
                             "bin/staging/ subpath, never a production approval; "
                             "enables --drama3-only coverage passes. Requires "
                             "--staging-root/--output-root/--ledger-path under "
                             "bin/staging/.")
    parser.add_argument("--signoff-record", type=Path,
                        help="owner model/donor judgement record (never a production approval)")
    parser.add_argument("--production-record", type=Path,
                        help="append-only production recipe/take decision record")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)
    try:
        verifier_mode = (args.verifier_mode if args.verifier_mode != "off" else
                         "balanced" if args.identity_gate else "off")
        line_ids = None
        if args.line_ids:
            line_ids = json.loads(Path(args.line_ids).read_text(encoding="utf-8"))
            if not isinstance(line_ids, dict):
                raise ValueError("--line-ids must contain a JSON object of speaker to line ids")
        overrides = {}
        if args.output_root:
            overrides["output_root"] = args.output_root
        if args.staging_root:
            overrides["staging_root"] = args.staging_root
        if args.ledger_path:
            overrides["ledger_path"] = args.ledger_path
        report = run_dub(speakers=args.speakers, limit_per_speaker=args.limit,
                         line_ids=line_ids,
                         audition_only=args.staging_pass,
                         allow_unvalidated=args.staging_pass,
                         batch_size=args.batch_size, cpu_expert_layers=args.cpu_expert_layers,
                         ref_count=args.ref_count, seed=args.seed,
                         apply_accents=args.apply_accents, use_rvc=args.use_rvc,
                         signoff_record=args.signoff_record,
                         production_record=args.production_record,
                         delivery_match_refs=args.delivery_refs, verifier_mode=verifier_mode,
                         min_similarity=args.min_similarity,
                         short_line_tokens=args.short_line_tokens,
                         dry_run=args.dry_run, allow_shared_gpu=args.allow_shared_gpu,
                         gpu_min_free_mib=args.gpu_min_free_mib, **overrides)
    except (OSError, RuntimeError, ValueError, KeyError) as exc:
        print(f"dub generation failed: {exc}", file=sys.stderr)
        return 1
    print(json.dumps({"total_lines": report["total_lines"],
                      "pending_lines": report["pending_lines"],
                      "selected_lines": report.get("selected_lines", report["pending_lines"]),
                      "pending_review": report["pending_review"],
                      "pending_review_lines": report["pending_review_lines"],
                      "completed_lines": report["completed_lines"],
                      "failed_lines": report["failed_lines"],
                      "failed_batches": report["failed_batches"],
                      "voice_path": report["voice_path"],
                      "blocked_speakers": report["blocked_speakers"],
                      "gate": report["gate"]}, ensure_ascii=False))
    if report["failed_batches"]:
        for failure in report["failed_batches"]:
            print(f"batch failed: speaker={failure['speaker']} offset={failure['offset']} "
                  f"lines={failure['lines']} error={failure['error']}", file=sys.stderr)
        return 1
    if not args.dry_run and report["pending_lines"] and not report["gate"]["gated_lines"]:
        print("dub generation failed: intelligibility gate checked no lines", file=sys.stderr)
        return 1
    if report["failed_lines"]:
        print(f"dub generation rejected {report['failed_lines']} line(s); "
              f"they stay pending and were not written to output/", file=sys.stderr)
        return 1
    if not args.dry_run and report["pending_review"]:
        # Rendered work is not accepted work. A run must not report success while
        # selected takes still await the owner's production decision, whether the
        # review queue is the whole selection or mixed with fresh renders.
        print(f"dub generation needs owner review: {report['pending_review']} take(s) "
              "await production acceptance; no take is accepted automatically",
              file=sys.stderr)
        return 1
    if not args.dry_run and not report["completed_lines"] and not report.get(
            "selected_lines", report["pending_lines"] + report["pending_review"]):
        print("nothing selected: no takes were generated or accepted", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
