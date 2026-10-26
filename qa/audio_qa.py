"""Automated audio quality checks, feedback recommendations, and corpus coverage."""

from __future__ import annotations

from array import array
import argparse
from dataclasses import dataclass
from difflib import SequenceMatcher
import json
import math
from pathlib import Path
import re
import statistics
import struct
import subprocess
import sys
from typing import Callable
import unicodedata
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
    max_rms_delta_db: float = 2.0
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
    rms_db = db(rms)
    return {
        "duration_s": duration, "sample_rate": sample_rate,
        "channels": threshold.expected_channels,
        "leading_silence_s": leading, "trailing_silence_s": trailing,
        "rms_dbfs": rms_db, "approx_lufs": round(rms_db - 0.691, 2) if math.isfinite(rms_db) else float("-inf"),
        "peak_dbfs": db(peak),
        "clipping_ratio": sum(abs(value) >= 32760 for value in samples) / count if count else 0.0,
        "dc_offset": abs(sum(samples) / count) / 32767 if count else 0.0,
    }


def inspect_audio_file(path: str | Path, *, target_seconds: float | None = None,
                       expected_container: str | None = None,
                       thresholds: QaThresholds = QaThresholds(),
                       ffmpeg: str = "ffmpeg", runner=subprocess.run,
                       reference_audio_path: str | Path | None = None) -> dict:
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
    if reference_audio_path is not None and Path(reference_audio_path).is_file():
        ref_metrics = inspect_audio_file(reference_audio_path, ffmpeg=ffmpeg, runner=runner)
        result["reference_rms_dbfs"] = ref_metrics.get("rms_dbfs")
        if result.get("rms_dbfs") is not None and ref_metrics.get("rms_dbfs") is not None:
            result["rms_delta_db"] = abs(result["rms_dbfs"] - ref_metrics["rms_dbfs"])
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
    if (metrics.get("rms_delta_db") is not None
            and metrics["rms_delta_db"] > thresholds.max_rms_delta_db):
        warn("RMS delta from original reference exceeds maximum", 10)
    verdict = "fail" if failures else "review" if warnings else "pass"
    return {"score": max(0.0, round(score, 2)), "verdict": verdict,
            "failures": failures, "warnings": warnings}


def normalize_hu_for_asr(text: str) -> str:
    text = re.sub(r"<[^>]*>|\[[^\]]*\]", " ", text).lower()
    cleaned = "".join(" " if unicodedata.category(char).startswith("P") else char
                     for char in text)
    return " ".join(cleaned.split())


def token_similarity(expected_hu: str, transcribed_hu: str) -> float:
    expected = normalize_hu_for_asr(expected_hu)
    transcribed = normalize_hu_for_asr(transcribed_hu)
    if not expected and not transcribed:
        return 1.0
    return SequenceMatcher(None, expected, transcribed).ratio()


HUNGARIAN_ASR_TRANSCRIBER: Callable[[Path], str] | None = None


def asr_backcheck(audio_path: str | Path, expected_hungarian: str, *,
                  transcriber: Callable[[Path], str] | None = None,
                  min_similarity: float = 0.65) -> dict:
    active_transcriber = transcriber if transcriber is not None else HUNGARIAN_ASR_TRANSCRIBER
    if not callable(active_transcriber):
        raise RuntimeError("no Hungarian ASR transcriber configured")
    norm_expected = normalize_hu_for_asr(expected_hungarian)
    transcript = active_transcriber(Path(audio_path))
    norm_transcript = normalize_hu_for_asr(transcript)
    similarity = token_similarity(expected_hungarian, transcript)
    return {"audio_path": str(audio_path), "expected": norm_expected,
            "transcript": norm_transcript, "similarity": round(similarity, 4),
            "passed": similarity >= min_similarity}


