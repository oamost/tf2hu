"""Incremental per-speaker Hungarian voice-line production runner."""

from __future__ import annotations

import argparse
import csv
from datetime import datetime, timezone
from functools import lru_cache
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import wave

ROOT = Path(__file__).resolve().parents[1]


def _hash_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _line_hash(line_id: str, rel_path: str, text: str, tags: str, style: str) -> str:
    joined = "\0".join((line_id, rel_path, text, tags, style))
    return hashlib.sha256(joined.encode("utf-8")).hexdigest()


@lru_cache(maxsize=1)
def _seconds_by_path() -> dict[str, float]:
    from mapping.build_lines import build
    return {row["id"]: float(row["seconds"]) for row in build()}


def load_speaker_lines(speaker: str, *, apply_accents: bool = False) -> list[dict]:
    path = ROOT / "translation" / f"{speaker}.tsv"
    seconds = _seconds_by_path()
    accents = None
    if apply_accents:
        from qa.accent_directions import prefix_for
        accents = prefix_for
    result = []
    with path.open(encoding="utf-8", newline="") as stream:
        for row in csv.DictReader(stream, delimiter="\t"):
            line_id, rel_path = row["id"], row["path"]
            style = (accents(speaker, line_id) or "") if accents else ""
            result.append({"line_id": line_id, "rel_path": rel_path,
                           "hungarian": row["hungarian"], "tags": row["tags"],
                           "style": style, "seconds": seconds.get(rel_path, -1.0),
                           "target_output_path": str(Path("sound/vo") / rel_path),
                           "line_hash": _line_hash(line_id, rel_path, row["hungarian"],
                                                   row["tags"], style)})
    return sorted(result, key=lambda row: (row["line_id"], row["rel_path"]))


def _refs_hash(references) -> str:
    value = [{"audio_path": ref.audio_path, "text": ref.text} for ref in references]
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True,
                                     separators=(",", ":")).encode("utf-8")).hexdigest()


def plan_speaker(speaker: str, *, output_root: str | Path = ROOT / "output",
                 model_store: str | Path = Path("/prod/audiomodels/tf2hu"),
                 ledger: dict | None = None, ref_count: int = 3,
                 apply_accents: bool = False, require_rvc: bool = False) -> dict:
    """Plan one speaker's work.

    The voice path is part of a line's identity: a take produced through RVC is
    not interchangeable with one that is not, so the recorded model hash must
    match the path requested now. Without this, switching the production path
    would leave previously converted lines looking complete.
    """
    from mapping.reference_set import references_for
    model_dir = Path(model_store) / speaker
    model, provenance = model_dir / "model.pth", model_dir / "provenance.txt"
    rvc_ready = model.is_file() and provenance.is_file()
    model_hash = _hash_file(model) if rvc_ready and require_rvc else None
    references = references_for(speaker, count=ref_count)
    refs_hash = _refs_hash(references)
    ledger = ledger or {}
    lines = load_speaker_lines(speaker, apply_accents=apply_accents)
    pending, completed = [], 0
    for row in lines:
        target = Path(output_root) / "sound/vo" / row["rel_path"]
        old = ledger.get(speaker, {}).get(row["line_id"], {})
        if (old.get("line_hash") == row["line_hash"] and old.get("refs_hash") == refs_hash
                and old.get("rvc_model_hash") == model_hash and target.is_file()
                and target.stat().st_size > 0):
            completed += 1
        else:
            pending.append(row)
    blocked = None if rvc_ready or not require_rvc else f"missing trained RVC model for {speaker}"
    return {"speaker": speaker, "total_lines": len(lines), "completed_lines": completed,
            "pending_lines": pending, "rvc_ready": rvc_ready,
            "rvc_model_hash": model_hash, "refs_hash": refs_hash,
            "references": references, "blocked_reason": blocked}


