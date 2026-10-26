"""TF2 voice-variant policy and deterministic MvM robot processing."""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
import os
from pathlib import Path
import shutil
import subprocess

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
        variant="mvm_normal", profile_mode="robot_variant_dsp", pitch_semitones=0,
        ffmpeg_filter="highpass=f=180,lowpass=f=7500,aecho=0.8:0.88:6:0.4",
        rationale="MvM normal paths and bot_worker identify standard robot material; retain "
                  "base-class pitch while applying consistent band-limiting and metallic echo.",
    ),
    "mvm_giant": VariantSpec(
        variant="mvm_giant", profile_mode="robot_variant_dsp", pitch_semitones=-2,
        ffmpeg_filter=(
            "asetrate=44100*0.890899,aresample=44100,atempo=1.122462,"
            "highpass=f=140,lowpass=f=6800,aecho=0.8:0.88:8:0.45"
        ),
        rationale="MvM giant paths are the distinct giant-robot variant; lower pitch by two "
                  "semitones and apply a deeper, more resonant metallic filter chain.",
    ),
}


def classify_line_variant(rel_path: str | Path, *, speaker: str | None = None) -> str:
    """Classify a path relative to sound/vo, optionally using its mapped speaker."""
    normalized = str(rel_path).replace("\\", "/").strip("/").lower()
    parts = tuple(part for part in normalized.split("/") if part)

    if "compmode" in parts or normalized.startswith("cm_"):
        return "compmode"
    if "_mvm_m_" in normalized or any(
            parts[index:index + 2] == ("mvm", "mght")
            for index in range(max(0, len(parts) - 1))):
        return "mvm_giant"
    if (speaker == "bot_worker" or "mvm" in parts or "_mvm_" in normalized):
        return "mvm_normal"
    return "base"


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
                      runner=subprocess.run) -> Path:
    """Copy base audio unchanged or render an MvM variant through ffmpeg atomically."""
    if variant not in VARIANT_SPECS:
        raise ValueError(f"unknown voice variant: {variant!r}")
    source, target = Path(source_wav), Path(target_wav)
    if variant in ("base", "compmode"):
        target.parent.mkdir(parents=True, exist_ok=True)
        if source.resolve() != target.resolve():
            shutil.copyfile(source, target)
        return target

    target.parent.mkdir(parents=True, exist_ok=True)
    staged_target = target.with_name(f"{target.stem}.staging.wav")
    try:
        runner([
            ffmpeg, "-y", "-i", str(source), "-af",
            VARIANT_SPECS[variant].ffmpeg_filter, "-ar", "44100", "-ac", "1",
            "-c:a", "pcm_s16le", str(staged_target),
        ], check=True, capture_output=True)
        os.replace(staged_target, target)
    finally:
        staged_target.unlink(missing_ok=True)
    return target
