"""TF2 voice-variant policy and deterministic MvM robot processing."""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
import math
import os
from pathlib import Path
import shutil
import subprocess

import numpy as np

from mapping.path_map import build_path_map


@dataclass(frozen=True)
class VariantSpec:
    variant: str
    profile_mode: str
    pitch_semitones: int
    ffmpeg_filter: str
    rationale: str


class VariantCensus(dict[str, int]):
    """Variant totals with the corresponding speaker/variant cross-tab."""

    def __init__(self, totals: dict[str, int],
                 by_speaker_variant: dict[tuple[str, str], int]) -> None:
        super().__init__(totals)
        self.by_speaker_variant = by_speaker_variant


SPEAKER_NORMAL_F0_HZ = {
    "scout": 299.065, "soldier": 256.0, "pyro": 363.683,
    "demoman": 310.68, "heavy": 310.68, "engineer": 260.163,
    "medic": 316.832, "sniper": 237.037, "spy": 238.819,
}

_ROBOT_FILTER = (
    "highpass=f=210,lowpass=f=4800,"
    "aecho=0.8:0.78:3|7:0.19|0.12,tremolo=f=31:d=0.13"
)
_PYRO_MASK_FILTER = (
    "highpass=f=150,lowpass=f=1650:width_type=o:width=1.1,"
    "equalizer=f=680:t=q:width=1.2:g=4,"
    "acompressor=threshold=0.16:ratio=2:attack=5:release=80,asoftclip=type=tanh"
)

# Exact root-relative soundscript waves adjudicated for T6.59.  The fifteen
# Announcer.MVM_* events and fourteen class ConceptMvMGiantCallout waves are
# ordinary speaker performances despite their MvM filenames; do not generalize
# this ownership exception to other MvM events or filename patterns.
_SOURCE_VERIFIED_ORDINARY_MVM_PATHS = frozenset({
    "announcer_mvm_eng_tele_activated01.mp3",
    "announcer_mvm_eng_tele_activated02.mp3",
    "announcer_mvm_eng_tele_activated03.mp3",
    "announcer_mvm_eng_tele_activated04.mp3",
    "announcer_mvm_eng_tele_activated05.mp3",
    "announcer_mvm_engbot_another01.mp3",
    "announcer_mvm_engbot_another02.mp3",
    "announcer_mvm_engbot_arrive01.mp3",
    "announcer_mvm_engbot_arrive02.mp3",
    "announcer_mvm_engbot_arrive03.mp3",
    "announcer_mvm_engbot_dead_notele01.mp3",
    "announcer_mvm_engbot_dead_notele02.mp3",
    "announcer_mvm_engbot_dead_notele03.mp3",
    "announcer_mvm_engbot_dead_tele01.mp3",
    "announcer_mvm_engbot_dead_tele02.mp3",
    "engineer_mvm_giant_robot01.mp3",
    "engineer_mvm_giant_robot02.mp3",
    "engineer_mvm_giant_robot03.mp3",
    "heavy_mvm_giant_robot01.mp3",
    "heavy_mvm_giant_robot02.mp3",
    "heavy_mvm_giant_robot03.mp3",
    "heavy_mvm_giant_robot04.mp3",
    "medic_mvm_giant_robot01.mp3",
    "medic_mvm_giant_robot02.mp3",
    "medic_mvm_giant_robot03.mp3",
    "soldier_mvm_giant_robot01.mp3",
    "soldier_mvm_giant_robot02.mp3",
    "soldier_mvm_giant_robot03.mp3",
    "soldier_mvm_giant_robot04.mp3",
})


