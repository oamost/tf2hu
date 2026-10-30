"""Owner-facing Drama 3 triple-take sample runner.

Generates 3 independent Drama 3 performances per selected line (different
seeds, identical text/references/tags/parameters), converts every take
through the character's RVC model and stores the results under
``bin/staging/{drama3,rvc}/<speaker>/<LINE-ID>/take_0N.wav`` for manual
listening.  This is a diagnostic sample pass: it never approves, replaces or
ranks takes, and it never writes outside ``bin/staging``.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import statistics
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_MODEL_STORE = Path("/prod/audiomodels/tf2hu")
DEFAULT_STAGING_ROOT = ROOT / "bin/staging"
DEFAULT_INPUT_ROOT = ROOT / "input"
BASE_SEED = 42
SEED_STRIDE = 1000
DEFAULT_LINES_PER_SPEAKER = 10
DEFAULT_TAKES = 3
DEFAULT_GPU_MIN_FREE_MIB = 22900
MAX_TOKENS = 512
CHALLENGE_RISKS = ("HIGH", "REVIEW")


def eligible_speakers() -> tuple[str, ...]:
    """Every production speaker with an 11-column corpus (bot_worker excluded)."""
    from mapping.reference_set import PRODUCTION_SPEAKERS
    return tuple(speaker for speaker in PRODUCTION_SPEAKERS if speaker != "bot_worker")


def select_sample_lines(rows: list[dict], count: int = DEFAULT_LINES_PER_SPEAKER) -> list[dict]:
    """Deterministic diverse selection: emotion round-robin, length spread,
    challenge preference.  Rows without ``tts_text`` are never eligible."""
    eligible = [row for row in rows if (row.get("tts_text") or "").strip()]
    by_tag: dict[str, list[dict]] = {}
    for row in eligible:
        by_tag.setdefault(row.get("tags") or "none", []).append(row)
    for tag in by_tag:
        by_tag[tag].sort(key=lambda item: item["line_id"])
    selected: list[dict] = []
    used: set[str] = set()
    while len(selected) < count:
        progress = False
        for tag in sorted(by_tag):
            if len(selected) >= count:
                break
            candidates = [item for item in by_tag[tag] if item["line_id"] not in used]
            if not candidates:
                continue
            median = (statistics.median(float(item["seconds"]) for item in selected)
                      if selected else 0.0)
            best = min(candidates, key=lambda item: (
                0 if item.get("timing_risk") in CHALLENGE_RISKS else 1,
                abs(float(item["seconds"]) - median),
                item["line_id"]))
            selected.append(best)
            used.add(best["line_id"])
            progress = True
        if not progress:
            break
    return sorted(selected, key=lambda item: item["line_id"])


def _take_paths(staging_root: Path, speaker: str, line_id: str, takes: int
                ) -> tuple[list[str], list[str]]:
    drama3 = [str(staging_root / "drama3" / speaker / line_id / f"take_{i+1:02d}.wav")
              for i in range(takes)]
    rvc = [str(staging_root / "rvc" / speaker / line_id / f"take_{i+1:02d}.wav")
           for i in range(takes)]
    return drama3, rvc


def build_sample_plan(*, speakers: list[str] | None = None,
                      count: int = DEFAULT_LINES_PER_SPEAKER,
                      takes: int = DEFAULT_TAKES,
                      staging_root: str | Path = DEFAULT_STAGING_ROOT,
                      model_store: str | Path = DEFAULT_MODEL_STORE,
                      input_root: str | Path = DEFAULT_INPUT_ROOT) -> dict:
    """Resolve lines, references, models and seeds for every selected take."""
    from mapping.reference_set import exclude_target_references, references_for
    from pipeline.rvc_convert import verify_rvc_model
    from pipeline.rvc_seed import derive_line_seed
    from run.generate_dub import load_speaker_lines

    staging = Path(staging_root)
    chosen_speakers = list(speakers) if speakers else list(eligible_speakers())
    plan = {"staging_root": str(staging), "model_store": str(Path(model_store)),
            "input_root": str(Path(input_root)),
            "base_seed": BASE_SEED, "seed_stride": SEED_STRIDE,
            "takes": takes, "lines_per_speaker": count, "speakers": {}}
    for speaker in chosen_speakers:
        rows = load_speaker_lines(speaker, apply_accents=True, input_root=input_root)
        selected = select_sample_lines(rows, count)
        owner_refs = references_for(speaker, count=3, input_root=input_root)
        lines = []
        for row in selected:
            owner = row["voice_speaker"]
            refs = exclude_target_references(owner, target_path=row["rel_path"],
                                             references=owner_refs, input_root=input_root)
            model_dir = Path(model_store) / owner
            model_info = verify_rvc_model(model_dir)
            drama3_paths, rvc_paths = _take_paths(staging, speaker, row["line_id"], takes)
            lines.append({
                "line_id": row["line_id"], "rel_path": row["rel_path"],
                "voice_speaker": owner, "tts_text": row["tts_text"],
                "tags": row["tags"], "style": row["style"],
                "seconds": row["seconds"], "timing_risk": row.get("timing_risk", ""),
                "refs": [(ref.audio_path, ref.text) for ref in refs],
                "drama3_seeds": [BASE_SEED + i * SEED_STRIDE for i in range(takes)],
                "rvc_seed": derive_line_seed(f"{speaker}:samples", BASE_SEED),
                "model_dir": str(model_dir),
                "model_hash": model_info["model_hash"],
                "index_present": model_info["index_path"] is not None,
                "drama3_paths": drama3_paths, "rvc_paths": rvc_paths})
        first = lines[0]
        if any(line["voice_speaker"] != first["voice_speaker"] for line in lines):
            raise ValueError(
                f"speaker {speaker} mixes voice owners; per-owner batches required")
        plan["speakers"][speaker] = {
            "model_dir": first["model_dir"], "model_hash": first["model_hash"],
            "index_present": first["index_present"],
            "rvc_seed": first["rvc_seed"], "lines": lines}
    return plan


def _sha256(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def run_samples(plan: dict, *, adapter_runner=subprocess.run, rvc_runner=subprocess.run,
                gpu_min_free_mib: int = DEFAULT_GPU_MIN_FREE_MIB,
                skip_gpu_check: bool = False, skip_rvc: bool = False,
                adapter_options: dict | None = None) -> dict:
    """Render every planned take; keep RVC output even when preservation QA
    flags it (listening pass: record, never gate, never retry-to-good)."""
    from pipeline import drama3_adapter
    from pipeline.rvc_convert import (RvcParams, build_rvc_command, build_rvc_env,
                                      preservation_metrics, verify_rvc_model)
    from pipeline.synthesis_request import Reference, Request, Sampling

    if not skip_gpu_check:
        from run.spike_drama3 import check_gpu_capacity
        check_gpu_capacity(min_free_mib=gpu_min_free_mib)

    staging = Path(plan["staging_root"])
    warnings: list[dict] = []
    written = 0
    manifest_speakers: dict[str, dict] = {}
    for speaker, entry in plan["speakers"].items():
        model_dir = Path(entry["model_dir"])
        model_info = verify_rvc_model(model_dir)
        requests = []
        for line in entry["lines"]:
            refs = tuple(Reference(path, text) for path, text in line["refs"])
            for index, seed in enumerate(line["drama3_seeds"]):
                request = Request(line_id=line["line_id"], text=line["tts_text"],
                                  output_path=line["drama3_paths"][index],
                                  style=line["style"], tags="", language="hu",
                                  references=refs,
                                  sampling=Sampling(seed=seed, max_tokens=MAX_TOKENS))
                problems = request.problems()
                if problems:
                    raise ValueError(f"{line['line_id']}: {'; '.join(problems)}")
                requests.append(request)
        drama3_adapter.run_sequence(
            requests, staging_dir=staging / "drama3_work" / speaker,
            cpu_expert_layers=14, context_length=2048, runner=adapter_runner,
            **(adapter_options or {}))
        for line in entry["lines"]:
            for path in line["drama3_paths"]:
                if not Path(path).is_file():
                    raise RuntimeError(f"Drama 3 output missing: {path}")
        if not skip_rvc:
            source = staging / "drama3" / speaker
            target = staging / "rvc" / speaker
            params = RvcParams(index_rate=0.75 if model_info["index_path"] else 0.0,
                                protect=0.33, seed=entry["rvc_seed"])
            command = build_rvc_command(model_info["model_path"], source, target,
                                        index_path=model_info["index_path"],
                                        params=params, recursive=True)
            result = rvc_runner(command, env=build_rvc_env(), capture_output=True,
                                text=True, timeout=3600)
            if result.returncode:
                raise RuntimeError(f"RVC conversion failed ({result.returncode}): "
                                   f"{result.stderr}")
            for line in entry["lines"]:
                for index in range(len(line["drama3_paths"])):
                    raw, converted = Path(line["drama3_paths"][index]), Path(line["rvc_paths"][index])
                    if not converted.is_file():
                        raise RuntimeError(f"RVC output missing: {converted}")
                    metrics = preservation_metrics(raw, converted)
                    if metrics["problems"]:
                        warnings.append({"speaker": speaker, "line_id": line["line_id"],
                                         "take": f"take_{index+1:02d}",
                                         "problems": list(metrics["problems"])})
        manifest_lines = []
        for line in entry["lines"]:
            files = {}
            for index in range(len(line["drama3_paths"])):
                take = f"take_{index+1:02d}"
                files[take] = {
                    "drama3": line["drama3_paths"][index],
                    "rvc": line["rvc_paths"][index] if not skip_rvc else None,
                    "drama3_sha256": _sha256(Path(line["drama3_paths"][index])),
                    "rvc_sha256": (_sha256(Path(line["rvc_paths"][index]))
                                   if not skip_rvc else None)}
                written += 1 + (0 if skip_rvc else 1)
            manifest_lines.append({
                "line_id": line["line_id"], "rel_path": line["rel_path"],
                "tts_text": line["tts_text"], "tags": line["tags"],
                "drama3_seeds": line["drama3_seeds"],
                "rvc_seed": None if skip_rvc else entry["rvc_seed"],
                "files": files})
        manifest_speakers[speaker] = {
            "model_dir": entry["model_dir"], "model_hash": entry["model_hash"],
            "lines": manifest_lines}
    manifest = {"staging_root": str(staging), "skip_rvc": skip_rvc,
                "base_seed": plan["base_seed"], "seed_stride": plan["seed_stride"],
                "speakers": manifest_speakers, "warnings": warnings}
    manifest_path = staging / "samples_manifest.json"
    staging.mkdir(parents=True, exist_ok=True)
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, sort_keys=True,
                                        indent=1), encoding="utf-8")
    expected = sum(len(entry["lines"]) * plan["takes"]
                   for entry in plan["speakers"].values()) * (1 + (0 if skip_rvc else 1))
    if written != expected:
        raise RuntimeError(f"sample pass wrote {written} files, expected {expected}")
    return {"written": written, "warnings": warnings, "manifest_path": str(manifest_path)}


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dry-run", action="store_true",
                        help="resolve the full sample plan and print it as JSON; "
                             "no GPU, no synthesis")
    parser.add_argument("--speakers", nargs="+",
                        help=f"default: all eligible speakers ({len(eligible_speakers())})")
    parser.add_argument("--count", type=int, default=DEFAULT_LINES_PER_SPEAKER)
    parser.add_argument("--takes", type=int, default=DEFAULT_TAKES)
    parser.add_argument("--staging-root", default=str(DEFAULT_STAGING_ROOT))
    parser.add_argument("--model-store", default=str(DEFAULT_MODEL_STORE))
    parser.add_argument("--input-root", default=str(DEFAULT_INPUT_ROOT))
    parser.add_argument("--gpu-min-free-mib", type=int, default=DEFAULT_GPU_MIN_FREE_MIB)
    parser.add_argument("--skip-gpu-check", action="store_true")
    parser.add_argument("--skip-rvc", action="store_true",
                        help="Drama 3 only (diagnostic; the sample pass includes RVC)")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _build_parser().parse_args(argv)
    try:
        plan = build_sample_plan(speakers=args.speakers, count=args.count,
                                 takes=args.takes, staging_root=args.staging_root,
                                 model_store=args.model_store, input_root=args.input_root)
    except (OSError, RuntimeError, ValueError, KeyError) as exc:
        print(f"sample plan failed: {exc}", file=sys.stderr)
        return 1
    if args.dry_run:
        print(json.dumps(plan, ensure_ascii=False, sort_keys=True, indent=1))
        return 0
    try:
        result = run_samples(plan, gpu_min_free_mib=args.gpu_min_free_mib,
                             skip_gpu_check=args.skip_gpu_check,
                             skip_rvc=args.skip_rvc)
    except (OSError, RuntimeError, ValueError, KeyError) as exc:
        print(f"sample pass failed: {exc}", file=sys.stderr)
        return 1
    print(json.dumps({"written": result["written"],
                      "warnings": len(result["warnings"]),
                      "manifest_path": result["manifest_path"]}, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
