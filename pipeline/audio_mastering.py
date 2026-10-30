"""Game-independent PCM timing, mastering, and package emission utilities."""

from __future__ import annotations

from array import array
from dataclasses import dataclass
import hashlib
import math
import os
from pathlib import Path, PurePosixPath
import shutil
import struct
import subprocess
import tempfile
import wave


@dataclass(frozen=True)
class TimingPolicy:
    silence_threshold_db: float = -45.0
    pad_silence_s: float = 0.03
    max_overrun_ratio: float = 1.10
    max_atempo: float = 1.25
    min_atempo: float = 0.90


@dataclass(frozen=True)
class MasteringPolicy:
    sample_rate: int = 44100
    channels: int = 1
    target_peak_dbfs: float = -1.0
    target_rms_dbfs: float = -18.0
    max_gain_db: float = 18.0
    mp3_quality: int = 2
    soft_clip: bool = True


@dataclass(frozen=True)
class EmitItem:
    source_path: Path
    overlay_rel_path: str


def trim_silence_pcm16(samples: list[int] | array, sample_rate: int, *,
                       threshold_db: float = -45.0, pad_s: float = 0.03,
                       preserve_intervals_s: tuple[tuple[float, float], ...] = ()) -> array:
    """Trim only outside active audio and explicitly protected time intervals.

    Intervals are half-open seconds in the original PCM; callers identify quiet
    speech, breaths or intentional edge beats rather than changing the gate.
    """
    data = array("h", samples)
    protected = []
    for start_s, end_s in preserve_intervals_s:
        if (not math.isfinite(start_s) or not math.isfinite(end_s)
                or start_s < 0 or end_s <= start_s or end_s * sample_rate > len(data)):
            raise ValueError("invalid trim preservation interval")
        protected.append((math.floor(start_s * sample_rate),
                          math.ceil(end_s * sample_rate)))
    if not data:
        return data
    threshold = 10 ** (threshold_db / 20.0) * 32767
    active = [i for i, value in enumerate(data) if abs(value) > threshold]
    if not active and not protected:
        return data[:1]
    pad = max(0, int(pad_s * sample_rate))
    start = max(0, active[0] - pad) if active else len(data)
    end = min(len(data), active[-1] + pad + 1) if active else 0
    if protected:
        start = min(start, *(left for left, _ in protected))
        end = max(end, *(right for _, right in protected))
    return data[start:end]


def compute_tempo_adjustment(current_seconds: float, target_seconds: float,
                             policy: TimingPolicy = TimingPolicy()) -> dict:
    if target_seconds <= 0 or current_seconds <= target_seconds * policy.max_overrun_ratio:
        return {"atempo": 1.0, "fitted_seconds": current_seconds,
                "overrun": False, "clamped": False}
    needed = current_seconds / target_seconds
    if needed <= policy.max_atempo:
        return {"atempo": round(needed, 4), "fitted_seconds": current_seconds / needed,
                "overrun": False, "clamped": False}
    return {"atempo": policy.max_atempo,
            "fitted_seconds": current_seconds / policy.max_atempo,
            "overrun": True, "clamped": True}


def _dbfs(amplitude: float) -> float:
    return 20.0 * math.log10(amplitude / 32767) if amplitude > 0 else float("-inf")


def measure_audio_loudness(audio_path: str | Path, *, tmp_dir: str | Path | None = None,
                           ffmpeg: str = "ffmpeg", runner=subprocess.run) -> dict:
    source = Path(audio_path)
    try:
        samples, sample_rate = _read_wav(source)
    except (wave.Error, EOFError):
        decode_dir = Path(tmp_dir) if tmp_dir else Path("bin/staging/audio_mastering")
        decode_dir.mkdir(parents=True, exist_ok=True)
        decoded = decode_dir / f"{next(tempfile._get_candidate_names())}.measure.wav"
        try:
            runner([ffmpeg, "-y", "-i", str(source), "-f", "wav", "-acodec", "pcm_s16le",
                    "-ac", "1", str(decoded)], check=True, capture_output=True)
            samples, sample_rate = _read_wav(decoded)
        finally:
            decoded.unlink(missing_ok=True)
    if not samples:
        return {"rms_dbfs": float("-inf"), "peak_dbfs": float("-inf"),
                "active_rms_dbfs": float("-inf")}
    mean = sum(samples) / len(samples)
    centered = [value - mean for value in samples]
    rms = math.sqrt(sum(value * value for value in centered) / len(centered))
    peak = max(abs(value) for value in centered)
    frame_size = max(1, round(0.02 * sample_rate))
    active = []
    threshold = 32767 * 10 ** (-45 / 20)
    for start in range(0, len(centered), frame_size):
        frame = centered[start:start + frame_size]
        frame_rms = math.sqrt(sum(value * value for value in frame) / len(frame))
        if frame_rms > threshold:
            active.extend(frame)
    active_rms = (math.sqrt(sum(value * value for value in active) / len(active))
                  if active else rms)
    return {"rms_dbfs": _dbfs(rms), "peak_dbfs": _dbfs(peak),
            "active_rms_dbfs": _dbfs(active_rms)}


