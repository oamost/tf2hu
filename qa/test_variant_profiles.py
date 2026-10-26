from __future__ import annotations

import math
import struct
import tempfile
import unittest
import wave
from pathlib import Path

from mapping.variant_profiles import (
    VARIANT_SPECS,
    apply_variant_dsp,
    census_variants,
    classify_line_variant,
)
from mapping.path_map import ROOT


class VariantProfilesTests(unittest.TestCase):
    def test_classifies_canonical_path_and_speaker_variants(self) -> None:
        self.assertEqual(classify_line_variant("mvm/mght/scout/attack1.mp3"), "mvm_giant")
        self.assertEqual(classify_line_variant("scout_mvm_m_attack.mp3"), "mvm_giant")
        self.assertEqual(classify_line_variant("mvm/norm/scout/attack1.mp3"), "mvm_normal")
        self.assertEqual(classify_line_variant("soldier_mvm_attack.mp3"), "mvm_normal")
        self.assertEqual(classify_line_variant("compmode/cm_scout_ready.mp3"), "compmode")
        self.assertEqual(classify_line_variant("cm_scout_ready.mp3"), "compmode")
        self.assertEqual(classify_line_variant("bot_worker/attack.mp3", speaker="bot_worker"),
                         "mvm_normal")
        self.assertEqual(classify_line_variant("scout/attack.mp3"), "base")

    def test_census_accounts_for_catalogue_and_speaker_variant_pairs(self) -> None:
        counts = census_variants()
        self.assertEqual(sum(counts.values()), 12728)
        self.assertEqual(counts["compmode"], 926)
        self.assertGreaterEqual(counts["mvm_normal"] + counts["mvm_giant"], 4041)
        pairs = counts.by_speaker_variant
        self.assertEqual(sum(pairs.values()), 12728)
        self.assertGreater(pairs[("bot_worker", "mvm_normal")], 0)

    def test_compmode_uses_base_profile_without_robot_dsp(self) -> None:
        spec = VARIANT_SPECS["compmode"]
        self.assertEqual(spec.profile_mode, "same_profile")
        self.assertEqual(spec.ffmpeg_filter, "")
        self.assertEqual(spec.pitch_semitones, 0)

    def test_mvm_profiles_use_robot_dsp_and_giant_pitch_shift(self) -> None:
        for variant in ("mvm_normal", "mvm_giant"):
            self.assertEqual(VARIANT_SPECS[variant].profile_mode, "robot_variant_dsp")
            self.assertTrue(VARIANT_SPECS[variant].ffmpeg_filter)
        self.assertEqual(VARIANT_SPECS["mvm_giant"].pitch_semitones, -2)

    def test_mvm_dsp_outputs_valid_non_silent_mono_44100_wav(self) -> None:
        staging = ROOT / "bin/staging"
        with tempfile.TemporaryDirectory(dir=staging) as temporary:
            directory = Path(temporary)
            source = directory / "source.wav"
            samples = [int(7000 * math.sin(2 * math.pi * 440 * i / 44100))
                       for i in range(44100 // 2)]
            with wave.open(str(source), "wb") as handle:
                handle.setnchannels(1)
                handle.setsampwidth(2)
                handle.setframerate(44100)
                handle.writeframes(struct.pack(f"<{len(samples)}h", *samples))

            for variant in ("mvm_normal", "mvm_giant"):
                target = directory / f"{variant}.wav"
                result = apply_variant_dsp(source, target, variant)
                self.assertEqual(result, target)
                with wave.open(str(target), "rb") as handle:
                    self.assertEqual(handle.getnchannels(), 1)
                    self.assertEqual(handle.getframerate(), 44100)
                    self.assertEqual(handle.getsampwidth(), 2)
                    output = handle.readframes(handle.getnframes())
                self.assertTrue(any(output), f"{variant} output is silent")

    def test_base_and_compmode_copy_audio_without_alteration(self) -> None:
        with tempfile.TemporaryDirectory(dir=ROOT / "bin/staging") as temporary:
            directory = Path(temporary)
            source = directory / "source.wav"
            original = b"unchanged source bytes"
            source.write_bytes(original)
            for variant in ("base", "compmode"):
                target = directory / f"{variant}.wav"
                self.assertEqual(apply_variant_dsp(source, target, variant), target)
                self.assertEqual(target.read_bytes(), original)


if __name__ == "__main__":
    unittest.main()