def encode_to_output(source_wav: str | Path, target_output_path: str | Path, *,
                     reference_audio_path: str | Path | None = None,
                     rel_path: str | None = None, speaker: str | None = None,
                     sample_rate: int = 44100, ffmpeg: str = "ffmpeg",
                     runner=subprocess.run) -> dict:
    source, target = Path(source_wav), Path(target_output_path)
    if reference_audio_path is not None and Path(reference_audio_path).is_file():
        try:
            with wave.open(str(source), "rb") as handle:
                readable_wav = handle.getsampwidth() == 2
        except (wave.Error, EOFError, OSError):
            readable_wav = False
        if readable_wav:
            from pipeline.audio_mastering import master_audio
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
                return master_audio(master_source, target, reference_audio=reference_audio_path,
                                    tmp_dir=ROOT / "bin/staging", ffmpeg=ffmpeg, runner=runner)
            finally:
                if dsp_staging is not None:
                    dsp_staging.unlink(missing_ok=True)
    target.parent.mkdir(parents=True, exist_ok=True)
    staging = target.with_name(target.stem + ".staging" + target.suffix)
    if target.suffix.lower() == ".mp3":
        codec = ["-c:a", "libmp3lame", "-q:a", "2"]
    elif target.suffix.lower() == ".wav":
        codec = ["-c:a", "pcm_s16le"]
    else:
        raise ValueError(f"unsupported output extension: {target.suffix}")
    try:
        result = runner([ffmpeg, "-y", "-v", "error", "-i", str(source), "-ac", "1",
                         "-ar", str(sample_rate), *codec, str(staging)],
                        capture_output=True, text=True)
        if getattr(result, "returncode", 0):
            raise RuntimeError(f"ffmpeg conversion failed: {getattr(result, 'stderr', '')}")
        if not staging.is_file() or staging.stat().st_size == 0:
            raise ValueError("ffmpeg did not create a non-empty staged output")
        os.replace(staging, target)
    finally:
        staging.unlink(missing_ok=True)
    return {"output_path": str(target), "bytes": target.stat().st_size,
            "sha256": _hash_file(target)}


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