def normalize_pcm16(samples: array,
                    policy: MasteringPolicy = MasteringPolicy()) -> tuple[array, dict]:
    data = array("h", samples)
    if not data:
        return data, {"gain_db": 0.0, "input_rms_dbfs": float("-inf"),
                      "output_rms_dbfs": float("-inf"), "output_peak_dbfs": float("-inf")}
    mean = sum(data) / len(data)
    centered = [value - mean for value in data]
    peak = max(abs(value) for value in centered)
    rms = math.sqrt(sum(value * value for value in centered) / len(centered))
    input_db = _dbfs(rms)
    peak_ceiling = 10 ** (policy.target_peak_dbfs / 20.0) * 32767
    wanted_gain = (10 ** (policy.target_rms_dbfs / 20.0) * 32767 / rms) if rms else 1.0
    gain_cap = min(wanted_gain, 10 ** (policy.max_gain_db / 20.0))
    linear_cap = peak_ceiling / peak if peak else float("inf")
    use_soft_clip = policy.soft_clip and gain_cap > linear_cap
    gain = gain_cap if use_soft_clip else min(gain_cap, linear_cap)
    transformed = [value * gain for value in centered]
    if use_soft_clip:
        knee = 0.7 * peak_ceiling
        span = max(1.0, peak_ceiling - knee)
        transformed = [math.copysign(
            abs(value) if abs(value) <= knee else knee + span * math.tanh((abs(value) - knee) / span),
            value) for value in transformed]
        transformed_peak = max((abs(value) for value in transformed), default=0.0)
        target_rms = 32767 * 10 ** (policy.target_rms_dbfs / 20.0)
        transformed_rms = math.sqrt(sum(value * value for value in transformed) / len(transformed))
        fine_trim = min(target_rms / transformed_rms if transformed_rms else 1.0,
                        peak_ceiling / transformed_peak if transformed_peak else 1.0)
        transformed = [value * fine_trim for value in transformed]
        gain *= fine_trim
    normalized = array("h", (max(-32768, min(32767, round(value))) for value in transformed))
    sample_ceiling = min(32767, math.floor(peak_ceiling))
    normalized = array("h", (max(-sample_ceiling, min(sample_ceiling, value)) for value in normalized))
    out_rms = math.sqrt(sum(value * value for value in normalized) / len(normalized))
    out_peak = max(abs(value) for value in normalized)
    return normalized, {"gain_db": 20 * math.log10(gain) if gain > 0 else float("-inf"),
                        "input_rms_dbfs": input_db, "output_rms_dbfs": _dbfs(out_rms),
                        "output_peak_dbfs": _dbfs(out_peak)}


def _read_wav(path: Path) -> tuple[array, int]:
    with wave.open(str(path), "rb") as handle:
        if handle.getsampwidth() != 2 or handle.getnchannels() != 1 or handle.getcomptype() != "NONE":
            raise wave.Error("requires decoding")
        raw = handle.readframes(handle.getnframes())
        data = array("h")
        data.frombytes(raw)
        if struct.pack("=H", 1) != struct.pack("<H", 1):
            data.byteswap()
        return data, handle.getframerate()


def _write_wav(path: Path, samples: array, sample_rate: int, channels: int = 1) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as handle:
        handle.setnchannels(channels)
        handle.setsampwidth(2)
        handle.setframerate(sample_rate)
        handle.writeframes(samples.tobytes())


