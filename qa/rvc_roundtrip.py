"""Offline RVC gate: English-ASR for speech, envelope/identity for declared textless clips."""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import hashlib
import json
import math
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from pipeline.rvc_convert import (RvcParams, build_rvc_command, build_rvc_env,
                                  preservation_metrics, verify_rvc_model)

SESSION = "subagent-T6.32"
CRITERIA_VERSION = "textless-v1"


def log(level, event, **fields):
    stamp = dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")
    detail = " ".join(f"{k}={str(v).replace(chr(10), ' ')!r}" for k, v in fields.items())
    with (ROOT / "log.txt").open("a", encoding="utf-8") as stream:
        stream.write(f"[{stamp}] [{SESSION}] [RVC_ROUNDTRIP] [{level}] {event} {detail}\n")


def similarity(expected: str, actual: str) -> float:
    from qa.audio_qa import token_similarity
    return token_similarity(expected, actual)


def clip_declarations(manifest: Path | None) -> dict[tuple[str, str], dict]:
    """Read explicit clip attributes; a missing column never grants an ASR exemption.

    `textless` accepts only lowercase true/false. Unknown or blank declarations
    stay unknown so the gate blocks them. A true declaration is the caller's
    evidence-backed assertion, not a conclusion drawn from transcription.
    """
    if not manifest:
        return {}
    digest = hashlib.sha256(manifest.read_bytes()).hexdigest()
    result = {}
    with manifest.open(encoding="utf-8", newline="") as stream:
        reader = csv.DictReader(stream, delimiter="\t")
        if reader.fieldnames not in (["role", "name"], ["role", "name", "textless"],
                                     ["role", "name", "textless", "evidence"]):
            raise ValueError("--clips TSV header must be role<TAB>name[<TAB>textless[<TAB>evidence]]")
        for line, row in enumerate(reader, 2):
            role, name = row["role"], row["name"]
            if None in row or not name or role not in ("train", "holdout"):
                raise ValueError(f"unsafe/invalid clip row: {row}")
            key = (role, name)
            if key in result:
                raise ValueError(f"ambiguous duplicate clip declaration: {key}")
            flag = {"true": True, "false": False}.get(row.get("textless", "false"))
            result[key] = {"textless": flag,
                           "textless_evidence": (row.get("evidence") or
                               f"clip-manifest:{digest}:line:{line}")
                           if "textless" in row else "default-text-bearing:no-declaration"}
    return result


def resolve_clips(dataset: Path, manifest: Path | None = None) -> list[dict]:
    if manifest:
        result = []
        for (role, name), attributes in clip_declarations(manifest).items():
            rel = Path(name)
            if rel.is_absolute() or ".." in rel.parts:
                raise ValueError(f"unsafe/invalid clip path: {name}")
            path = (dataset / role / rel).resolve()
            if not path.is_relative_to((dataset / role).resolve()):
                raise ValueError(f"clip escapes role directory: {name}")
            result.append({"role": role, "name": rel.as_posix(), "path": path, **attributes})
        return result
    return ([{"role": role, "name": p.relative_to(dataset / role).as_posix(), "path": p,
              "textless": False, "textless_evidence": "default-text-bearing:no-declaration"}
            for role in ("train", "holdout")
            for p in sorted((dataset / role).rglob("*.wav"))[:(3 if role == "train" else 2)]])


def gate_structure(clips: list[dict]) -> tuple[dict, dict, list[str]]:
    """Check declarations, identity and sample coverage without requiring metrics."""
    groups = {role: [c for c in clips if c.get("role") == role] for role in ("train", "holdout")}
    role_basis, blocked = {}, []
    for role, group in groups.items():
        required = 3 if role == "train" else 2
        lexical = [c for c in group if c.get("textless") is False]
        textless = [c for c in group if c.get("textless") is True]
        unknown = any(type(c.get("textless")) is not bool for c in group)
        role_basis[role] = ("unknown" if unknown or not group else
                            "mixed" if lexical and textless else "asr" if lexical else "textless")
        if unknown:
            blocked.append(f"{role}: unknown or ambiguous textless flag; explicit boolean required")
        identities = [(c.get("name"), c.get("clip_sha256")) for c in group]
        names = [name for name, _ in identities]
        hashes = [digest for _, digest in identities]
        valid_ids = (all(isinstance(v, str) and v for v in names + hashes)
                     and len(set(names)) == len(names)
                     and len(set(hashes)) == len(hashes))
        if len(group) < required or not valid_ids:
            blocked.append(f"{role}: requires {required} distinct clips with names and content hashes")
        if lexical and len(lexical) < required:
            blocked.append(f"{role}: requires {required} distinct text-bearing clips for ASR evidence")
    hashes = {role: {c["clip_sha256"] for c in group if isinstance(c.get("clip_sha256"), str)}
              for role, group in groups.items()}
    if hashes["train"] & hashes["holdout"]:
        blocked.append("train/holdout: source content hashes must be disjoint")
    if any(c.get("role") not in ("train", "holdout") for c in clips):
        blocked.append("unknown or missing clip role")
    return groups, role_basis, blocked