def run_dub(*, speakers: list[str] | None = None, output_root: str | Path = ROOT / "output",
            staging_root: str | Path = ROOT / "bin/staging/dub",
            ledger_path: str | Path = ROOT / "state/dub_ledger.json",
            model_store: str | Path = Path("/prod/audiomodels/tf2hu"),
            cpu_expert_layers: int = 14, ref_count: int = 3, seed: int = 42,
            batch_size: int = 100, limit_per_speaker: int | None = None,
            apply_accents: bool = False, use_rvc: bool = False,
            dry_run: bool = False, skip_gpu_check: bool = False,
            allow_shared_gpu: bool = False, gpu_min_free_mib: int = 20000,
            adapter_runner=subprocess.run, rvc_runner=subprocess.run,
            ffmpeg_runner=subprocess.run) -> dict:
    from mapping.reference_set import PRODUCTION_SPEAKERS, references_for
    from pipeline.synthesis_request import Sampling
    from pipeline.voice_synth import SpeakerVoiceProfile, SynthLineSpec, synthesize_speaker_batch

    selected = list(PRODUCTION_SPEAKERS) if speakers is None else speakers
    ledger_file = Path(ledger_path)
    ledger = json.loads(ledger_file.read_text(encoding="utf-8")) if ledger_file.is_file() else {}
    plans = [plan_speaker(speaker, output_root=output_root, model_store=model_store,
                          ledger=ledger, ref_count=ref_count, apply_accents=apply_accents,
                          require_rvc=use_rvc) for speaker in selected]
    if limit_per_speaker is not None:
        for plan in plans:
            plan["pending_lines"] = plan["pending_lines"][:limit_per_speaker]
    pending_count = sum(len(plan["pending_lines"]) for plan in plans)
    blocked = [plan["speaker"] for plan in plans if plan["blocked_reason"]]
    report = {"plans": plans, "total_lines": sum(plan["total_lines"] for plan in plans),
              "pending_lines": pending_count, "blocked_speakers": blocked,
              "completed_lines": 0, "failed_batches": [], "failed_lines": 0,
              "voice_path": "drama3+rvc" if use_rvc else "drama3"}
    if dry_run:
        return report
    if blocked and use_rvc:
        raise RuntimeError("blocked speakers: " + ", ".join(blocked))
    if not skip_gpu_check:
        from run.spike_drama3 import check_gpu_capacity, check_gpu_exclusive
        if allow_shared_gpu:
            check_gpu_capacity(min_free_mib=gpu_min_free_mib)
        else:
            check_gpu_exclusive()

    def fail(chunk, offset, exc):
        stderr = getattr(exc, "stderr", None) or ""
        report["failed_batches"].append({"speaker": current["speaker"], "offset": offset,
                                         "lines": len(chunk), "error": str(exc)[:400],
                                         "stderr_tail": " ".join(str(stderr).split())[-400:]})
        report["failed_lines"] += len(chunk)
        _log("batch-failed", speaker=current["speaker"], offset=offset, lines=len(chunk),
             error=str(exc)[:200])

    def process(chunk, offset):
        """Synthesize and emit one chunk, halving it on failure to isolate a bad line."""
        specs = [SynthLineSpec(row["line_id"], row["hungarian"], row["tags"],
                               row["style"], str(Path(staging_root) / current["speaker"] /
                                                "drama3" / f"{row['line_id']}.wav"))
                 for row in chunk]
        try:
            result = synthesize_speaker_batch(current["profile"], specs,
                                              staging_dir=Path(staging_root) / current["speaker"],
                                              cpu_expert_layers=cpu_expert_layers,
                                              adapter_runner=adapter_runner,
                                              rvc_runner=rvc_runner)
            items = {item["line_id"]: item for item in result["items"]}
            for row in chunk:
                source = items[row["line_id"]]["final_wav_path"]
                target = Path(output_root) / "sound/vo" / row["rel_path"]
                reference_audio_path = ROOT / "input/sound/vo" / row["rel_path"]
                encoded = encode_to_output(source, target,
                                           reference_audio_path=reference_audio_path,
                                           rel_path=row["rel_path"],
                                           speaker=current["speaker"],
                                           runner=ffmpeg_runner)
                ledger.setdefault(current["speaker"], {})[row["line_id"]] = {
                    "line_hash": row["line_hash"], "refs_hash": current["plan"]["refs_hash"],
                    "rvc_model_hash": (current["plan"]["rvc_model_hash"]
                                       if current["use_rvc"] else None),
                    "output_sha256": encoded["sha256"],
                    "profile_hash": result["profile_hash"]}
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
        report["completed_lines"] += len(chunk)
        _log("batch-complete", speaker=current["speaker"], completed=len(chunk), offset=offset)

    for plan in plans:
        speaker = plan["speaker"]
        refs = references_for(speaker, count=ref_count)
        model_dir = Path(model_store) / speaker
        with_rvc = bool(use_rvc) and plan["rvc_ready"]
        profile = SpeakerVoiceProfile(speaker_id=speaker, references=refs,
                                      sampling=Sampling(seed=seed, max_tokens=512),
                                      rvc_model_dir=model_dir if with_rvc else None)
        current = {"speaker": speaker, "plan": plan, "profile": profile, "use_rvc": with_rvc}
        pending = plan["pending_lines"]
        for offset in range(0, len(pending), batch_size):
            process(pending[offset:offset + batch_size], offset)
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--speakers", nargs="+")
    parser.add_argument("--limit", type=int)
    parser.add_argument("--batch-size", type=int, default=100)
    parser.add_argument("--cpu-expert-layers", type=int, default=14)
    parser.add_argument("--ref-count", type=int, default=3)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--apply-accents", action="store_true")
    parser.add_argument("--use-rvc", action="store_true",
                        help="add the RVC voice-conversion stage (off by default: it "
                             "destroys intelligibility, see WORK.md)")
    parser.add_argument("--drama3-only", action="store_true",
                        help="deprecated no-op: RVC-free synthesis is now the default")
    parser.add_argument("--allow-shared-gpu", action="store_true",
                        help="require enough free VRAM instead of an otherwise idle GPU")
    parser.add_argument("--gpu-min-free-mib", type=int, default=20000)
    args = parser.parse_args(argv)
    try:
        report = run_dub(speakers=args.speakers, limit_per_speaker=args.limit,
                         batch_size=args.batch_size, cpu_expert_layers=args.cpu_expert_layers,
                         ref_count=args.ref_count, seed=args.seed,
                         apply_accents=args.apply_accents, use_rvc=args.use_rvc,
                         dry_run=args.dry_run, allow_shared_gpu=args.allow_shared_gpu,
                         gpu_min_free_mib=args.gpu_min_free_mib)
    except (OSError, RuntimeError, ValueError, KeyError) as exc:
        print(f"dub generation failed: {exc}", file=sys.stderr)
        return 1
    print(json.dumps({"total_lines": report["total_lines"],
                      "pending_lines": report["pending_lines"],
                      "completed_lines": report["completed_lines"],
                      "failed_lines": report["failed_lines"],
                      "failed_batches": report["failed_batches"],
                      "voice_path": report["voice_path"],
                      "blocked_speakers": report["blocked_speakers"]}, ensure_ascii=False))
    if report["failed_batches"]:
        for failure in report["failed_batches"]:
            print(f"batch failed: speaker={failure['speaker']} offset={failure['offset']} "
                  f"lines={failure['lines']} error={failure['error']}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