def master_audio(source_wav: str | Path, target_path: str | Path, *,
                  reference_audio: str | Path | None = None,
                  target_seconds: float | None = None,
                  reject_unfittable: bool = False,
                  timing: TimingPolicy = TimingPolicy(),
                  mastering: MasteringPolicy = MasteringPolicy(),
                  preserve_intervals_s: tuple[tuple[float, float], ...] = (),
                  tmp_dir: str | Path | None = None, ffmpeg: str = "ffmpeg",
                 runner=subprocess.run) -> dict:
    source, target = Path(source_wav), Path(target_path)
    try:
        samples, sample_rate = _read_wav(source)
    except (wave.Error, EOFError):
        decode_dir = Path(tmp_dir) if tmp_dir else Path("bin/staging/audio_mastering")
        decode_dir.mkdir(parents=True, exist_ok=True)
        decoded = decode_dir / f"{next(tempfile._get_candidate_names())}.decoded.wav"
        try:
            runner([ffmpeg, "-y", "-i", str(source), "-f", "wav", "-acodec", "pcm_s16le",
                    "-ac", "1", str(decoded)], check=True, capture_output=True)
            samples, sample_rate = _read_wav(decoded)
        finally:
            decoded.unlink(missing_ok=True)
    reference_stats = None
    if reference_audio is not None and Path(reference_audio).is_file():
        reference_stats = measure_audio_loudness(reference_audio, tmp_dir=tmp_dir,
                                                 ffmpeg=ffmpeg, runner=runner)
        mastering = MasteringPolicy(
            sample_rate=mastering.sample_rate, channels=mastering.channels,
            target_rms_dbfs=max(-32.0, min(-8.0, reference_stats["rms_dbfs"])),
            target_peak_dbfs=max(-6.0, min(-0.2, reference_stats["peak_dbfs"])),
            max_gain_db=mastering.max_gain_db, mp3_quality=mastering.mp3_quality,
            soft_clip=mastering.soft_clip)
    trimmed = trim_silence_pcm16(samples, sample_rate,
                                  threshold_db=timing.silence_threshold_db,
                                  pad_s=timing.pad_silence_s,
                                  preserve_intervals_s=preserve_intervals_s)
    trimmed_seconds = len(trimmed) / sample_rate
    timing_result = compute_tempo_adjustment(
        trimmed_seconds, target_seconds if target_seconds is not None else 0, timing)
    # A clamped atempo leaves the take longer than the source slot. In production,
    # refuse that take *before* replacing an existing accepted output. Diagnostic
    # mastering can still request the historical clamped result for audition.
    if reject_unfittable and timing_result["overrun"]:
        raise ValueError(
            f"timing_review_required: {trimmed_seconds:.3f}s take cannot fit "
            f"{target_seconds:.3f}s slot within atempo <= {timing.max_atempo:g}"
        )
    mastered, stats = normalize_pcm16(trimmed, mastering)
    target.parent.mkdir(parents=True, exist_ok=True)
    stage_dir = Path(tmp_dir) if tmp_dir else Path("bin/staging/audio_mastering")
    stage_dir.mkdir(parents=True, exist_ok=True)
    normalized = stage_dir / f"{next(tempfile._get_candidate_names())}.wav"
    staged_target = target.with_name(f"{target.stem}.staging{target.suffix}")
    try:
        _write_wav(normalized, mastered, sample_rate)
        container = target.suffix.lower().lstrip(".")
        needs_ffmpeg = (timing_result["atempo"] != 1.0 or container == "mp3"
                        or sample_rate != mastering.sample_rate)
        if needs_ffmpeg:
            command = [ffmpeg, "-y", "-i", str(normalized)]
            filters = []
            if timing_result["atempo"] != 1.0:
                filters.append(f"atempo={timing_result['atempo']}")
            if filters:
                command.extend(["-af", ",".join(filters)])
            command.extend(["-ar", str(mastering.sample_rate), "-ac", str(mastering.channels)])
            if container == "mp3":
                command.extend(["-c:a", "libmp3lame", "-q:a", str(mastering.mp3_quality)])
            else:
                command.extend(["-c:a", "pcm_s16le"])
            command.append(str(staged_target))
            runner(command, check=True, capture_output=True)
        else:
            _write_wav(staged_target, mastered, sample_rate, mastering.channels)
        os.replace(staged_target, target)
    finally:
        normalized.unlink(missing_ok=True)
        staged_target.unlink(missing_ok=True)
    final_seconds = (timing_result["fitted_seconds"] if timing_result["atempo"] != 1.0
                     else trimmed_seconds)
    if reference_stats is not None:
        stats["reference_rms_dbfs"] = reference_stats["rms_dbfs"]
        stats["reference_peak_dbfs"] = reference_stats["peak_dbfs"]
    final_bytes = target.read_bytes()
    return {"target_path": str(target), "container": container,
            "trimmed_seconds": trimmed_seconds, "final_seconds": final_seconds,
            "timing": timing_result, "mastering": stats,
            "sha256": hashlib.sha256(final_bytes).hexdigest(),
            "pre_master": {"sha256": hashlib.sha256(source.read_bytes()).hexdigest(),
                           "bytes": source.stat().st_size},
            "post_master": {"sha256": hashlib.sha256(final_bytes).hexdigest(),
                            "bytes": len(final_bytes)},
            "options": {
                "mastering": {
                    "sample_rate": mastering.sample_rate,
                    "channels": mastering.channels,
                    "target_rms_dbfs": mastering.target_rms_dbfs,
                    "target_peak_dbfs": mastering.target_peak_dbfs,
                    "max_gain_db": mastering.max_gain_db,
                    "mp3_quality": mastering.mp3_quality,
                    "soft_clip": mastering.soft_clip},
                "timing": {
                    "silence_threshold_db": timing.silence_threshold_db,
                    "pad_silence_s": timing.pad_silence_s,
                    "max_atempo": timing.max_atempo,
                    "atempo": timing_result["atempo"]}}}


