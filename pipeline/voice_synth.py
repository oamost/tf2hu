"""Game-agnostic speaker-profile orchestration for voice synthesis."""

from __future__ import annotations

import hashlib
import json
import subprocess
from dataclasses import asdict, dataclass
from pathlib import Path

from pipeline import take_lineage
from pipeline.synthesis_request import Reference, Request, Sampling

VOICE_SYNTH_VERSION = "voice_synth/1"
RAW_STAGE = "drama3.raw"
RVC_STAGE = "rvc.converted"


@dataclass(frozen=True)
class SpeakerVoiceProfile:
    speaker_id: str
    references: tuple[Reference, ...]
    language: str = "hu"
    style: str = ""
    sampling: Sampling = Sampling(seed=42, max_tokens=512)
    chunk_chars: int = 0
    rvc_model_dir: Path | None = None
    rvc_pitch: int = 0
    rvc_index_rate: float = 0.75
    rvc_protect: float = 0.33

    def problems(self) -> list[str]:
        issues = []
        if not self.speaker_id.strip():
            issues.append("speaker_id must not be empty")
        if not 1 <= len(self.references) <= 16:
            issues.append("references must contain between 1 and 16 entries")
        for index, reference in enumerate(self.references):
            if not reference.audio_path.strip():
                issues.append(f"reference {index} is missing audio_path")
            if not reference.text.strip():
                issues.append(f"reference {index} is missing text")
        if not 0.0 <= self.rvc_index_rate <= 1.0:
            issues.append("rvc_index_rate must be within 0..1")
        if not 0.0 <= self.rvc_protect <= 0.5:
            issues.append("rvc_protect must be within 0..0.5")
        return issues


@dataclass(frozen=True)
class SynthLineSpec:
    line_id: str
    text: str
    tags: str = ""
    style_override: str | None = None
    output_path: str = ""
    sampling: Sampling | None = None


def build_speaker_requests(profile: SpeakerVoiceProfile, lines: list[SynthLineSpec], *,
                           out_dir: str | Path) -> list[Request]:
    problems = profile.problems()
    if problems:
        raise ValueError(f"{profile.speaker_id}: {'; '.join(problems)}")
    requests = []
    for line in lines:
        req = Request(line_id=line.line_id, text=line.text,
                      output_path=line.output_path or str(Path(out_dir) / f"{line.line_id}.wav"),
                      style=line.style_override if line.style_override is not None else profile.style,
                      tags=line.tags, language=profile.language,
                      references=profile.references,
                      sampling=line.sampling if line.sampling is not None else profile.sampling,
                      chunk_chars=profile.chunk_chars)
        problems = req.problems()
        if problems:
            raise ValueError(f"{line.line_id}: {'; '.join(problems)}")
        requests.append(req)
    return requests


def profile_fingerprint(profile: SpeakerVoiceProfile) -> str:
    data = {"speaker_id": profile.speaker_id,
            "references": [{"audio_path": ref.audio_path, "text": ref.text}
                           for ref in profile.references],
            "language": profile.language, "style": profile.style,
            "sampling": asdict(profile.sampling), "chunk_chars": profile.chunk_chars,
            "rvc_model_dir": str(profile.rvc_model_dir) if profile.rvc_model_dir else None,
            "rvc_pitch": profile.rvc_pitch, "rvc_index_rate": profile.rvc_index_rate,
            "rvc_protect": profile.rvc_protect}
    if profile.rvc_model_dir is not None:
        provenance = Path(profile.rvc_model_dir) / "provenance.txt"
        data["provenance_sha256"] = (hashlib.sha256(provenance.read_bytes()).hexdigest()
                                      if provenance.is_file() else None)
    canonical = json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _rvc_identity(model_dir: str | Path) -> dict:
    """Measure the actual RVC model/index bytes once per batch."""
    from pipeline.rvc_convert import verify_rvc_model

    info = verify_rvc_model(model_dir)
    model = take_lineage.artifact_evidence(info["model_path"])
    if model is None:
        raise FileNotFoundError(info["model_path"])
    if model.sha256 != info["model_hash"]:
        # A provenance record that disagrees with the bytes is not an identity
        # we may copy into a stage record and pretend was verified.
        raise ValueError("RVC model hash does not match provenance")
    index = (take_lineage.artifact_evidence(info["index_path"])
             if info["index_path"] is not None else None)
    return {"model_sha256": model.sha256, "model_bytes": model.bytes,
            "model_sha256_declared": info["model_hash"],
            "dataset_hash": info["dataset_hash"],
            "index_sha256": index.sha256 if index else None,
            "index_bytes": index.bytes if index else None,
            "index_present": index is not None,
            "model_dir": str(info["model_dir"])}


