"""Offline RVC gate: English-ASR for speech, envelope/identity for declared textless clips."""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import hashlib
import json
import math
from pathlib import Path
import re
import subprocess
import sys
import wave

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from pipeline.rvc_convert import (RvcParams, build_rvc_command, build_rvc_env,
                                  preservation_metrics, verify_rvc_model)

SESSION = "subagent-T6.32"
INPUT_ROOT = ROOT / "input"
CRITERIA_VERSION = "textless-v2"
# Keep the production preservation_metrics limits, not newly tuned allowances.
# Historical accepted model reports omitted these measurements: they must BLOCK
# pending measurement, not be grandfathered in or used to weaken these limits.
# The newly recorded accepted Heavy report fits them: maximum clipping 0.0,
# maximum duration delta 0.017145833333333194 s, minimum envelope 0.9607667638.
MAX_CLIPPING_RATIO = .05  # Existing PCM limit: fraction with abs(sample) >= 32760.
MAX_DURATION_DELTA_S = .15  # Existing production absolute duration tolerance.
MIN_ENVELOPE = .50  # Frozen gate, unchanged for speech AND textless clips.
PRESERVATION_FIELDS = ("source_duration_s", "converted_duration_s", "duration_delta_s",
                       "envelope_correlation", "voiced_ratio_delta", "clipping_ratio")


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
    stay unknown so the gate blocks them. A true declaration needs independently
    resolvable game evidence; a manifest's own hash is not textless evidence.
    """
    if not manifest:
        return {}
    result = {}
    with manifest.open(encoding="utf-8", newline="") as stream:
        reader = csv.DictReader(stream, delimiter="\t")
        if reader.fieldnames not in (["role", "name"], ["role", "name", "textless"],
                                     ["role", "name", "textless", "evidence"]):
            raise ValueError("--clips TSV header must be role<TAB>name[<TAB>textless[<TAB>evidence]]")
        for row in reader:
            role, name = row["role"], row["name"]
            if None in row or not name or role not in ("train", "holdout"):
                raise ValueError(f"unsafe/invalid clip row: {row}")
            key = (role, name)
            if key in result:
                raise ValueError(f"ambiguous duplicate clip declaration: {key}")
            flag = {"true": True, "false": False}.get(row.get("textless", "false"))
            result[key] = {"textless": flag,
                           "textless_evidence": row.get("evidence") or None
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


def verify_textless_evidence(clip: dict, cache: dict) -> dict:
    """Resolve `input/path:start-end [Textless]` to this clip's game entry.

    The range must start at the matching vo/ audio entry and contain its literal
    [Textless] marker. Mere file existence, arbitrary prose and claims of absence
    cannot establish an exemption. Hash the actual cited bytes for stored proof.
    """
    evidence = clip.get("textless_evidence")
    match = re.fullmatch(r"(input/[^:\n]+):(\d+)(?:-(\d+))?\s+\[Textless\]",
                         evidence.strip()) if isinstance(evidence, str) else None
    if not match:
        return {"status": "BLOCKED", "reason": "missing or unresolvable textless evidence"}
    relative = Path(match[1]).relative_to("input")
    path = (INPUT_ROOT / relative).resolve()
    if ".." in relative.parts or not path.is_relative_to(INPUT_ROOT.resolve()):
        return {"status": "BLOCKED", "reason": "textless evidence escapes input/"}
    try:
        if path not in cache:
            data = path.read_bytes()
            cache[path] = (hashlib.sha256(data).hexdigest(), data.splitlines())
        digest, lines = cache[path]
        start, end = int(match[2]), int(match[3] or match[2])
        if not 1 <= start <= end <= len(lines):
            raise ValueError("locator is outside game file")
        # Game scripts include legacy-encoded prose elsewhere; only the cited
        # audio entry/marker needs decoding. Never replace bytes in the evidence.
        excerpt = [line.decode("utf-8-sig") for line in lines[start - 1:end]]
        asset = re.fullmatch(r'\s*"?(vo/[^"\s]+\.(?:wav|mp3))"?\s*', excerpt[0])
        if not asset:
            raise ValueError("locator does not start at an audio entry")
        source = Path(asset[1]).with_suffix("").relative_to("vo")
        name = Path(clip.get("name") or "").with_suffix("").as_posix()
        if name not in (source.as_posix(), source.as_posix().replace("/", "_"), source.name):
            raise ValueError("locator belongs to a different clip")
        if not any(line.strip() == "[Textless]" for line in excerpt):
            raise ValueError("locator contains no game [Textless] marker")
        if any(re.match(r'\s*"?vo/', line) for line in excerpt[1:]):
            raise ValueError("locator spans multiple game entries")
        return {"status": "VERIFIED", "path": match[1], "start_line": start, "end_line": end,
                "file_sha256": digest, "game_audio": asset[1],
                "excerpt_sha256": hashlib.sha256("\n".join(excerpt).encode()).hexdigest()}
    except (OSError, UnicodeError, ValueError) as error:
        return {"status": "BLOCKED", "reason": f"unresolvable textless evidence: {error}"}


def gate_structure(clips: list[dict], *, evidence_checks=None) -> tuple[dict, dict, list[str]]:
    """Check declarations, identity and sample coverage without requiring metrics."""
    groups = {role: [c for c in clips if c.get("role") == role] for role in ("train", "holdout")}
    role_basis, blocked = {}, []
    cache = {}
    for clip in clips:
        check = (verify_textless_evidence(clip, cache) if clip.get("textless") is True
                 else {"status": "NOT_APPLICABLE"})
        if evidence_checks is not None:
            evidence_checks.append(check)
        if check["status"] == "BLOCKED":
            blocked.append(f"{clip.get('role')}/{clip.get('name')}: {check['reason']}")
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
    evidence_checks = []
    groups, role_basis, blocked = gate_structure(clips, evidence_checks=evidence_checks)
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
    measured = []
    for clip, evidence in zip(clips, evidence_checks):
        metrics = clip.get("preservation")
        check = {"role": clip.get("role"), "name": clip.get("name"),
                 "textless_evidence": evidence, "preservation": metrics,
                 "envelope": clip.get("envelope"), "idx0": clip.get("idx0"),
                 "idx050": clip.get("idx050")}
        measured.append(check)
        label = f"{clip.get('role')}/{clip.get('name')}: preservation"
        if not isinstance(metrics, dict) or any(key not in metrics for key in
                                                (*PRESERVATION_FIELDS, "problems")):
            blocked.append(f"{label} measurements missing/unavailable")
            continue
        if not all(finite(metrics[key]) for key in PRESERVATION_FIELDS):
            failures.append(f"{label} nonfinite/invalid measurement")
            continue
        # Positive durations prove nonempty PCM. The mature PCM reader rejects
        # floating/nonfinite formats; unavailable measurements BLOCK, never pass.
        if metrics["source_duration_s"] <= 0 or metrics["converted_duration_s"] <= 0:
            failures.append(f"{label} empty audio")
        if metrics["clipping_ratio"] > MAX_CLIPPING_RATIO or metrics["clipping_ratio"] < 0:
            failures.append(f"{label} clipping ratio outside [0, {MAX_CLIPPING_RATIO:.2f}]")
        if (not 0 <= metrics["duration_delta_s"] <= MAX_DURATION_DELTA_S or
                abs(metrics["converted_duration_s"] - metrics["source_duration_s"])
                > MAX_DURATION_DELTA_S):
            failures.append(f"{label} duration mismatch exceeds {MAX_DURATION_DELTA_S:.2f}s")
        if not MIN_ENVELOPE <= metrics["envelope_correlation"] <= 1.000000000001:
            failures.append(f"{label} envelope correlation below {MIN_ENVELOPE:.2f} or invalid")
        if not isinstance(metrics["problems"], list):
            blocked.append(f"{label} problem list missing/invalid")
        elif metrics["problems"]:
            failures.append(f"{label} problems: {metrics['problems']}")
    checks = {"thresholds": {"train_idx0_mean_min": .80, "holdout_idx0_mean_min": .75,
                              "envelope_min": MIN_ENVELOPE,
                              "max_clipping_ratio": MAX_CLIPPING_RATIO,
                              "max_duration_delta_s": MAX_DURATION_DELTA_S},
              "audio_validity": "nonempty finite signed-16-bit PCM; preservation problems must be empty",
              "scope": "idx0 acceptance take; idx050 ASR remains diagnostic only", "clips": measured}
    # Invalid measured values are recorded explicitly but remain valid JSON.
    checks = json.loads(json.dumps(checks, default=str), parse_constant=lambda value: value)
    bases = set(role_basis.values())
    basis = "unknown" if "unknown" in bases else next(iter(bases)) if len(bases) == 1 else "mixed"
    identity = {"criteria_version": CRITERIA_VERSION, "model_hash": model_hash,
                 "seed": seed, "checks": checks, "clips": sorted((
        (c.get("role"), c.get("name"), c.get("clip_sha256"), c.get("converted_sha256"),
         c.get("converted050_sha256"), c.get("textless"), c.get("textless_evidence"))
        for c in clips), key=lambda row: json.dumps(row))}
    return {"status": "BLOCKED" if blocked else "FAIL" if failures else "PASS",
            "reasons": blocked + failures, "train_idx0_mean": means["train"],
            "holdout_idx0_mean": means["holdout"], "criteria_version": CRITERIA_VERSION,
            "acceptance_basis": basis, "role_basis": role_basis,
            "checks": checks,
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
        # The converter's own message is the only way to tell a bad clip from a bad model.
        lines = (proc.stderr or proc.stdout or "").strip().splitlines()
        detail = " | ".join(line.strip() for line in lines[-3:])[:400]
        raise RuntimeError(f"conversion failed or output missing: {source} rc={proc.returncode}"
                           + (f": {detail}" if detail else ""))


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
                try:
                    row["preservation"] = preservation_metrics(source, destination)
                except (OSError, ValueError, EOFError, wave.Error) as error:
                    row["preservation"] = {"measurement_error": str(error)}
                row["envelope"] = row["preservation"].get("envelope_correlation")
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