def evaluate_gate(clips: list[dict], model_hash: str, *, seed: int | None = None) -> dict:
    """Versioned criteria; mixed means ASR on speech AND envelope/identity on textless.

    Each role needs 3 train/2 holdout distinct clips. If any are text-bearing,
    that many distinct *text-bearing* clips are required as well. Old rows with
    no boolean declaration block rather than acquiring a new acceptance basis.
    """
    groups, role_basis, blocked = gate_structure(clips)
    failures, means = [], {}

    def finite(value):
        return type(value) in (int, float) and math.isfinite(value)

    for role, threshold in (("train", .80), ("holdout", .75)):
        lexical = [c for c in groups[role] if c.get("textless") is False]
        textless = [c for c in groups[role] if c.get("textless") is True]
        values = [c.get("idx0") for c in lexical]
        mean = sum(values) / len(values) if values and all(finite(v) for v in values) else None
        means[role] = mean if mean is not None and finite(mean) else None
        if lexical and means[role] is None:
            failures.append(f"{role}: empty or nonfinite idx0 score")
        elif lexical and mean < threshold:
            failures.append(f"{role}: idx0 mean below {threshold:.2f}")
        if any(not isinstance(c.get("converted_sha256"), str) or not c["converted_sha256"]
               for c in textless):
            blocked.append(f"{role}: textless clips require converted content hashes")
    if any(not finite(c.get("envelope")) or c["envelope"] < .50 for c in clips):
        failures.append("envelope correlation below 0.50 or invalid/missing")
    if any(not finite(c[key]) for c in clips for key in ("idx0", "idx050")
           if c.get(key) is not None):
        failures.append("invalid or nonfinite ASR metric")
    bases = set(role_basis.values())
    basis = "unknown" if "unknown" in bases else next(iter(bases)) if len(bases) == 1 else "mixed"
    identity = {"criteria_version": CRITERIA_VERSION, "model_hash": model_hash,
                "seed": seed, "clips": sorted((
        (c.get("role"), c.get("name"), c.get("clip_sha256"), c.get("converted_sha256"),
         c.get("converted050_sha256"), c.get("textless"), c.get("textless_evidence"))
        for c in clips), key=lambda row: json.dumps(row))}
    return {"status": "BLOCKED" if blocked else "FAIL" if failures else "PASS",
            "reasons": blocked + failures, "train_idx0_mean": means["train"],
            "holdout_idx0_mean": means["holdout"], "criteria_version": CRITERIA_VERSION,
            "acceptance_basis": basis, "role_basis": role_basis,
            "evidence_sha256": hashlib.sha256(json.dumps(identity, sort_keys=True).encode()).hexdigest()}


def local_asr_snapshot() -> Path:
    snapshots = ROOT / "thirdparty/asr/small-en/models--Systran--faster-whisper-small.en/snapshots"
    found = sorted(p for p in snapshots.glob("*") if (p / "model.bin").is_file())
    if len(found) != 1:
        raise RuntimeError(f"expected exactly one local small.en snapshot with model.bin; found {len(found)}")
    return found[0]


def load_asr():
    from faster_whisper import WhisperModel
    return WhisperModel(str(local_asr_snapshot()), device="cpu", compute_type="int8")


def transcribe(model, path: Path) -> str:
    segments, _ = model.transcribe(str(path), language="en")
    return " ".join(segment.text for segment in segments).strip()