def _skipped_rvc_stage(raw_stage: take_lineage.StageRecord,
                       reason: str) -> take_lineage.StageRecord:
    return take_lineage.stage_record(
        stage=RVC_STAGE, component="voice_synth",
        component_version=VOICE_SYNTH_VERSION, status="skipped",
        input_sha256=raw_stage.output_sha256,
        detail={"reason": reason})


def _raw_capture(item: dict) -> dict:
    """Per-attempt raw Drama capture at the synthesis boundary.

    Persists the actual per-attempt output bytes/hash, seed and ordered
    reference identities from the adapter's validated attempt records.  A line
    without attempts carries an explicit empty capture, never invented
    measurements.
    """
    attempts = []
    for record in item.get("attempt_records", []):
        parsed = take_lineage.attempt_from_dict(record)
        request = parsed.request
        attempts.append({
            "attempt": parsed.attempt,
            "seed": parsed.seed,
            "output_sha256": parsed.output_sha256,
            "output_bytes": parsed.output_bytes,
            "artifact": parsed.artifact,
            "status": parsed.status,
            "outcome": parsed.outcome,
            "selected": parsed.selected,
            "failure": parsed.failure,
            "references": [
                {"index": ref.index, "text_sha256": ref.text_sha256,
                 "audio_sha256": ref.audio_sha256, "audio_bytes": ref.audio_bytes}
                for ref in (request.references if request else ())]})
    return {"attempts": attempts, "lineage_version": take_lineage.LINEAGE_VERSION}


def _adapter_raw_stage(item: dict) -> take_lineage.StageRecord:
    stages = item.get("stages")
    if stages:
        try:
            record = take_lineage.record_from_dict(stages[0])
        except (ValueError, KeyError, TypeError):
            record = None
        if isinstance(record, take_lineage.StageRecord):
            return record
    return take_lineage.unknown_stage(
        stage=RAW_STAGE, component="drama3_adapter", component_version="unknown",
        detail={"reason": "adapter raw stage evidence unavailable"})


def _convert_rvc(profile: SpeakerVoiceProfile, source_dir: Path, target_dir: Path,
                 lines: list[SynthLineSpec], runner) -> dict[str, dict]:
    # The RVC CLI runs from its own working directory, so every path handed to
    # it must be absolute or it resolves inside thirdparty/rvc/bin.
    source_dir = Path(source_dir).resolve()
    target_dir = Path(target_dir).resolve()
    target_dir.mkdir(parents=True, exist_ok=True)
    sources = sorted(source_dir.glob("*.wav"))
    try:
        from pipeline.rvc_convert import RvcParams, convert_batch
    except ImportError:
        convert_batch = None
    if convert_batch is None:
        raise RuntimeError("seeded RVC conversion component is unavailable")
    from pipeline.rvc_seed import derive_line_seed
    identity = _rvc_identity(profile.rvc_model_dir)
    mapped = {}
    by_source = {Path(line.output_path).name if line.output_path else f"{line.line_id}.wav": line
                 for line in lines}
    for source in sources:
        line = by_source.get(source.name)
        if line is None:
            # The staging directory is per speaker, not per batch, so files from
            # an earlier batch (or from the parent batch of a halved retry) are
            # still present. They are not part of this request and must not be
            # converted or treated as an error.
            continue
        sampling = line.sampling if line.sampling is not None else profile.sampling
        seed = derive_line_seed(line.line_id, sampling.seed)
        params = RvcParams(pitch=profile.rvc_pitch,
                           index_rate=profile.rvc_index_rate,
                           protect=profile.rvc_protect, seed=seed)
        # build_rvc_command sends index_rate 0.0 when no index file exists, so
        # the recorded effective option must say the same.
        effective_index_rate = (profile.rvc_index_rate
                                if identity["index_present"] else 0.0)
        result = convert_batch(source, target_dir / source.name, profile.rvc_model_dir,
                               params=params, runner=runner)
        rows = result.get("items", result) if isinstance(result, dict) else result
        source_evidence = take_lineage.artifact_evidence(source)
        for item in rows:
            if not isinstance(item, dict):
                continue
            dest = item.get("output_path", item.get("final_wav_path"))
            if not dest:
                continue
            dest = Path(dest)
            converted_evidence = take_lineage.artifact_evidence(dest)
            if converted_evidence is None:
                continue
            preservation = {key: item[key] for key in
                            ("source_duration_s", "converted_duration_s",
                             "duration_delta_s", "envelope_correlation",
                             "voiced_ratio_delta", "clipping_ratio", "problems")
                            if key in item} or None
            stage = take_lineage.stage_record(
                stage=RVC_STAGE, component="voice_synth",
                component_version=VOICE_SYNTH_VERSION, status="complete",
                options={"pitch": params.pitch, "f0_method": params.f0_method,
                         "index_rate": effective_index_rate,
                         "resample_sr": params.resample_sr,
                         "rms_mix_rate": params.rms_mix_rate,
                         "protect": params.protect,
                         "output_format": params.output_format},
                seed=seed,
                input_sha256=(source_evidence.sha256 if source_evidence else None),
                input_bytes=(source_evidence.bytes if source_evidence else None),
                output_sha256=converted_evidence.sha256,
                output_bytes=converted_evidence.bytes, artifact=str(dest),
                detail={**identity, "preservation": preservation,
                        "line_seed_basis": {"line_id": line.line_id,
                                            "synthesis_seed": sampling.seed}})
            mapped[source.name] = {"path": dest, "seed": seed, "stage": stage}
    missing = sorted(set(by_source) - set(mapped))
    if missing:
        raise ValueError(
            "seeded RVC conversion produced no output for: " + ", ".join(missing))
    return mapped


