"""Offline-safe adapter between synthesis requests and the pinned Drama 3 CLI."""

from __future__ import annotations

import hashlib
import json
import math
import os
import re
import shutil
import subprocess
import wave
from dataclasses import replace as dataclass_replace
from pathlib import Path

from common import paths
from pipeline import drama3_binding, take_lineage
from pipeline.synthesis_request import Request

THIRDPARTY = paths.THIRDPARTY
DEFAULT_MODEL_PATH = THIRDPARTY / "drama3-gguf/drama-3-backbone-8bit-F32-routers-BF16-embed-head-experts-Q4_K_S.gguf"
# Drama 3 GGUF V2 (Jmica/Drama-3-GGUF @060acc8, the fishaudio 2026-10-29 checkpoint); sha256 = the HF LFS oid.
EXPECTED_MODEL_BYTES = 25_634_025_024
EXPECTED_MODEL_SHA256 = "415e20ee598f51409864517b8e8b5efd51e50c45583a37c8ffaa70952fa15bd5"
DEFAULT_CLI_PATH = THIRDPARTY / "audio.cpp-drama3/app/audiocpp_cli"
# The development build's pins; a build on another machine writes thirdparty/audio.cpp-drama3/pins.json
# (run/build_audiocpp.sh) and that file wins.
from run import audiocpp_pins as _audiocpp_pins  # noqa: E402

_PINS = _audiocpp_pins.load()
EXPECTED_CLI_SHA256 = _PINS.get("audiocpp_cli", {}).get(
    "sha256", "aaa6799acf2a0a6a5247d22aa57b6805c8a9bfedf2828c6ef352f3c732167c51")
DEFAULT_SPEC_PATH = THIRDPARTY / "audio.cpp-drama3/model_specs/fish_drama3.json"
EXPECTED_SPEC_SHA256 = _PINS.get("fish_drama3_spec", {}).get(
    "sha256", "9aff8eac2232a7c398ed89878617e8ade92a3ae0304c16a46ce0b280e48cac6d")
DEFAULT_RUNTIME_DIR = THIRDPARTY / "audio.cpp-bin/runtime"
DEFAULT_TMP_DIR = paths.TMP
REQUIRED_RUNTIME_LIBS = ("libcudart.so.13", "libcublas.so.13", "libcublasLt.so.13", "libcufft.so.12")
CPU_EXPERT_LAYERS_BF16_24GB = 14
DEFAULT_MAX_TOKENS = 512
ADAPTER_VERSION = "drama3_adapter/1"
RAW_STAGE = "drama3.raw"


def _sha256(path: Path) -> str:
    with path.open("rb") as source:
        return hashlib.file_digest(source, "sha256").hexdigest()


def verify_pinned_assets(*, model_path: str | Path = DEFAULT_MODEL_PATH,
                         cli_path: str | Path = DEFAULT_CLI_PATH,
                         spec_path: str | Path = DEFAULT_SPEC_PATH,
                         runtime_dir: str | Path = DEFAULT_RUNTIME_DIR,
                         check_model_hash: bool = False,
                         expected_model_bytes: int = EXPECTED_MODEL_BYTES,
                         expected_model_sha256: str = EXPECTED_MODEL_SHA256,
                         expected_cli_sha256: str = EXPECTED_CLI_SHA256,
                         expected_spec_sha256: str = EXPECTED_SPEC_SHA256) -> dict:
    model, cli, spec, runtime = map(Path, (model_path, cli_path, spec_path, runtime_dir))
    for path in (model, cli, spec):
        if not path.is_file():
            raise FileNotFoundError(path)
    if not runtime.is_dir():
        raise FileNotFoundError(runtime)
    for library in REQUIRED_RUNTIME_LIBS:
        if not (runtime / library).is_file():
            raise FileNotFoundError(runtime / library)
    model_bytes = model.stat().st_size
    if model_bytes != expected_model_bytes:
        raise ValueError(f"model size mismatch: expected {expected_model_bytes}, got {model_bytes}")
    cli_hash, spec_hash = _sha256(cli), _sha256(spec)
    if cli_hash != expected_cli_sha256:
        raise ValueError(f"CLI SHA-256 mismatch: expected {expected_cli_sha256}, got {cli_hash}")
    if spec_hash != expected_spec_sha256:
        raise ValueError(f"spec SHA-256 mismatch: expected {expected_spec_sha256}, got {spec_hash}")
    # Hashing a 25 GB checkpoint is expensive, so it is opt-in.  When it was not
    # measured the actual hash is None and the declared identity is reported
    # separately; returning the expected hash as if it were measured would make
    # an unverified model indistinguishable from a verified one.
    model_hash = _sha256(model) if check_model_hash else None
    if check_model_hash and model_hash != expected_model_sha256:
        raise ValueError(f"model SHA-256 mismatch: expected {expected_model_sha256}, got {model_hash}")
    verified = model_hash is not None and model_hash == expected_model_sha256
    return {"model_path": model.resolve(), "cli_path": cli.resolve(),
            "spec_path": spec.resolve(), "runtime_dir": runtime.resolve(),
            "model_bytes": model_bytes, "model_bytes_expected": expected_model_bytes,
            "cli_sha256": cli_hash, "spec_sha256": spec_hash,
            "model_sha256": model_hash,
            "model_sha256_expected": expected_model_sha256,
            "model_hash_verified": verified,
            "model_identity": {"expected_sha256": expected_model_sha256,
                               "verified_sha256": model_hash,
                               "verified": verified,
                               "bytes": model_bytes,
                               "bytes_expected": expected_model_bytes}}