def convert_clip(command: list[str], source: Path, destination: Path) -> None:
    destination.unlink(missing_ok=True)
    proc = subprocess.run(command, env=build_rvc_env(), capture_output=True, text=True)
    log("INFO" if proc.returncode == 0 else "FAIL", "conversion",
        name=source.name, returncode=proc.returncode, stdout=proc.stdout, stderr=proc.stderr)
    if proc.returncode or not destination.is_file():
        raise RuntimeError(f"conversion failed or output missing: {source} rc={proc.returncode}")


def run(model_dir: Path, dataset: Path, out: Path, clips=None, *, seed: int | None = None) -> dict:
    if seed is not None and (type(seed) is not int or not 0 <= seed < 2**32):
        raise ValueError("seed must be an integer between 0 and 4294967295")
    protocol = {"seed": seed, "mode": "legacy-unseeded" if seed is None else "seeded-v1",
                "gate_criteria_version": CRITERIA_VERSION,
                "validator_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest()}
    model = verify_rvc_model(model_dir.resolve(), check_hash=True)
    selected = resolve_clips(dataset.resolve(), clips)
    counts = {role: sum(c["role"] == role for c in selected) for role in ("train", "holdout")}
    identities = [(clip["role"], clip["name"] if clip["path"].is_relative_to(
                   (dataset / clip["role"]).resolve()) else "", clip["path"], clip)
                  for clip in selected]
    if counts["train"] < 3 or counts["holdout"] < 2 or any(not name for _, name, _, _ in identities):
        return {"model_hash": model["model_hash"], "clips": [], "protocol": protocol,
                "gate": evaluate_gate([], model["model_hash"], seed=seed)}
    if any(not p.is_file() for _, _, p, _ in identities):
        raise FileNotFoundError("one or more selected clip files are missing")
    pending = []
    for role, name, path, declaration in identities:
        pending.append({"role": role, "name": name,
                        "clip_sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
                        "textless": declaration["textless"],
                        "textless_evidence": declaration["textless_evidence"]})
    # Check identities/declarations before expensive work. Missing conversion and
    # metric evidence is expected here; it must never be reported as a PASS.
    _, _, initial_blockers = gate_structure(pending)
    if initial_blockers:
        initial_gate = evaluate_gate(pending, model["model_hash"], seed=seed)
        initial_gate["reasons"] = initial_blockers
        return {"model_hash": model["model_hash"], "clips": pending, "protocol": protocol,
                "gate": initial_gate}
    asr = load_asr() if any(row["textless"] is False for row in pending) else None
    out.mkdir(parents=True, exist_ok=True)
    results = []
    for i, (role, name, source, _) in enumerate(identities):
        row = pending[i].copy()
        original = None if row["textless"] else transcribe(asr, source)
        if not row["textless"] and not original:
            raise ValueError(f"non-speech/empty original: {name}")
        row["original_text"] = original
        for label, rate in (("idx0", 0.0), ("idx050", .5)):
            destination = out / f"{i:03d}_{label}.wav"
            command = build_rvc_command(model["model_path"], source, destination,
                                        index_path=model["index_path"], params=RvcParams(index_rate=rate),
                                        seed=seed)
            convert_clip(command, source, destination)
            converted_text = None if row["textless"] else transcribe(asr, destination)
            row[f"{label}_text"] = converted_text
            row[label] = None if row["textless"] else similarity(original, converted_text)
            row[f"{label}_sha256"] = hashlib.sha256(destination.read_bytes()).hexdigest()
            if label == "idx0":
                row["envelope"] = preservation_metrics(source, destination)["envelope_correlation"]
        row["converted_sha256"] = row["idx0_sha256"]
        row["converted050_sha256"] = row["idx050_sha256"]
        results.append(row)
    return {"model_hash": model["model_hash"], "clips": results, "protocol": protocol,
            "gate": evaluate_gate(results, model["model_hash"], seed=seed)}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", required=True); parser.add_argument("--dataset", required=True)
    parser.add_argument("--out", required=True); parser.add_argument("--clips")
    parser.add_argument("--seed", type=int, help="explicit inference seed; omitted means legacy unseeded")
    args = parser.parse_args(argv)
    try:
        result = run(Path(args.model).resolve(), Path(args.dataset).resolve(), Path(args.out).resolve(),
                     Path(args.clips).resolve() if args.clips else None, seed=args.seed)
    except Exception as error:
        log("FAIL", "execution-error", error=repr(error))
        print(json.dumps({"error": str(error)}, allow_nan=False))
        return 2
    print(json.dumps(result, allow_nan=False))
    return 0 if result["gate"]["status"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
