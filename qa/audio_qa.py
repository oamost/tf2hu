"""Automated audio quality checks, feedback recommendations, and corpus coverage."""

from __future__ import annotations

from array import array
import argparse
from dataclasses import dataclass
import json
import math
from pathlib import Path
import struct
import subprocess
import sys
import wave

from mapping.path_map import ROOT, build_path_map


@dataclass(frozen=True)
class QaThresholds:
    min_duration_s: float = 0.05
    min_duration_ratio: float = 0.30
    max_duration_ratio: float = 1.35
    review_duration_ratio: float = 1.15
    max_leading_silence_s: float = 0.30
    max_trailing_silence_s: float = 0.40
    silence_threshold_db: float = -45.0
    max_clipping_ratio: float = 0.005
    min_rms_dbfs: float = -38.0
    max_rms_dbfs: float = -6.0
    expected_sample_rate: int = 44100
    expected_channels: int = 1


def _pcm_stats(samples: array, sample_rate: int, threshold: QaThresholds,
               channels: int = 1) -> dict:
    count = len(samples)
    frames = count // channels if channels else 0
    duration = frames / sample_rate if sample_rate else 0.0
    silence_level = 10 ** (threshold.silence_threshold_db / 20.0) * 32767
    active = [i for i, value in enumerate(samples) if abs(value) > silence_level]
    if not count or not active:
        leading = trailing = duration
    else:
        leading = (active[0] // channels) / sample_rate
        trailing = (frames - 1 - active[-1] // channels) / sample_rate
    rms = math.sqrt(sum(value * value for value in samples) / count) if count else 0.0
    peak = max((abs(value) for value in samples), default=0)
    db = lambda value: 20 * math.log10(value / 32767) if value else float("-inf")
    return {
        "duration_s": duration, "sample_rate": sample_rate,
        "channels": threshold.expected_channels,
        "leading_silence_s": leading, "trailing_silence_s": trailing,
        "rms_dbfs": db(rms), "peak_dbfs": db(peak),
        "clipping_ratio": sum(abs(value) >= 32760 for value in samples) / count if count else 0.0,
        "dc_offset": abs(sum(samples) / count) / 32767 if count else 0.0,
    }


def inspect_audio_file(path: str | Path, *, target_seconds: float | None = None,
                       expected_container: str | None = None,
                       thresholds: QaThresholds = QaThresholds(),
                       ffmpeg: str = "ffmpeg", runner=subprocess.run) -> dict:
    """Read a file and produce reproducible PCM measurements without modifying it."""
    source = Path(path)
    result = {"path": str(source), "exists": source.is_file(), "readable": False,
              "silent": True, "container_ok": True, "container": source.suffix.lower().lstrip("."),
              "target_seconds": target_seconds}
    if not source.is_file():
        result["error"] = "missing file"
        return result
    try:
        if source.stat().st_size == 0:
            result["error"] = "empty file"
            return result
        if expected_container and result["container"] != expected_container.lower().lstrip("."):
            result["container_ok"] = False
        if source.suffix.lower() == ".wav":
            with wave.open(str(source), "rb") as handle:
                rate, channels, width, comptype = handle.getframerate(), handle.getnchannels(), handle.getsampwidth(), handle.getcomptype()
                raw = handle.readframes(handle.getnframes())
            if width != 2 or comptype != "NONE":
                raise wave.Error("WAV must contain uncompressed 16-bit PCM")
            samples = array("h")
            samples.frombytes(raw)
            if struct.pack("=H", 1) != struct.pack("<H", 1):
                samples.byteswap()
        else:
            decoded = runner([ffmpeg, "-v", "error", "-i", str(source), "-f", "wav",
                              "-acodec", "pcm_s16le", "-"], check=True, capture_output=True)
            with wave.open(__import__("io").BytesIO(decoded.stdout), "rb") as handle:
                rate, channels, width = handle.getframerate(), handle.getnchannels(), handle.getsampwidth()
                raw = handle.readframes(handle.getnframes())
            if width != 2:
                raise wave.Error("ffmpeg did not produce 16-bit PCM")
            samples = array("h")
            samples.frombytes(raw)
            if struct.pack("=H", 1) != struct.pack("<H", 1):
                samples.byteswap()
        if channels < 1 or len(samples) % channels:
            raise wave.Error("invalid channel/sample count")
        # Analyze all interleaved channel samples; channel count remains native metadata.
        result.update(_pcm_stats(samples, rate, thresholds, channels))
        result["channels"] = channels
        result["sample_rate_ok"] = rate == thresholds.expected_sample_rate
        result["channels_ok"] = channels == thresholds.expected_channels
        result["readable"] = True
        result["silent"] = not math.isfinite(result["rms_dbfs"])
        result["duration_ratio"] = (result["duration_s"] / target_seconds
                                    if target_seconds is not None and target_seconds > 0 else None)
    except (OSError, EOFError, wave.Error, ValueError, subprocess.SubprocessError) as error:
        result["error"] = str(error)
    return result


def score_take(metrics: dict, thresholds: QaThresholds = QaThresholds()) -> dict:
    score, failures, warnings = 100.0, [], []
    def fail(reason: str, deduction: float = 40.0) -> None:
        nonlocal score
        failures.append(reason)
        score -= deduction
    def warn(reason: str, deduction: float = 10.0) -> None:
        nonlocal score
        warnings.append(reason)
        score -= deduction

    if not metrics.get("exists", True): fail("missing file", 100)
    if not metrics.get("readable", True): fail("unreadable file", 100)
    if metrics.get("silent", False): fail("silent audio", 100)
    if not metrics.get("container_ok", True): fail("wrong container", 40)
    if not metrics.get("sample_rate_ok", True): fail("wrong sample rate", 40)
    if not metrics.get("channels_ok", True): fail("wrong channel count", 40)
    if metrics.get("duration_s", 0) < thresholds.min_duration_s: fail("duration below minimum", 50)
    if metrics.get("clipping_ratio", 0) > thresholds.max_clipping_ratio: fail("clipping ratio above maximum", 50)
    rms = metrics.get("rms_dbfs", float("-inf"))
    if rms < thresholds.min_rms_dbfs: fail("RMS below minimum", 40)
    elif rms > thresholds.max_rms_dbfs: fail("RMS above maximum", 40)
    ratio = metrics.get("duration_ratio")
    if ratio is not None and (ratio < thresholds.min_duration_ratio or ratio > thresholds.max_duration_ratio):
        fail("duration ratio outside limits", 50)
    elif ratio is not None and thresholds.review_duration_ratio < ratio <= thresholds.max_duration_ratio:
        warn("duration ratio over review threshold", 10)
    if metrics.get("leading_silence_s", 0) > thresholds.max_leading_silence_s:
        warn("leading silence exceeds maximum", 10)
    if metrics.get("trailing_silence_s", 0) > thresholds.max_trailing_silence_s:
        warn("trailing silence exceeds maximum", 10)
    verdict = "fail" if failures else "review" if warnings else "pass"
    return {"score": max(0.0, round(score, 2)), "verdict": verdict,
            "failures": failures, "warnings": warnings}


def recommend_adjustments(qa_result: dict, current_params: dict | None = None) -> dict:
    params = dict(current_params or {})
    verdict = qa_result.get("verdict")
    if verdict == "pass":
        return {"regenerate": False, "remaster_only": False, "params": params, "actions": []}
    metrics = qa_result.get("metrics", qa_result)
    reasons = " ".join(qa_result.get("failures", []) + qa_result.get("warnings", []))
    ratio = metrics.get("duration_ratio")
    severe_duration = ratio is not None and (ratio < 0.30 or ratio > 1.35)
    synthesis_defect = (metrics.get("silent") is True or "silent" in reasons
                        or severe_duration or "clipping" in reasons
                        or metrics.get("clipping_ratio", 0) > QaThresholds().max_clipping_ratio)
    if synthesis_defect:
        params["seed"] = (params.get("seed") if params.get("seed") is not None else 0) + 1000
        params["temperature"] = max(0.7, params.get("temperature", 1.0) - 0.1)
        actions = ["regenerate synthesis with a new seed and lower temperature"]
        if ratio is not None and ratio < 0.30:
            params["max_tokens"] = max(1, int(params.get("max_tokens", 0) * 1.25) or 256)
            actions.append("increase max_tokens to address truncation")
        return {"regenerate": True, "remaster_only": False, "params": params, "actions": actions}
    actions = []
    if metrics.get("leading_silence_s", 0) > QaThresholds().max_leading_silence_s or metrics.get("trailing_silence_s", 0) > QaThresholds().max_trailing_silence_s or "silence" in reasons:
        params["trim_silence"] = True
        actions.append("trim leading/trailing silence")
    rms = metrics.get("rms_dbfs")
    if rms is not None and math.isfinite(rms) and (rms < -38 or rms > -6 or "rms" in reasons):
        params["target_rms_dbfs"] = min(-6.0, max(-38.0, params.get("target_rms_dbfs", -18.0) + (-18.0 - rms) * 0.5))
        actions.append("adjust mastering target RMS")
    if ratio is not None and ratio > 1.15:
        params["atempo"] = min(1.25, max(1.0, ratio))
        actions.append("increase mastering tempo within the 1.25 limit")
    return {"regenerate": False, "remaster_only": bool(actions), "params": params, "actions": actions}


def verify_coverage(*, output_root: str | Path = ROOT / "output", verify_audio: bool = False) -> dict:
    entries = build_path_map(output_root=output_root)
    present = missing = carry_present = translate_present = wrong_extension = 0
    per_speaker: dict[str, dict[str, int]] = {}
    first_missing = []
    for entry in entries:
        speaker = per_speaker.setdefault(entry.speaker, {"expected": 0, "present": 0, "missing": 0})
        speaker["expected"] += 1
        path = Path(entry.output_path)
        if path.is_file():
            present += 1
            speaker["present"] += 1
            if entry.verdict == "carry": carry_present += 1
            else: translate_present += 1
            if verify_audio:
                metrics = inspect_audio_file(path, target_seconds=entry.seconds, expected_container=entry.container)
                if not metrics.get("container_ok", False): wrong_extension += 1
        else:
            missing += 1
            speaker["missing"] += 1
            if len(first_missing) < 10: first_missing.append(str(path))
            alternatives = list(path.parent.glob(path.stem + ".*")) if path.parent.is_dir() else []
            if alternatives: wrong_extension += 1
    return {"total_expected": 12728, "present": present, "missing": missing,
            "carry_expected": 722, "carry_present": carry_present,
            "translate_expected": 12006, "translate_present": translate_present,
            "wrong_extension": wrong_extension,
            "complete": present == 12728 and missing == 0 and wrong_extension == 0,
            "per_speaker": per_speaker, "first_missing": first_missing}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--coverage", action="store_true")
    parser.add_argument("--check-dir", type=Path)
    parser.add_argument("--limit", type=int)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    if args.coverage:
        result = verify_coverage()
    elif args.check_dir:
        paths = sorted(path for path in args.check_dir.rglob("*") if path.is_file())
        if args.limit is not None: paths = paths[:max(0, args.limit)]
        result = [{"metrics": metrics, **score_take(metrics)}
                  for metrics in (inspect_audio_file(path) for path in paths)]
    else:
        parser.error("choose --coverage or --check-dir")
    print(json.dumps(result, indent=2 if args.json else None, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