def estimate_voiced_f0_hz(audio_path: str | Path) -> float | None:
    """Median voiced F0 via the benchmark's 16 kHz, 80-ms FFT/YIN tracker.

    Decode with ffmpeg (also accepts original MP3); lowpass at 900 Hz only
    inside the estimator to suppress robot carrier/echo before autocorrelation.
    """
    decoded = subprocess.run(
        ["ffmpeg", "-nostdin", "-v", "error", "-i", str(audio_path),
         "-ac", "1", "-ar", "16000", "-f", "f32le", "pipe:1"],
        check=True, capture_output=True,
    )
    samples = np.frombuffer(decoded.stdout, dtype="<f4")
    n, hop, sr = 1280, 320, 16000
    if len(samples) < n:
        return None
    frames = np.lib.stride_tricks.sliding_window_view(samples, n)[::hop].astype(np.float64)
    frames -= frames.mean(axis=1, keepdims=True)
    rms = np.sqrt(np.mean(frames ** 2, axis=1))
    frames = frames[rms > max(0.003, float(np.quantile(rms, .75)) * .14)]
    if len(frames) == 0:
        return None
    band = np.fft.rfftfreq(n, 1 / sr) < 900
    frames = np.fft.irfft(np.fft.rfft(frames, axis=1) * band[None, :], n=n, axis=1)
    frames *= np.hanning(n)
    fft = np.fft.rfft(frames, n=2*n, axis=1)
    ac = np.fft.irfft(fft * np.conj(fft), axis=1)[:, :n]
    energies = np.pad(np.cumsum(frames ** 2, axis=1), ((0, 0), (1, 0)))
    tau = np.arange(1, min(n-1, sr // 35)+1)
    diff = energies[:, n-tau] + energies[:, n, None] - energies[:, tau] - 2*ac[:, tau]
    diff = np.maximum(diff, 0)
    cmnd = diff * tau / np.maximum(np.cumsum(diff, axis=1), 1e-12)
    lo, hi = sr // 550, sr // 35
    center = cmnd[:, lo:hi-1]
    local = (center <= cmnd[:, lo-1:hi-2]) & (center <= cmnd[:, lo+1:hi])
    candidates = local & (center < .22)
    if np.count_nonzero(candidates.any(axis=1)) < max(5, len(frames)*.15):
        candidates = local & (center < .75)
    valid = candidates.any(axis=1)
    if np.count_nonzero(valid) < 8:
        return None
    row = np.flatnonzero(valid)
    idx = lo + np.argmax(candidates[valid], axis=1)
    y0, y1, y2 = cmnd[row, idx-2], cmnd[row, idx-1], cmnd[row, idx]
    shift = np.clip(.5*(y0-y2)/np.maximum(y0-2*y1+y2, 1e-8), -.5, .5)
    return round(float(np.median(sr/(idx + shift))), 3)


def _pitch_ratio(f0: float | None, speaker: str | None, variant: str) -> float:
    if variant not in ("mvm_normal", "mvm_giant"):
        raise ValueError(f"unknown MvM variant: {variant!r}")
    fallback, minimum, maximum = ((.44, .38, .65) if variant == "mvm_giant"
                                  else (.64, .45, .90))
    baseline = SPEAKER_NORMAL_F0_HZ.get(speaker.lower()) if speaker else None
    if f0 is None or baseline is None:
        return fallback
    return min(maximum, max(minimum, f0 / baseline))


def compute_mvm_pitch_ratio(english_audio_path: str | Path | None,
                            speaker: str | None = None, *,
                            variant: str = "mvm_normal") -> float:
    """Estimate target MvM/ordinary F0 ratio; fall back if unvoiced or unknown."""
    f0 = estimate_voiced_f0_hz(english_audio_path) if english_audio_path is not None else None
    return _pitch_ratio(f0, speaker, variant)


def build_mvm_ffmpeg_filter(pitch_ratio: float, *, giant: bool = False) -> str:
    """Pitch-shift without changing length; all atempo factors remain ffmpeg-safe."""
    if not math.isfinite(pitch_ratio) or not 0 < pitch_ratio <= 1:
        raise ValueError("pitch_ratio must be finite and between 0 and 1")
    tempo = 1 / pitch_ratio
    speeds = []
    while tempo > 2:
        speeds.append(2.)
        tempo /= 2
    speeds.append(tempo)
    # The giant profile differs in its lower per-line ratio, not the proven
    # metallic carrier; the same benchmark filter applies to both classes.
    return (f"aresample=44100,asetrate=44100*{pitch_ratio:.7f},aresample=44100,"
            + ",".join(f"atempo={speed:.7f}" for speed in speeds)
            + "," + _ROBOT_FILTER)


VARIANT_SPECS = {
    "base": VariantSpec(
        variant="base", profile_mode="same_profile", pitch_semitones=0,
        ffmpeg_filter="",
        rationale="Stock class, announcer, boss, and event voices are the reference "
                  "performances; no variant processing is warranted.",
    ),
    "compmode": VariantSpec(
        variant="compmode", profile_mode="same_profile", pitch_semitones=0,
        ffmpeg_filter="",
        rationale="Competitive Matchmaking callouts are the same dry human actors as "
                  "their base-class voices; preserve the same profile with zero robot DSP.",
    ),
    "mvm_normal": VariantSpec(
        variant="mvm_normal", profile_mode="robot_variant_dsp", pitch_semitones=-8,
        ffmpeg_filter=build_mvm_ffmpeg_filter(.6432),
        rationale="Median normal-robot pitch ratio 0.6432 when no English line is supplied; "
                  "per-line English F0 and metallic filtering are preferred.",
    ),
    "mvm_giant": VariantSpec(
        variant="mvm_giant", profile_mode="robot_variant_dsp", pitch_semitones=-14,
        ffmpeg_filter=build_mvm_ffmpeg_filter(.4421, giant=True),
        rationale="Median giant-robot pitch ratio 0.4421 when no English line is supplied; "
                  "clamp measured giant ratios separately and retain the metallic filter.",
    ),
    "pyro_mask": VariantSpec(
        variant="pyro_mask", profile_mode="masked_voice_dsp", pitch_semitones=0,
        ffmpeg_filter=_PYRO_MASK_FILTER,
        rationale="Pyro's non-MvM English voice is muffled through a gas mask; "
                  "lowpass and vocal-band resonance without altering pitch or timing.",
    ),
}


def classify_line_variant(rel_path: str | Path, *, speaker: str | None = None) -> str:
    """Classify a path relative to sound/vo, optionally using its mapped speaker."""
    normalized = str(rel_path).replace("\\", "/").strip("/").lower()
    parts = tuple(part for part in normalized.split("/") if part)

    if "compmode" in parts or normalized.startswith("cm_"):
        return "compmode"
    if normalized in _SOURCE_VERIFIED_ORDINARY_MVM_PATHS:
        return "base"
    if "_mvm_m_" in normalized or any(
            parts[index:index + 2] == ("mvm", "mght")
            for index in range(max(0, len(parts) - 1))):
        return "mvm_giant"
    if (speaker == "bot_worker" or "mvm" in parts or "_mvm_" in normalized):
        return "mvm_normal"
    return "base"


def resolve_line_dsp_variant(rel_path: str | Path, speaker: str | None = None) -> str:
    """Resolve non-robot Pyro to mask DSP without changing path classification."""
    structural = classify_line_variant(rel_path, speaker=speaker)
    if speaker and speaker.lower() == "pyro" and structural not in ("mvm_normal", "mvm_giant"):
        return "pyro_mask"
    return structural


def census_variants() -> VariantCensus:
    """Count every path-map entry by variant and by (speaker, variant)."""
    variants = tuple(VARIANT_SPECS)
    totals: Counter[str] = Counter({variant: 0 for variant in variants})
    pairs: Counter[tuple[str, str]] = Counter()
    for entry in build_path_map():
        variant = classify_line_variant(entry.rel_path, speaker=entry.speaker)
        totals[variant] += 1
        pairs[(entry.speaker, variant)] += 1
    return VariantCensus(dict(totals), dict(pairs))


def apply_variant_dsp(source_wav: str | Path, target_wav: str | Path,
                      variant: str, *, ffmpeg: str = "ffmpeg",
                      runner=subprocess.run,
                      english_reference_path: str | Path | None = None,
                      speaker: str | None = None,
                      sample_rate: int = 44100) -> Path | dict[str, Path | float | None]:
    """Copy dry audio or atomically render MvM/Pyro audio.

    Legacy calls return the target Path; reference-aware MvM calls return
    the Path and measured F0/ratio as a dictionary for ledger provenance.
    """
    if variant not in VARIANT_SPECS:
        raise ValueError(f"unknown voice variant: {variant!r}")
    source, target = Path(source_wav), Path(target_wav)
    if variant in ("base", "compmode"):
        target.parent.mkdir(parents=True, exist_ok=True)
        if source.resolve() != target.resolve():
            shutil.copyfile(source, target)
        return target

    english_f0_hz = None
    pitch_ratio = None
    filters = VARIANT_SPECS[variant].ffmpeg_filter
    if english_reference_path is not None and variant in ("mvm_normal", "mvm_giant"):
        english_f0_hz = estimate_voiced_f0_hz(english_reference_path)
        pitch_ratio = _pitch_ratio(english_f0_hz, speaker, variant)
        filters = build_mvm_ffmpeg_filter(pitch_ratio, giant=variant == "mvm_giant")
    target.parent.mkdir(parents=True, exist_ok=True)
    staged_target = target.with_name(f"{target.stem}.staging.wav")
    try:
        runner([
            ffmpeg, "-nostdin", "-y", "-i", str(source), "-af",
            filters, "-ar", str(sample_rate), "-ac", "1",
            "-c:a", "pcm_s16le", str(staged_target),
        ], check=True, capture_output=True)
        os.replace(staged_target, target)
    finally:
        staged_target.unlink(missing_ok=True)
    if english_reference_path is not None and variant in ("mvm_normal", "mvm_giant"):
        return {"output_path": target, "pitch_ratio": pitch_ratio,
                "english_f0_hz": english_f0_hz}
    return target


def apply_pyro_mask_dsp(input_wav: str | Path, output_wav: str | Path, *,
                        sample_rate: int = 44100) -> Path:
    """Apply the measured non-MvM Pyro gas-mask profile."""
    return apply_variant_dsp(input_wav, output_wav, "pyro_mask", sample_rate=sample_rate)