def prepare_reference_wav(audio_path: str | Path, cache_dir: str | Path, *,
                          ffmpeg: str = "ffmpeg", sample_rate: int = 44100,
                          runner=subprocess.run) -> Path:
    src = Path(audio_path)
    if not src.is_file():
        raise FileNotFoundError(src)
    if src.suffix.lower() == ".wav" and src.read_bytes()[:4] == b"RIFF":
        return src.resolve()
    content_hash = hashlib.sha256(src.read_bytes()).hexdigest()[:16]
    cache = Path(cache_dir)
    cache.mkdir(parents=True, exist_ok=True)
    target = cache / f"{src.stem}_{content_hash}.wav"
    if target.is_file() and target.read_bytes()[:4] == b"RIFF":
        return target.resolve()
    tmp_wav = target.with_name(f"{target.stem}.staging.wav")
    try:
        result = runner([ffmpeg, "-y", "-v", "error", "-i", str(src), "-ac", "1",
                         "-ar", str(sample_rate), "-c:a", "pcm_s16le", str(tmp_wav)],
                        capture_output=True, text=True)
        if getattr(result, "returncode", 0) != 0:
            raise subprocess.CalledProcessError(result.returncode, result.args,
                                                output=getattr(result, "stdout", None),
                                                stderr=getattr(result, "stderr", None))
        if not tmp_wav.is_file():
            raise ValueError("ffmpeg did not create the converted WAV")
        os.replace(tmp_wav, target)
        if target.read_bytes()[:4] != b"RIFF":
            raise ValueError(f"converted reference is not a RIFF WAV: {target}")
        return target.resolve()
    finally:
        tmp_wav.unlink(missing_ok=True)


def build_cli_sequence(requests: list[Request], ref_cache_dir: str | Path, *,
                       extra: dict | None = None, ffmpeg: str = "ffmpeg",
                       runner=subprocess.run) -> tuple[list[dict], list[tuple[str, Path, Request]]]:
    sequence: list[dict] = []
    item_map: list[tuple[str, Path, Request]] = []
    for req in requests:
        for entry in drama3_binding.to_sequence([req], extra=extra):
            idx = len(sequence)
            safe_id = re.sub(r"[^A-Za-z0-9_-]+", "_", req.line_id).strip("_") or "item"
            req_id = f"req_{idx:04d}_{safe_id}"
            entry["id"] = req_id
            item_map.append((req_id, Path(entry["output_path"]), req))
            if "max_tokens" not in entry:
                entry["max_tokens"] = DEFAULT_MAX_TOKENS
            if "multi_reference_cond" in entry:
                refs = json.loads(entry["multi_reference_cond"])
                for reference in refs:
                    reference["audio_path"] = str(prepare_reference_wav(
                        reference["audio_path"], ref_cache_dir, ffmpeg=ffmpeg,
                        runner=runner))
                entry["multi_reference_cond"] = json.dumps(refs, ensure_ascii=False)
            option_keys = ("temperature", "top_p", "top_k", "max_tokens", "seed",
                           "multi_reference_cond", "text_chunk_size", "text_chunk_mode")
            entry["options"] = {key: entry[key] for key in option_keys if key in entry}
            sequence.append(entry)
    return sequence, item_map