def _safe_overlay_path(relative: str) -> Path:
    pure = PurePosixPath(relative)
    if not relative or pure.is_absolute() or ".." in pure.parts or "\\" in relative:
        raise ValueError(f"invalid overlay path: {relative!r}")
    return Path(*pure.parts)


def validate_overlay_targets(items: list[EmitItem], root: str | Path) -> list[tuple[EmitItem, Path]]:
    root = Path(root)
    resolved_root = root.resolve()
    targets = []
    for item in items:
        relative = _safe_overlay_path(item.overlay_rel_path)
        target = root / relative
        resolved_target = target.resolve()
        if resolved_target == resolved_root or not resolved_target.is_relative_to(resolved_root):
            raise ValueError(f"overlay target escapes output root: {item.overlay_rel_path!r}")
        targets.append((item, target))
    return targets


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def emit_overlay(items: list[EmitItem], overlay_root: str | Path) -> dict:
    root = Path(overlay_root)
    wrote = kept = 0
    manifest = hashlib.sha256()
    targets = validate_overlay_targets(items, root)
    for item, target in targets:
        source = Path(item.source_path)
        source_digest, size = _sha256(source), source.stat().st_size
        manifest.update(f"{item.overlay_rel_path}\0{size}\0{source_digest}\n".encode())
        if target.is_file() and target.stat().st_size == size and _sha256(target) == source_digest:
            kept += 1
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        staged = target.with_name(f"{target.stem}.staging{target.suffix}")
        try:
            shutil.copyfile(source, staged)
            os.replace(staged, target)
        finally:
            staged.unlink(missing_ok=True)
        wrote += 1
    return {"total": len(items), "wrote": wrote, "kept": kept,
            "manifest_sha256": manifest.hexdigest()}


def verify_overlay(items: list[EmitItem], overlay_root: str | Path) -> list[str]:
    root = Path(overlay_root)
    problems = []
    for item in items:
        try:
            target = root / _safe_overlay_path(item.overlay_rel_path)
        except ValueError as error:
            problems.append(str(error))
            continue
        source = Path(item.source_path)
        if not target.is_file():
            problems.append(f"missing overlay file: {item.overlay_rel_path}")
        elif target.stat().st_size != source.stat().st_size or _sha256(target) != _sha256(source):
            problems.append(f"overlay differs from source: {item.overlay_rel_path}")
    return problems
