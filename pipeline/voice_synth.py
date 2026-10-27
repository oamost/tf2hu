"""Game-agnostic speaker-profile orchestration for voice synthesis."""

from __future__ import annotations

import hashlib
import json
import subprocess
from dataclasses import asdict, dataclass
from pathlib import Path

from pipeline.synthesis_request import Reference, Request, Sampling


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


def _convert_rvc(profile: SpeakerVoiceProfile, source_dir: Path, target_dir: Path,
                 lines: list[SynthLineSpec], runner) -> dict[str, dict]:
    # The RVC CLI runs from its own working directory, so every path handed to
    # it must be absolute or it resolves inside thirdparty/rvc/bin.
    source_dir = Path(source_dir).resolve()
    target_dir = Path(target_dir).resolve()
    target_dir.mkdir(parents=True, exist_ok=True)
    sources = sorted(source_dir.glob("*.wav"))
    try:
        from pipeline.rvc_convert import convert_batch
    except ImportError:
        convert_batch = None
    if convert_batch is None:
        raise RuntimeError("seeded RVC conversion component is unavailable")
    from pipeline.rvc_convert import RvcParams
    from pipeline.rvc_seed import derive_line_seed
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
        result = convert_batch(source, target_dir / source.name, profile.rvc_model_dir,
                               params=RvcParams(pitch=profile.rvc_pitch,
                                                index_rate=profile.rvc_index_rate,
                                                protect=profile.rvc_protect,
                                                seed=seed),
                               runner=runner)
        rows = result.get("items", result) if isinstance(result, dict) else result
        for item in rows:
            if isinstance(item, dict):
                dest = item.get("output_path", item.get("final_wav_path"))
                if dest:
                    mapped[source.name] = {"path": Path(dest), "seed": seed}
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
        final_path = conversion["path"] if conversion else drama_path
        copy["final_wav_path"] = str(final_path)
        if conversion:
            copy["rvc_seed"] = conversion["seed"]
        items.append(copy)
    if len(items) != len(lines):
        found = {item.get("line_id") for item in items}
        for line in lines:
            if line.line_id not in found:
                path = Path(line.output_path) if line.output_path else staging / "drama3" / f"{line.line_id}.wav"
                conversion = converted.get(path.name)
                item = {"line_id": line.line_id,
                        "final_wav_path": str(conversion["path"] if conversion else path)}
                if conversion:
                    item["rvc_seed"] = conversion["seed"]
                items.append(item)
    return {"speaker_id": profile.speaker_id, "profile_hash": profile_fingerprint(profile),
            "items": items, "drama3_session": session}