def build_command(cli_path: str | Path, model_path: str | Path,
                  sequence_path: str | Path, out_dir: str | Path, *,
                  backend: str = "cuda", device: int = 0, task: str = "clon",
                  cpu_expert_layers: int = CPU_EXPERT_LAYERS_BF16_24GB,
                  context_length: int = 2048, disk_experts: bool = False,
                  expert_cache_size: int = 32, threads: int = 4,
                  batch_manifest_out: str | Path | None = None,
                  metrics: bool = True, extra_session: dict | None = None) -> list[str]:
    command = drama3_binding.argv(str(cli_path), str(model_path), str(sequence_path),
                                  backend=backend, device=device, task=task,
                                  out_dir=str(out_dir))
    command += ["--threads", str(threads)]
    options = drama3_binding.session_options(
        cpu_expert_layers=cpu_expert_layers, context_length=context_length,
        disk_experts=disk_experts, expert_cache_size=expert_cache_size,
        extra=extra_session)
    prefix = f"{drama3_binding.FAMILY}."
    for key, value in sorted(options.items()):
        prefixed = key if key.startswith(prefix) else prefix + key
        formatted = str(value).lower() if isinstance(value, bool) else str(value)
        command += ["--session-option", f"{prefixed}={formatted}"]
    if batch_manifest_out is not None:
        command += ["--batch-manifest-out", str(batch_manifest_out)]
    if metrics:
        command.append("--metrics")
    return command


def build_env(runtime_dir: str | Path = DEFAULT_RUNTIME_DIR,
              tmp_dir: str | Path = DEFAULT_TMP_DIR,
              base_env: dict | None = None) -> dict[str, str]:
    env = dict(os.environ if base_env is None else base_env)
    env.update(drama3_binding.env(runtime_dir, base_env=env))
    temp = Path(tmp_dir)
    temp.mkdir(parents=True, exist_ok=True)
    for key in ("TMPDIR", "TMP", "TEMP"):
        env[key] = str(temp.resolve())
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    return env


def verify_wav_output(path: str | Path, *, min_duration_s: float = 0.05) -> dict:
    wav_path = Path(path)
    with wave.open(str(wav_path), "rb") as audio:
        channels, width, rate, frames = (audio.getnchannels(), audio.getsampwidth(),
                                          audio.getframerate(), audio.getnframes())
        if channels < 1 or width not in (1, 2, 3, 4) or rate <= 0 or frames <= 0:
            raise ValueError(f"invalid WAV properties: {wav_path}")
        duration = frames / rate
        if duration < min_duration_s:
            raise ValueError(f"WAV duration {duration:.6f}s below {min_duration_s}s: {wav_path}")
        raw = audio.readframes(frames)
    values: list[int] = []
    if width == 1:
        values = [sample - 128 for sample in raw]
    elif width == 2:
        values = [int.from_bytes(raw[i:i + 2], "little", signed=True)
                  for i in range(0, len(raw), 2)]
    elif width == 3:
        for i in range(0, len(raw), 3):
            sample = int.from_bytes(raw[i:i + 3], "little", signed=False)
            values.append(sample - (1 << 24) if sample & (1 << 23) else sample)
    else:
        values = [int.from_bytes(raw[i:i + 4], "little", signed=True)
                  for i in range(0, len(raw), 4)]
    peak = max((abs(value) for value in values), default=0)
    if peak == 0:
        raise ValueError(f"WAV is silent: {wav_path}")
    rms = math.sqrt(sum(value * value for value in values) / len(values))
    return {"path": str(wav_path), "sample_rate": rate, "channels": channels,
            "sampwidth": width, "frames": frames, "duration_s": duration,
            "peak_abs": peak, "rms": rms}


def _parse_value(value: str):
    lowered = value.lower()
    if lowered in ("true", "false"):
        return lowered == "true"
    try:
        return int(value)
    except ValueError:
        try:
            return float(value)
        except ValueError:
            return value