def _spectral_envelope(path: str | Path, *, runner=subprocess.run) -> list[float]:
    source = Path(path)
    if source.suffix.lower() == ".wav":
        with wave.open(str(source), "rb") as handle:
            rate, channels, width = handle.getframerate(), handle.getnchannels(), handle.getsampwidth()
            raw = handle.readframes(handle.getnframes())
    else:
        decoded = runner(["ffmpeg", "-v", "error", "-i", str(source), "-f", "wav",
                          "-acodec", "pcm_s16le", "-"], check=True, capture_output=True)
        with wave.open(__import__("io").BytesIO(decoded.stdout), "rb") as handle:
            rate, channels, width = handle.getframerate(), handle.getnchannels(), handle.getsampwidth()
            raw = handle.readframes(handle.getnframes())
    if width != 2 or channels < 1:
        raise wave.Error("spectral analysis requires 16-bit PCM")
    samples = array("h")
    samples.frombytes(raw)
    if struct.pack("=H", 1) != struct.pack("<H", 1):
        samples.byteswap()
    mono = [sum(samples[index:index + channels]) / channels
            for index in range(0, len(samples) - channels + 1, channels)]
    if not mono:
        return [0.0] * 8
    # Eight logarithmic frequency bands; scan a few Goertzel bins per band.
    edges = [40, 250, 500, 1000, 2000, 4000, 6000, 9000, min(18000, rate / 2)]
    band_energy = []
    count = len(mono)
    for low, high in zip(edges, edges[1:]):
        high = min(high, rate / 2 - 1)
        frequencies = [low + (high - low) * step / 4 for step in range(5)]
        energies = []
        for frequency in frequencies:
            if frequency <= 0 or frequency >= rate / 2:
                continue
            coefficient = 2 * math.cos(2 * math.pi * frequency / rate)
            previous = previous2 = 0.0
            for sample in mono:
                current = sample + coefficient * previous - previous2
                previous2, previous = previous, current
            energies.append(max(0.0, previous * previous + previous2 * previous2
                                - coefficient * previous * previous2))
        band_energy.append(max(energies, default=0.0) / (count * count))
    total = sum(band_energy)
    if total <= 0:
        return [0.0] * 8
    return [math.log10(energy / total + 1e-12) for energy in band_energy]


def check_speaker_continuity(wav_paths: list[str | Path], *,
                             max_rms_spread_db: float = 6.0,
                             min_spectral_cosine: float = 0.92,
                             runner=subprocess.run) -> dict:
    metrics = [inspect_audio_file(path, runner=runner) for path in wav_paths]
    vectors = [_spectral_envelope(path, runner=runner) for path in wav_paths]
    if vectors:
        linear_vectors = [[10 ** value for value in vector] for vector in vectors]
        centroid = [sum(vector[index] for vector in linear_vectors) / len(linear_vectors)
                    for index in range(8)]
        centroid_norm = math.sqrt(sum(value * value for value in centroid))
        cosines = []
        for vector in linear_vectors:
            norm = math.sqrt(sum(value * value for value in vector))
            cosine = (sum(left * right for left, right in zip(vector, centroid)) /
                      (norm * centroid_norm)) if norm and centroid_norm else 1.0
            cosines.append(cosine)
    else:
        cosines = []
    rms_values = [metric["rms_dbfs"] for metric in metrics
                  if isinstance(metric.get("rms_dbfs"), (int, float))]
    rms_std_db = statistics.pstdev(rms_values) if len(rms_values) > 1 else 0.0
    outliers = [{"path": str(path), "spectral_cosine": round(cosine, 4)}
                for path, cosine in zip(wav_paths, cosines)
                if cosine < min_spectral_cosine]
    return {"clip_count": len(wav_paths),
            "mean_spectral_cosine": round(statistics.mean(cosines), 4) if cosines else 1.0,
            "min_spectral_cosine": round(min(cosines), 4) if cosines else 1.0,
            "rms_std_db": round(rms_std_db, 4), "outliers": outliers,
            "passed": len(outliers) == 0 and rms_std_db <= max_rms_spread_db}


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
    present = missing = carry_present = translate_present = wrong_extension = dropped_present = 0
    per_speaker: dict[str, dict[str, int]] = {}
    first_missing = []
    for entry in entries:
        if entry.verdict == "drop":
            dropped_present += Path(entry.output_path).is_file()
            continue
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
    dropped_expected = sum(entry.verdict == "drop" for entry in entries)
    translate_expected = sum(entry.verdict == "translate" for entry in entries)
    carry_expected = sum(entry.verdict == "carry" for entry in entries)
    total_expected = translate_expected + carry_expected
    return {"total_expected": total_expected, "present": present, "missing": missing,
             "carry_expected": carry_expected, "carry_present": carry_present,
             "dropped_expected": dropped_expected, "dropped_present": dropped_present,
             "translate_expected": translate_expected, "translate_present": translate_present,
             "wrong_extension": wrong_extension,
             "complete": present == total_expected and missing == 0 and wrong_extension == 0
                         and dropped_present == 0,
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
