from __future__ import annotations

import math
import struct
import tempfile
import unittest
import wave
from collections import Counter
from pathlib import Path

import numpy as np

from mapping.variant_profiles import (
    SPEAKER_NORMAL_F0_HZ,
    VARIANT_SPECS,
    apply_variant_dsp,
    build_mvm_ffmpeg_filter,
    census_variants,
    classify_line_variant,
    compute_mvm_pitch_ratio,
    estimate_voiced_f0_hz,
    resolve_line_dsp_variant,
)
from mapping.path_map import ROOT, build_path_map, by_line_id


class VariantProfilesTests(unittest.TestCase):
    @staticmethod
    def _write_wave(path: Path, hz: float, *, upper_harmonic: float = 0) -> None:
        rate = 44100
        t = np.arange(rate, dtype=np.float64) / rate
        signal = 0.35 * np.sin(2 * np.pi * hz * t)
        signal += upper_harmonic * np.sin(2 * np.pi * 3000 * t)
        samples = np.asarray(np.clip(signal, -1, 1) * 32767, dtype='<i2')
        with wave.open(str(path), 'wb') as handle:
            handle.setnchannels(1)
            handle.setsampwidth(2)
            handle.setframerate(rate)
            handle.writeframes(samples.tobytes())

    @staticmethod
    def _high_low_ratio(path: Path) -> float:
        with wave.open(str(path), 'rb') as handle:
            samples = np.frombuffer(handle.readframes(handle.getnframes()), dtype='<i2').astype(float)
            sr = handle.getframerate()
        power = abs(np.fft.rfft(samples * np.hanning(len(samples)))) ** 2
        freqs = np.fft.rfftfreq(len(samples), 1 / sr)
        return float(power[(freqs >= 1500) & (freqs <= 7600)].sum() /
                     power[(freqs >= 100) & (freqs < 1500)].sum())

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

    def test_source_verified_mvm_callouts_keep_the_ordinary_speaker_profile(self) -> None:
        # Exact game soundscript waves: 15 Announcer.MVM_* waves plus the 14
        # class giant-callout waves (ConceptMvMGiantCallout).  Their files are
        # spoken by the named ordinary class/Administrator voice, not robots.
        expected_ids = {
            *(f"ADMIN-{number:04d}" for number in range(197, 212)),
            *(f"ENGIN-{number:04d}" for number in range(344, 347)),
            *(f"HEAVY-{number:04d}" for number in range(361, 365)),
            *(f"MEDIC-{number:04d}" for number in range(189, 192)),
            *(f"SOLDI-{number:04d}" for number in range(961, 965)),
        }
        entries = by_line_id()
        self.assertEqual(len(expected_ids), 29)
        self.assertTrue(expected_ids <= entries.keys())
        for line_id in expected_ids:
            entry = entries[line_id]
            self.assertEqual(classify_line_variant(entry.rel_path, speaker=entry.speaker), "base",
                             line_id)

        # Fixed active-census totals detect any unreviewed routing changes.
        active = [entry for entry in build_path_map() if entry.verdict == "translate"]
        self.assertEqual(len(active), 11933)
        counts = Counter(classify_line_variant(entry.rel_path, speaker=entry.speaker)
                         for entry in active)
        self.assertEqual(counts, {"base": 6897, "mvm_normal": 2816,
                                  "mvm_giant": 1294, "compmode": 926})

        controls = {
            "ADMIN-0212": "mvm_normal", "ADMIN-0217": "mvm_normal",
            "MEDIC-0129": "mvm_normal", "MEDIC-0196": "mvm_normal",
            "SNIPE-0920": "mvm_normal",
        }
        for line_id, variant in controls.items():
            entry = entries[line_id]
            self.assertEqual(classify_line_variant(entry.rel_path, speaker=entry.speaker), variant,
                             line_id)
        self.assertEqual(classify_line_variant("mvm/norm/engineer_mvm_robot01.mp3", speaker="engineer"),
                         "mvm_normal")
        self.assertEqual(classify_line_variant("mvm/mght/scout_mvm_giant_robot01.mp3", speaker="scout"),
                         "mvm_giant")
        self.assertEqual(resolve_line_dsp_variant("pyro/taunt.mp3", speaker="pyro"), "pyro_mask")
        self.assertEqual(classify_line_variant("bot_worker/attack.mp3", speaker="bot_worker"),
                         "mvm_normal")
        self.assertEqual(classify_line_variant("compmode/cm_scout_ready.mp3", speaker="scout"),
                         "compmode")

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
        self.assertLess(VARIANT_SPECS["mvm_normal"].pitch_semitones, -6)
        self.assertLess(VARIANT_SPECS["mvm_giant"].pitch_semitones, -12)

    def test_f0_tracker_and_mvm_ratio_track_pitch_and_clamp(self) -> None:
        with tempfile.TemporaryDirectory(dir=ROOT / 'thirdparty/tmp') as temp:
            directory = Path(temp)
            for hz in (60, 150, 300):
                self._write_wave(directory / f'{hz}.wav', hz)
                self.assertAlmostEqual(estimate_voiced_f0_hz(directory / f'{hz}.wav'), hz, delta=6)
            self.assertAlmostEqual(SPEAKER_NORMAL_F0_HZ['scout'], 299.065, delta=.001)
            self.assertAlmostEqual(compute_mvm_pitch_ratio(directory / '150.wav', 'scout'), .502, delta=.02)
            self.assertEqual(compute_mvm_pitch_ratio(directory / '60.wav', 'scout'), .45)
            self.assertEqual(compute_mvm_pitch_ratio(directory / '300.wav', 'scout', variant='mvm_giant'), .65)
            self.assertEqual(compute_mvm_pitch_ratio(directory / '60.wav', 'scout', variant='mvm_giant'), .38)
            self.assertEqual(compute_mvm_pitch_ratio(None, 'scout'), .64)
            self.assertEqual(compute_mvm_pitch_ratio(None, 'scout', variant='mvm_giant'), .44)

    def test_f0_tracker_rejects_unvoiced_input(self) -> None:
        with tempfile.TemporaryDirectory(dir=ROOT / 'thirdparty/tmp') as temp:
            silent = Path(temp) / 'silence.wav'
            self._write_wave(silent, 150)
            with wave.open(str(silent), 'wb') as handle:
                handle.setnchannels(1)
                handle.setsampwidth(2)
                handle.setframerate(44100)
                handle.writeframes(bytes(44100 * 2))
            self.assertIsNone(estimate_voiced_f0_hz(silent))
            self.assertEqual(compute_mvm_pitch_ratio(silent, 'scout'), .64)

    def test_giant_filter_chains_valid_atempo_and_preserves_duration(self) -> None:
        filter_chain = build_mvm_ffmpeg_filter(.44, giant=True)
        tempos = [float(part.split('=')[1]) for part in filter_chain.split(',')
                  if part.startswith('atempo=')]
        self.assertGreater(len(tempos), 1)
        self.assertTrue(all(.5 <= part <= 2 for part in tempos))
        self.assertAlmostEqual(math.prod(tempos), 1 / .44, delta=.00001)
        self.assertIn('aecho=', filter_chain)
        with tempfile.TemporaryDirectory(dir=ROOT / 'thirdparty/tmp') as temp:
            directory = Path(temp)
            source, target = directory / 'source.wav', directory / 'giant.wav'
            self._write_wave(source, 300)
            self.assertEqual(apply_variant_dsp(source, target, 'mvm_giant'), target)
            with wave.open(str(target)) as handle:
                self.assertAlmostEqual(handle.getnframes() / handle.getframerate(), 1., delta=.08)

    def test_reference_aware_mvm_dsp_lowers_pitch_and_reports_measurement(self) -> None:
        with tempfile.TemporaryDirectory(dir=ROOT / 'thirdparty/tmp') as temp:
            directory = Path(temp)
            source, reference, target = (directory / name for name in ('source.wav', 'english.wav', 'robot.wav'))
            self._write_wave(source, 300)
            self._write_wave(reference, 150)
            result = apply_variant_dsp(source, target, 'mvm_normal',
                                       english_reference_path=reference, speaker='scout')
            self.assertEqual(result['output_path'], target)
            self.assertAlmostEqual(result['english_f0_hz'], 150, delta=4)
            self.assertAlmostEqual(result['pitch_ratio'], .50, delta=.02)
            self.assertAlmostEqual(estimate_voiced_f0_hz(target), 150, delta=18)
            with wave.open(str(target)) as handle:
                self.assertAlmostEqual(handle.getnframes() / handle.getframerate(), 1., delta=.08)

    def test_pyro_mask_reduces_high_frequency_ratio_on_human_only(self) -> None:
        self.assertEqual(classify_line_variant('pyro_attack.wav', speaker='pyro'), 'base')
        self.assertEqual(resolve_line_dsp_variant('pyro_attack.wav', speaker='pyro'), 'pyro_mask')
        self.assertEqual(resolve_line_dsp_variant('mvm/norm/pyro_mvm_attack.wav', speaker='pyro'), 'mvm_normal')
        with tempfile.TemporaryDirectory(dir=ROOT / 'thirdparty/tmp') as temp:
            directory = Path(temp)
            source, target = directory / 'human.wav', directory / 'masked.wav'
            self._write_wave(source, 300, upper_harmonic=.25)
            self.assertEqual(apply_variant_dsp(source, target, 'pyro_mask'), target)
            self.assertLess(self._high_low_ratio(target), .2 * self._high_low_ratio(source))
            with wave.open(str(target)) as handle:
                self.assertAlmostEqual(handle.getnframes() / handle.getframerate(), 1., delta=.02)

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