def parse_cli_output(stdout: str) -> dict:
    result = {"session": {"prepare_ms": None, "wall_ms": None, "family": None,
                          "task": None, "mode": None}, "requests": {}}
    request_fields = ("wall_ms", "audio_duration_ms", "rtf", "x_realtime",
                      "peak_rss_mb", "sample_rate", "channels", "frames",
                      "reached_limit", "schema_wall_ms")

    def consume(kind: str, fields: dict, req_id: str | None = None) -> None:
        if kind == "session":
            for key in result["session"]:
                if key in fields:
                    result["session"][key] = _parse_value(str(fields[key]))
        elif req_id:
            values = {key: _parse_value(str(fields[key])) for key in request_fields
                      if key in fields}
            result["requests"].setdefault(req_id, {key: None for key in request_fields})
            result["requests"][req_id].update(values)

    # Accept both JSON records, the real audiocpp_cli --metrics lines, and
    # generic key=value lines.
    current_req_id: str | None = None
    metric_key_map = {
        "wall_ms": "wall_ms",
        "audio_duration_ms": "audio_duration_ms",
        "rtf": "rtf",
        "x_realtime": "x_realtime",
        "memory.peak_rss_mb": "peak_rss_mb",
        "peak_rss_mb": "peak_rss_mb",
        "sample_rate": "sample_rate",
        "channels": "channels",
        "frames": "frames",
        "reached_limit": "reached_limit",
        "schema_wall_ms": "schema_wall_ms",
    }
    for raw_line in stdout.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        try:
            record = json.loads(line)
        except (TypeError, ValueError):
            record = None
        if isinstance(record, dict):
            if isinstance(record.get("session"), dict):
                consume("session", record["session"])
            elif record.get("type") == "session" or "session" in str(record.get("record", "")):
                consume("session", record)
            requests_record = record.get("requests")
            if isinstance(requests_record, dict):
                for req_id, fields in requests_record.items():
                    if isinstance(fields, dict):
                        consume("request", fields, str(req_id))
            elif record.get("type") == "request":
                consume("request", record, str(record.get("id", "")) or None)
            continue

        # 1. [TIMING] session.prepare_ms <val> / [TIMING] session.wall_ms <val>
        timing_session = re.match(r"^\[TIMING\]\s+session\.(prepare_ms|wall_ms)\s+(\S+)$", line)
        if timing_session:
            consume("session", {timing_session.group(1): timing_session.group(2)})
            continue

        # 2. [TIMING] request.<req_id>.wall_ms <val>
        timing_req = re.match(r"^\[TIMING\]\s+request\.(.+)\.wall_ms\s+(\S+)$", line)
        if timing_req:
            req_id = timing_req.group(1)
            current_req_id = req_id
            consume("request", {"wall_ms": timing_req.group(2)}, req_id)
            continue

        # 3. metrics[<req_id>].<key>=<val>
        metric_match = re.match(r"^metrics\[([^\]]+)\]\.([A-Za-z0-9_.-]+)=(.+)$", line)
        if metric_match:
            req_id, raw_key, raw_val = metric_match.groups()
            current_req_id = req_id
            mapped_key = metric_key_map.get(raw_key)
            if mapped_key:
                consume("request", {mapped_key: raw_val}, req_id)
            continue

        # 4. custom_schema_output={"schema":...,"data":{...}}
        if line.startswith("custom_schema_output="):
            try:
                schema_obj = json.loads(line.split("=", 1)[1])
            except ValueError:
                schema_obj = {}
            data = schema_obj.get("data") if isinstance(schema_obj, dict) else None
            if isinstance(data, dict) and current_req_id:
                mapped = {}
                if "frames" in data:
                    mapped["frames"] = data["frames"]
                if "reached_limit" in data:
                    mapped["reached_limit"] = data["reached_limit"]
                if "wall_ms" in data:
                    mapped["schema_wall_ms"] = data["wall_ms"]
                consume("request", mapped, current_req_id)
            continue

        # 5. Standalone session lines: family=..., task=..., mode=...
        kv_match = re.match(r"^(family|task|mode|request_id)=(.+)$", line)
        if kv_match:
            k, v = kv_match.groups()
            if k == "request_id":
                current_req_id = v.strip()
                result["requests"].setdefault(
                    current_req_id, {key: None for key in request_fields})
            else:
                consume("session", {k: v.strip()})
            continue

        fields = dict(re.findall(r"([A-Za-z_][A-Za-z0-9_-]*)=([^\s,]+)", line))
        lowered = line.lower()
        if "session" in lowered:
            consume("session", fields)
        if "request" in lowered:
            req_id = fields.get("id") or fields.get("request_id")
            if req_id is None:
                match = re.search(r"\brequest\s+([^\s:=]+)", line, re.IGNORECASE)
                req_id = match.group(1) if match else None
            if req_id:
                current_req_id = req_id
                consume("request", fields, req_id)
    return result