def synthesize_speaker_batch(profile: SpeakerVoiceProfile, lines: list[SynthLineSpec], *,
                             staging_dir: str | Path, cpu_expert_layers: int = 14,
                             context_length: int = 2048,
                             adapter_runner=subprocess.run,
                             rvc_runner=subprocess.run) -> dict:
    from pipeline import drama3_adapter

    staging = Path(staging_dir)
    requests = build_speaker_requests(profile, lines, out_dir=staging / "drama3")
    session = drama3_adapter.run_sequence(
        requests, staging_dir=staging / "drama3_work",
        cpu_expert_layers=cpu_expert_layers, context_length=context_length,
        runner=adapter_runner)
    converted = (_convert_rvc(profile, staging / "drama3", staging / "rvc", lines, rvc_runner)
                 if profile.rvc_model_dir is not None else {})
    items = []
    by_id = {line.line_id: line for line in lines}
    for item in session.get("items", []):
        copy = dict(item)
        line_id = copy.get("line_id", "")
        drama_path = Path(copy.get("output_path", staging / "drama3" / f"{line_id}.wav"))
        conversion = converted.get(drama_path.name)
        raw_stage = _adapter_raw_stage(copy)
        final_path = conversion["path"] if conversion else drama_path
        copy["final_wav_path"] = str(final_path)
        if conversion:
            copy["rvc_seed"] = conversion["seed"]
            rvc_stage = conversion["stage"]
        else:
            rvc_stage = _skipped_rvc_stage(
                raw_stage, "rvc model directory not configured"
                if profile.rvc_model_dir is None else "conversion unavailable")
        copy["stages"] = [take_lineage.record_to_dict(raw_stage),
                          take_lineage.record_to_dict(rvc_stage)]
        copy["raw_capture"] = _raw_capture(copy)
        items.append(copy)
    if len(items) != len(lines):
        found = {item.get("line_id") for item in items}
        for line in lines:
            if line.line_id not in found:
                path = Path(line.output_path) if line.output_path else staging / "drama3" / f"{line.line_id}.wav"
                conversion = converted.get(path.name)
                item = {"line_id": line.line_id,
                        "final_wav_path": str(conversion["path"] if conversion else path)}
                raw_stage = take_lineage.unknown_stage(
                    stage=RAW_STAGE, component="drama3_adapter",
                    component_version="unknown",
                    detail={"reason": "line absent from adapter session"})
                if conversion:
                    item["rvc_seed"] = conversion["seed"]
                    rvc_stage = conversion["stage"]
                else:
                    rvc_stage = _skipped_rvc_stage(
                        raw_stage, "rvc model directory not configured"
                        if profile.rvc_model_dir is None else "conversion unavailable")
                item["stages"] = [take_lineage.record_to_dict(raw_stage),
                                  take_lineage.record_to_dict(rvc_stage)]
                item["raw_capture"] = _raw_capture(item)
                items.append(item)
    return {"speaker_id": profile.speaker_id, "profile_hash": profile_fingerprint(profile),
            "items": items, "drama3_session": session,
            "lineage_version": take_lineage.LINEAGE_VERSION}
