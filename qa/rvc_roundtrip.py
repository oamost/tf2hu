"""Offline English-ASR RVC round-trip acceptance validator."""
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


def log(level, event, **fields):
    stamp = dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")
    detail = " ".join(f"{k}={str(v).replace(chr(10), ' ')!r}" for k, v in fields.items())
    with (ROOT / "log.txt").open("a", encoding="utf-8") as stream:
        stream.write(f"[{stamp}] [{SESSION}] [RVC_ROUNDTRIP] [{level}] {event} {detail}\n")


def similarity(expected: str, actual: str) -> float:
    from qa.audio_qa import token_similarity
    return token_similarity(expected, actual)


def resolve_clips(dataset: Path, manifest: Path | None = None) -> list[tuple[str, Path]]:
    if manifest:
        with manifest.open(encoding="utf-8", newline="") as stream:
            reader = csv.DictReader(stream, delimiter="\t")
            if reader.fieldnames != ["role", "name"]:
                raise ValueError("--clips TSV header must be role<TAB>name")
            result = []
            for row in reader:
                role, name = row["role"], row["name"]
                rel = Path(name)
                if role not in ("train", "holdout") or not name or rel.is_absolute() or ".." in rel.parts:
                    raise ValueError(f"unsafe/invalid clip row: {row}")
                path = (dataset / role / rel).resolve()
                if not path.is_relative_to((dataset / role).resolve()):
                    raise ValueError(f"clip escapes role directory: {name}")
                result.append((role, path))
            return result
    return ([('train', p) for p in sorted((dataset / 'train').rglob('*.wav'))[:3]] +
            [('holdout', p) for p in sorted((dataset / 'holdout').rglob('*.wav'))[:2]])


def evaluate_gate(clips: list[dict], model_hash: str, *, seed: int | None = None) -> dict:
    train = [c for c in clips if c.get("role") == "train"]
    holdout = [c for c in clips if c.get("role") == "holdout"]
    reasons, status = [], "PASS"
    for role, group, threshold in (("train", train, .80), ("holdout", holdout, .75)):
        identities = [(c.get("name"), c.get("clip_sha256")) for c in group]
        enough = len(group) >= (3 if role == "train" else 2)
        names = [name for name, _ in identities]
        hashes = [digest for _, digest in identities]
        valid_ids = (all(names) and all(hashes) and len(set(names)) == len(names)
                     and len(set(hashes)) == len(hashes))
        if not enough or not valid_ids:
            status = "BLOCKED"
            reasons.append(f"{role}: requires distinct clips with names and content hashes")
            continue
        values = [c.get("idx0") for c in group]
        if not all(isinstance(v, (int, float)) and math.isfinite(v) for v in values):
            status = "FAIL"; reasons.append(f"{role}: empty or nonfinite idx0 score")
        elif sum(values) / len(values) < threshold:
            status = "FAIL"; reasons.append(f"{role}: idx0 mean below {threshold:.2f}")
    train_hashes = {c.get("clip_sha256") for c in train if c.get("clip_sha256")}
    holdout_hashes = {c.get("clip_sha256") for c in holdout if c.get("clip_sha256")}
    if train_hashes & holdout_hashes:
        status = "BLOCKED"
        reasons.append("train/holdout: source content hashes must be disjoint")
    if clips and any(not isinstance(c.get("envelope"), (int, float)) or
                     not math.isfinite(c["envelope"]) or c["envelope"] < .50 for c in clips):
        status = "FAIL"; reasons.append("envelope correlation below 0.50 or invalid")
    if any(c.get("role") not in ("train", "holdout") for c in clips):
        status = "BLOCKED"
        reasons.append("unknown or missing clip role")
    train_mean = sum(c["idx0"] for c in train) / len(train) if train and all(
        isinstance(c.get("idx0"), (int, float)) and math.isfinite(c["idx0"]) for c in train) else None
    hold_mean = sum(c["idx0"] for c in holdout) / len(holdout) if holdout and all(
        isinstance(c.get("idx0"), (int, float)) and math.isfinite(c["idx0"]) for c in holdout) else None
    identity = {"model_hash": model_hash, "seed": seed, "clips": sorted((
        (c.get("role"), c.get("name"), c.get("clip_sha256"), c.get("converted_sha256"),
         c.get("converted050_sha256")) for c in clips), key=lambda row: json.dumps(row))}
    return {"status": status, "reasons": reasons, "train_idx0_mean": train_mean,
            "holdout_idx0_mean": hold_mean,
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
                "validator_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest()}
    model = verify_rvc_model(model_dir.resolve(), check_hash=True)
    selected = resolve_clips(dataset.resolve(), clips)
    counts = {role: sum(r == role for r, _ in selected) for role in ("train", "holdout")}
    identities = [(role, str(path.relative_to((dataset / role).resolve())) if path.is_relative_to((dataset / role).resolve()) else "", path)
                  for role, path in selected]
    if counts["train"] < 3 or counts["holdout"] < 2 or any(not name for _, name, _ in identities):
        return {"model_hash": model["model_hash"], "clips": [], "protocol": protocol,
                "gate": evaluate_gate([], model["model_hash"], seed=seed)}
    if any(not p.is_file() for _, _, p in identities):
        raise FileNotFoundError("one or more selected clip files are missing")
    source_hashes = {role: set() for role in ("train", "holdout")}
    for role, _, path in identities:
        source_hashes[role].add(hashlib.sha256(path.read_bytes()).hexdigest())
    if source_hashes["train"] & source_hashes["holdout"]:
        return {"model_hash": model["model_hash"], "clips": [], "protocol": protocol,
                "gate": {"status": "BLOCKED", "reasons": [
                    "train/holdout: source content hashes must be disjoint"],
                    "train_idx0_mean": None, "holdout_idx0_mean": None,
                    "evidence_sha256": hashlib.sha256(json.dumps(
                        {"model_hash": model["model_hash"], "overlap": sorted(
                            source_hashes["train"] & source_hashes["holdout"]),
                         "seed": seed}, sort_keys=True).encode()).hexdigest()}}
    asr = load_asr()
    out.mkdir(parents=True, exist_ok=True)
    results = []
    for i, (role, name, source) in enumerate(identities):
        original = transcribe(asr, source)
        if not original:
            raise ValueError(f"non-speech/empty original: {name}")
        digest = hashlib.sha256(source.read_bytes()).hexdigest()
        row = {"role": role, "name": name, "original_text": original, "clip_sha256": digest}
        for label, rate in (("idx0", 0.0), ("idx050", .5)):
            destination = out / f"{i:03d}_{label}.wav"
            command = build_rvc_command(model["model_path"], source, destination,
                                        index_path=model["index_path"], params=RvcParams(index_rate=rate),
                                        seed=seed)
            convert_clip(command, source, destination)
            converted_text = transcribe(asr, destination)
            row[f"{label}_text"] = converted_text
            row[label] = similarity(original, converted_text)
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