def concat_wav_parts(part_paths: list[Path], output_path: Path) -> None:
    if not part_paths:
        raise ValueError("at least one WAV part is required")
    output_path = Path(output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    staging = output_path.with_name(f"{output_path.stem}.staging{output_path.suffix}")
    try:
        params = None
        with staging.open("wb") as raw:
            pass
        with wave.open(str(staging), "wb") as target:
            for part in part_paths:
                with wave.open(str(part), "rb") as source:
                    current = (source.getnchannels(), source.getsampwidth(), source.getframerate())
                    if params is None:
                        params = current
                        target.setparams((current[0], current[1], current[2], 0, "NONE", "not compressed"))
                    elif current != params:
                        raise ValueError("WAV parts have mismatched channels, sample width, or rate")
                    target.writeframes(source.readframes(source.getnframes()))
        os.replace(staging, output_path)
    finally:
        staging.unlink(missing_ok=True)


def _write_sequence(path: Path, sequence: list[dict]) -> None:
    path.write_text(json.dumps(sequence, ensure_ascii=False, sort_keys=True, indent=1),
                    encoding="utf-8")


def _new_attempt_run_dir(staging: Path) -> Path:
    """A unique runner-owned directory for preserved attempt artifacts."""
    base = staging / "attempts"
    counter = 1
    while True:
        candidate = base / f"run_{counter:04d}"
        try:
            candidate.mkdir(parents=True, exist_ok=False)
            return candidate
        except FileExistsError:
            counter += 1


def _reference_evidence(entry: dict) -> tuple[take_lineage.ReferenceEvidence, ...]:
    raw = entry.get("multi_reference_cond")
    references = []
    if raw:
        for index, reference in enumerate(json.loads(raw)):
            path = Path(reference["audio_path"])
            if not path.is_file():
                raise FileNotFoundError(path)
            references.append(take_lineage.reference_evidence(
                index, reference.get("text", ""), path.read_bytes()))
    return tuple(references)


def _request_evidence(entry: dict) -> take_lineage.RequestEvidence:
    options = {key: value for key, value in entry.get("options", {}).items()
               if key != "multi_reference_cond"}
    return take_lineage.request_evidence(
        task=entry.get("task", ""), text=entry.get("text", ""), options=options,
        references=_reference_evidence(entry), serialized=entry)


def _part_position(entry: dict, req: Request) -> tuple[int, int]:
    match = re.search(r"\.part(\d+)\.", entry.get("output_path", ""))
    part = int(match.group(1)) if match else 1
    return max(1, part), max(1, len(req.chunks()))


def _preserve_artifact(source: Path, attempt_dir: Path, name: str, *,
                       move: bool) -> tuple[str | None, int | None, str | None]:
    """Hash before any cleanup, then keep the bytes at a unique owned path."""
    measured = take_lineage.artifact_evidence(source)
    if measured is None:
        return None, None, None
    attempt_dir.mkdir(parents=True, exist_ok=True)
    target = attempt_dir / name
    if move:
        os.replace(source, target)
    else:
        shutil.copyfile(source, target)
    return measured.sha256, measured.bytes, str(target)


def run_sequence(requests: list[Request], *, staging_dir: str | Path,
                 model_path: str | Path = DEFAULT_MODEL_PATH,
                 cli_path: str | Path = DEFAULT_CLI_PATH,
                 spec_path: str | Path = DEFAULT_SPEC_PATH,
                 runtime_dir: str | Path = DEFAULT_RUNTIME_DIR,
                 tmp_dir: str | Path = DEFAULT_TMP_DIR, backend: str = "cuda",
                 device: int = 0,
                 cpu_expert_layers: int = CPU_EXPERT_LAYERS_BF16_24GB,
                 context_length: int = 2048, disk_experts: bool = False,
                 expert_cache_size: int = 32, threads: int = 4, retries: int = 1,
                 timeout: int = 1800, check_model_hash: bool = False,
                 extra_request: dict | None = None,
                 extra_session: dict | None = None, ffmpeg: str = "ffmpeg",
                 runner=subprocess.run) -> dict:
    if not requests:
        raise ValueError("requests must not be empty")
    assets = verify_pinned_assets(model_path=model_path, cli_path=cli_path,
                                  spec_path=spec_path, runtime_dir=runtime_dir,
                                  check_model_hash=check_model_hash)
    staging = Path(staging_dir)
    staging.mkdir(parents=True, exist_ok=True)
    run_attempt_dir = _new_attempt_run_dir(staging)
    cache_dir = staging / "references"
    env = build_env(runtime_dir=runtime_dir, tmp_dir=tmp_dir)
    all_items = []
    session = {}
    last_command: list[str] = []
    task_groups = [(task, [req for req in requests
                           if ("clon" if req.references else "tts") == task])
                   for task in ("clon", "tts")]
    for group_index, (task, group) in enumerate(task_groups):
        if not group:
            continue
        sequence, item_map = build_cli_sequence(group, cache_dir, extra=extra_request,
                                                ffmpeg=ffmpeg, runner=runner)
        # The serialized request artifact is runner-owned and unique per run so
        # a later invocation can never overwrite failed-request evidence.
        sequence_path = run_attempt_dir / f"sequence_{group_index}.json"
        out_dir = staging / f"raw_{group_index}"
        out_dir.mkdir(parents=True, exist_ok=True)
        _write_sequence(sequence_path, sequence)
        command = build_command(cli_path, model_path, sequence_path, out_dir,
                                backend=backend, device=device, task=task,
                                cpu_expert_layers=cpu_expert_layers,
                                context_length=context_length, disk_experts=disk_experts,
                                expert_cache_size=expert_cache_size, threads=threads,
                                extra_session=extra_session)
        pending = list(range(len(item_map)))
        outputs = {}
        accepted_metrics = {}
        attempt_history = {req: [] for req in group}
        attempt_records = {req: [] for req in group}
        for attempt in range(retries + 1):
            if not pending:
                break
            if attempt:
                retry_requests = [item_map[index][2] for index in pending]
                # A failed chunk retries its complete request so the final
                # concatenation cannot mix chunks from different attempts.
                for req in retry_requests:
                    outputs.pop(req, None)
                    accepted_metrics.pop(req, None)
                    for event in attempt_history[req]:
                        if event["status"] == "accepted":
                            event["status"] = "superseded_by_retry"
                    for index, record in enumerate(attempt_records[req]):
                        if record.selected:
                            attempt_records[req][index] = dataclass_replace(
                                record, selected=False,
                                outcome="superseded_by_retry",
                                detail={**record.detail,
                                        "superseded_by_attempt": attempt})
                retry_sequence, retry_map = build_cli_sequence(
                    retry_requests, cache_dir, extra=extra_request, ffmpeg=ffmpeg,
                    runner=runner)
                # Bump explicitly chosen seeds for each retry while preserving other options.
                for entry in retry_sequence:
                    if "seed" in entry:
                        entry["seed"] += 1000 * attempt
                        entry["options"]["seed"] = entry["seed"]
                sequence_path = run_attempt_dir / f"sequence_{group_index}_retry{attempt}.json"
                _write_sequence(sequence_path, retry_sequence)
                item_map = retry_map
                sequence = retry_sequence
                pending = list(range(len(item_map)))
                command = build_command(cli_path, model_path, sequence_path, out_dir,
                                        backend=backend, device=device, task=task,
                                        cpu_expert_layers=cpu_expert_layers,
                                        context_length=context_length,
                                        disk_experts=disk_experts,
                                        expert_cache_size=expert_cache_size,
                                        threads=threads, extra_session=extra_session)
            entries_by_id = {entry["id"]: entry for entry in sequence}
            pending_evidence = {
                index: _request_evidence(entries_by_id[item_map[index][0]])
                for index in pending}
            pending_parts = {
                index: _part_position(entries_by_id[item_map[index][0]],
                                      item_map[index][2])
                for index in pending}
            attempt_dir = run_attempt_dir / f"attempt_{attempt}"
            # Reused request IDs and out_dir must never turn an earlier attempt's
            # leftover WAV into success when the CLI omits its current output.
            # Stale bytes are preserved as evidence instead of silently deleted.
            for index in pending:
                stale = out_dir / f"{item_map[index][0]}.wav"
                if stale.is_file():
                    _preserve_artifact(stale, attempt_dir / "stale",
                                       f"{item_map[index][0]}.wav", move=False)
                    stale.unlink()
            seeds = {entry["id"]: entry.get("seed") for entry in sequence}

            def record_process_failure(exc, *, reason: str,
                                       returncode: int | None = None,
                                       timeout_s: int | None = None,
                                       error: str | None = None):
                """Preserve pending bytes after a crashed invocation.

                A crashed batch yields no per-request completion evidence, so
                every pending record stays failed with completion unknown; a
                leftover WAV is hashed and moved to the owned attempt directory
                before the original exception is re-raised.
                """
                for index in pending:
                    req_id, _output_path, req = item_map[index]
                    produced_sha, produced_bytes, artifact = _preserve_artifact(
                        out_dir / f"{req_id}.wav", attempt_dir,
                        f"{req_id}.wav", move=True)
                    seed = seeds.get(req_id)
                    evidence = {"attempt": attempt, "request_id": req_id,
                                "seed": seed, "reached_limit": None,
                                "status": reason, "failure": reason,
                                "request_sha256": pending_evidence[index].identity_sha256,
                                "output_sha256": produced_sha,
                                "artifact": artifact, "stage_status": "failed"}
                    attempt_history[req].append(evidence)
                    part, part_count = pending_parts[index]
                    attempt_records[req].append(take_lineage.attempt_record(
                        component="drama3_adapter",
                        component_version=ADAPTER_VERSION, stage=RAW_STAGE,
                        status="failed", outcome=reason, attempt=attempt,
                        seed=seed, part=part, part_count=part_count,
                        request=pending_evidence[index],
                        output_sha256=produced_sha, output_bytes=produced_bytes,
                        artifact=artifact, selected=False, failure=reason,
                        options=entries_by_id[req_id].get("options"),
                        detail={"request_id": req_id, "reason": reason,
                                "completion": "unknown",
                                "returncode": returncode, "timeout_s": timeout_s,
                                "error": error,
                                "sequence_path": str(sequence_path)}))
                exc.attempt_history = {
                    req.line_id: entries for req, entries in attempt_history.items()}
                exc.attempt_records = {
                    req.line_id: [take_lineage.record_to_dict(record)
                                  for record in attempt_records[req]]
                    for req in group}
                exc.lineage_version = take_lineage.LINEAGE_VERSION
                return exc

            last_command = command
            try:
                completed = runner(command, env=env, capture_output=True, text=True,
                                   timeout=timeout)
            except subprocess.TimeoutExpired as exc:
                record_process_failure(
                    exc, reason="runner_timeout",
                    timeout_s=getattr(exc, "timeout", timeout))
                raise
            except subprocess.CalledProcessError as exc:
                record_process_failure(exc, reason="runner_nonzero_exit",
                                       returncode=exc.returncode)
                raise
            except OSError as exc:
                record_process_failure(exc, reason="runner_execution_error",
                                       error=str(exc)[:200])
                raise
            if getattr(completed, "returncode", 0) != 0:
                crashed = subprocess.CalledProcessError(
                    completed.returncode, command,
                    output=getattr(completed, "stdout", None),
                    stderr=getattr(completed, "stderr", None))
                record_process_failure(crashed, reason="runner_nonzero_exit",
                                       returncode=completed.returncode)
                raise crashed
            parsed = parse_cli_output(getattr(completed, "stdout", "") or "")
            session.update({key: value for key, value in parsed["session"].items()
                            if value is not None})
            failed = []
            for index in pending:
                req_id, output_path, req = item_map[index]
                generated = out_dir / f"{req_id}.wav"
                req_metrics = parsed["requests"].get(req_id, {})
                limit = req_metrics.get("reached_limit")
                evidence = {"attempt": attempt, "request_id": req_id,
                            "seed": seeds.get(req_id), "reached_limit": limit}
                produced_sha = produced_bytes = artifact = None
                # The pinned native runtime emits completion information per
                # chunk. A valid RIFF header does not establish a completed
                # sentence, and absent/malformed completion evidence is not PASS.
                if limit is not False:
                    evidence["status"] = ("generation_limit_reached" if limit is True
                                          else "generation_limit_unknown")
                    produced_sha, produced_bytes, artifact = _preserve_artifact(
                        generated, attempt_dir, f"{req_id}.wav", move=True)
                    failed.append(index)
                elif not generated.is_file():
                    evidence["status"] = "missing_wav"
                    failed.append(index)
                else:
                    part_target = staging / f"{req_id}.wav"
                    os.replace(generated, part_target)
                    try:
                        verify_wav_output(part_target)
                    except (ValueError, wave.Error, OSError):
                        produced_sha, produced_bytes, artifact = _preserve_artifact(
                            part_target, attempt_dir, f"{req_id}.wav", move=True)
                        evidence["status"] = "invalid_wav"
                        failed.append(index)
                    else:
                        produced_sha, produced_bytes, artifact = _preserve_artifact(
                            part_target, attempt_dir, f"{req_id}.wav", move=False)
                        evidence["status"] = "accepted"
                        outputs.setdefault(req, []).append((Path(output_path), part_target))
                        accepted_metrics.setdefault(req, []).append((req_id, req_metrics, attempt))
                attempt_history[req].append(evidence)
                request_record = pending_evidence[index]
                part, part_count = pending_parts[index]
                status = ("complete" if evidence["status"] == "accepted" else "failed")
                record = take_lineage.attempt_record(
                    component="drama3_adapter", component_version=ADAPTER_VERSION,
                    stage=RAW_STAGE, status=status, outcome=evidence["status"],
                    attempt=attempt, seed=evidence["seed"], part=part,
                    part_count=part_count, request=request_record,
                    output_sha256=produced_sha, output_bytes=produced_bytes,
                    artifact=artifact, selected=status == "complete",
                    failure=None if status == "complete" else evidence["status"],
                    options=entries_by_id[req_id].get("options"),
                    detail={"request_id": req_id, "reached_limit": limit,
                            "sequence_path": str(sequence_path)})
                attempt_records[req].append(record)
                evidence["request_sha256"] = request_record.identity_sha256
                evidence["output_sha256"] = produced_sha
                evidence["artifact"] = artifact
                evidence["stage_status"] = status
            pending = failed
        if pending:
            # Retain the attempts and actual seeds when a caller catches the
            # failure. The generation runner also records the final reason in
            # its existing per-line failed-batch evidence; it never encodes this
            # incomplete result, even for the audition-only path.
            last = [(item_map[index][2].line_id, attempt_history[item_map[index][2]][-1]["status"])
                    for index in pending]
            exc = ValueError("incomplete Drama 3 generation after retries: "
                             + ", ".join(f"{line_id}: {reason}" for line_id, reason in last))
            exc.attempt_history = {req.line_id: entries for req, entries in attempt_history.items()}
            exc.attempt_records = {
                req.line_id: [take_lineage.record_to_dict(record)
                              for record in attempt_records[req]]
                for req in group}
            exc.lineage_version = take_lineage.LINEAGE_VERSION
            raise exc
        for req in group:
            parts = outputs.get(req, [])
            if not parts:
                raise ValueError(f"no WAV outputs produced for request {req.line_id}")
            parts.sort(key=lambda item: (0 if item[0] == Path(req.output_path) else
                                        int(re.search(r"\.part(\d+)\.", str(item[0])).group(1))))
            target = Path(req.output_path)
            if len(parts) == 1:
                target.parent.mkdir(parents=True, exist_ok=True)
                os.replace(parts[0][1], target)
            else:
                concat_wav_parts([part_path for _, part_path in parts], target)
            audio_info = verify_wav_output(target)
            successful = accepted_metrics[req]
            primary_id, req_metrics, _ = successful[0]
            related_ids = [req_id for req_id, _, _ in successful]
            selected_records = [record for record in attempt_records[req]
                                if record.selected]
            if not selected_records:
                raise ValueError(f"no lineage-bound accepted attempt for {req.line_id}")
            input_identity = take_lineage.aggregate_request_identity(
                [record.request.identity_sha256 for record in selected_records])
            output_evidence = take_lineage.artifact_evidence(target)
            if output_evidence is None:
                raise ValueError(f"installed WAV disappeared before hashing: {target}")
            seeds_used = {record.seed for record in selected_records}
            raw_stage = take_lineage.stage_record(
                stage=RAW_STAGE, component="drama3_adapter",
                component_version=ADAPTER_VERSION, status="complete",
                options=selected_records[0].options,
                seed=next(iter(seeds_used)) if len(seeds_used) == 1 else None,
                input_sha256=input_identity, output_sha256=output_evidence.sha256,
                output_bytes=output_evidence.bytes, artifact=str(target),
                request_sha256=input_identity,
                detail={"request_ids": related_ids,
                        "parts": [record.part for record in selected_records],
                        "attempts": [record.attempt for record in selected_records],
                        "seeds": [record.seed for record in selected_records],
                        "model": assets.get("model_identity"),
                        "cli_sha256": assets.get("cli_sha256"),
                        "spec_sha256": assets.get("spec_sha256"),
                        "session": {"task": task, "backend": backend,
                                    "device": device,
                                    "cpu_expert_layers": cpu_expert_layers,
                                    "context_length": context_length,
                                    "disk_experts": disk_experts,
                                    "expert_cache_size": expert_cache_size,
                                    "threads": threads}})

            all_items.append({
                "line_id": req.line_id,
                "request_id": primary_id,
                "output_path": str(target),
                "wall_ms": req_metrics.get("wall_ms"),
                "audio_duration_ms": req_metrics.get("audio_duration_ms") or round(audio_info["duration_s"] * 1000.0, 3),
                "rtf": req_metrics.get("rtf"),
                "x_realtime": req_metrics.get("x_realtime"),
                "peak_rss_mb": req_metrics.get("peak_rss_mb"),
                "frames": req_metrics.get("frames"),
                "reached_limit": False,
                "wav_info": audio_info,
                "audio": audio_info,
                "requests": related_ids,
                "attempt": max(attempt for _, _, attempt in successful),
                "attempt_history": attempt_history[req],
                "attempt_records": [take_lineage.record_to_dict(record)
                                    for record in attempt_records[req]],
                "stages": [take_lineage.record_to_dict(raw_stage)],
            })
    return {"items": all_items, "session": session, "assets": assets,
            "command": last_command, "returncode": 0,
            "lineage_version": take_lineage.LINEAGE_VERSION}
