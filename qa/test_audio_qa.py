from __future__ import annotations

from array import array
from pathlib import Path
import tempfile
import unittest
import wave
import math
from types import SimpleNamespace
from unittest.mock import patch

from qa import audio_qa


ROOT = Path(__file__).resolve().parents[1]


def write_wav(path: Path, samples: list[int], rate: int = 44100) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(rate)
        handle.writeframes(array("h", samples).tobytes())


class AudioInspectionTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory(dir=ROOT / "bin/staging")
        self.root = Path(self.temp.name)

    def tearDown(self) -> None:
        self.temp.cleanup()

    def inspect_score(self, name: str, samples: list[int], target: float = 1.0):
        path = self.root / name
        write_wav(path, samples)
        metrics = audio_qa.inspect_audio_file(path, target_seconds=target, expected_container="wav")
        return metrics, audio_qa.score_take(metrics)

    def test_healthy_mono_44100_wav_passes(self):
        samples = [int(7000 * (i % 2 * 2 - 1)) for i in range(44100)]
        metrics, score = self.inspect_score("healthy.wav", samples)
        self.assertEqual(metrics["sample_rate"], 44100)
        self.assertEqual(metrics["channels"], 1)
        self.assertEqual(score, {"score": 100.0, "verdict": "pass", "failures": [], "warnings": []})

    def test_clipped_silent_quiet_and_severely_overlong_fail(self):
        cases = [
            ("clipped.wav", [32767 if i % 2 else -32768 for i in range(44100)], "clipping ratio"),
            ("silent.wav", [0] * 44100, "silent audio"),
            ("quiet.wav", [100 if i % 2 else -100 for i in range(44100)], "RMS below minimum"),
            ("long.wav", [7000 if i % 2 else -7000 for i in range(200000)], "duration ratio outside limits"),
        ]
        for filename, samples, reason in cases:
            with self.subTest(filename=filename):
                _, result = self.inspect_score(filename, samples)
                self.assertEqual(result["verdict"], "fail")
                self.assertTrue(any(reason in failure for failure in result["failures"]))

    def test_moderate_overrun_and_excess_silence_are_review(self):
        overrun = [7000 if i % 2 else -7000 for i in range(int(44100 * 1.20))]
        _, result = self.inspect_score("overrun.wav", overrun)
        self.assertEqual(result["verdict"], "review")
        samples = [0] * 20000 + [7000 if i % 2 else -7000 for i in range(44100)] + [0] * 22050
        _, result = self.inspect_score("silence.wav", samples, target=2.0)
        self.assertEqual(result["verdict"], "review")
        self.assertTrue(any("silence" in warning for warning in result["warnings"]))

    def test_adjustment_recommender_for_mastering_and_synthesis(self):
        params = {"seed": 4, "temperature": 1.0, "max_tokens": 100, "atempo": 1.0}
        for defect in (
            {"verdict": "review", "metrics": {"rms_dbfs": -42.0}},
            {"verdict": "review", "metrics": {"leading_silence_s": 0.5}},
            {"verdict": "review", "metrics": {"duration_ratio": 1.2}},
        ):
            with self.subTest(defect=defect):
                result = audio_qa.recommend_adjustments(defect, params)
                self.assertTrue(result["remaster_only"])
                self.assertFalse(result["regenerate"])
        clipped = audio_qa.recommend_adjustments(
            {"verdict": "fail", "failures": ["clipping ratio above maximum"],
             "metrics": {"clipping_ratio": 0.1}}, params)
        self.assertTrue(clipped["regenerate"])
        self.assertEqual(clipped["params"]["seed"], 1004)
        self.assertEqual(clipped["params"]["temperature"], 0.9)
        truncated = audio_qa.recommend_adjustments(
            {"verdict": "fail", "metrics": {"duration_ratio": 0.2}}, params)
        self.assertGreater(truncated["params"]["max_tokens"], params["max_tokens"])

    def test_inspection_reports_missing_and_wrong_container(self):
        missing = audio_qa.inspect_audio_file(self.root / "absent.wav")
        self.assertFalse(missing["exists"])
        self.assertEqual(audio_qa.score_take(missing)["verdict"], "fail")
        path = self.root / "wrong.wav"
        write_wav(path, [7000, -7000] * 22050)
        metrics = audio_qa.inspect_audio_file(path, expected_container="mp3")
        self.assertFalse(metrics["container_ok"])
        self.assertIn("wrong container", audio_qa.score_take(metrics)["failures"])

    def test_reference_loudness_delta_and_lufs_warning(self):
        candidate = self.root / "candidate.wav"
        reference = self.root / "reference.wav"
        write_wav(candidate, [10000 if i % 2 else -10000 for i in range(44100)])
        write_wav(reference, [5000 if i % 2 else -5000 for i in range(44100)])

        metrics = audio_qa.inspect_audio_file(candidate, reference_audio_path=reference)
        self.assertAlmostEqual(metrics["rms_delta_db"], 6.02, places=2)
        self.assertAlmostEqual(metrics["reference_rms_dbfs"], 20 * math.log10(5000 / 32767), places=2)
        self.assertAlmostEqual(metrics["approx_lufs"], metrics["rms_dbfs"] - 0.691, places=2)
        scored = audio_qa.score_take(metrics)
        self.assertIn("RMS delta from original reference exceeds maximum", scored["warnings"])

    def test_hungarian_asr_backcheck_normalizes_tags_and_scores_transcript(self):
        expected = "<emphasis>[angry]Kapd be![/angry]</emphasis>"
        path = self.root / "take.wav"
        path.touch()

        close = audio_qa.asr_backcheck(path, expected, transcriber=lambda _: "Kapd be.")
        self.assertEqual(close["expected"], "kapd be")
        self.assertTrue(close["passed"])
        self.assertGreaterEqual(close["similarity"], 0.65)
        unrelated = audio_qa.asr_backcheck(path, expected, transcriber=lambda _: "Jó reggelt kívánok.")
        self.assertFalse(unrelated["passed"])
        self.assertLess(unrelated["similarity"], 0.65)

    def test_speaker_continuity_passes_consistent_timbre_and_finds_drift(self):
        def tone(frequency: int) -> list[int]:
            return [int(8000 * (math.sin(2 * math.pi * frequency * i / 44100)
                           + 0.35 * math.sin(2 * math.pi * frequency * 2 * i / 44100)))
                    for i in range(22050)]

        paths = [self.root / f"batch-{index}.wav" for index in range(3)]
        for path in paths:
            write_wav(path, tone(220))
        consistent = audio_qa.check_speaker_continuity(paths)
        self.assertTrue(consistent["passed"])
        self.assertEqual(consistent["outliers"], [])

        write_wav(paths[-1], tone(2800))
        drifted = audio_qa.check_speaker_continuity(paths)
        self.assertFalse(drifted["passed"])
        self.assertEqual(len(drifted["outliers"]), 1)


class CoverageTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory(dir=ROOT / "bin/staging")
        self.root = Path(self.temp.name)

    def tearDown(self) -> None:
        self.temp.cleanup()

    def test_real_output_coverage_counts(self):
        result = audio_qa.verify_coverage()
        self.assertEqual(result["total_expected"], 11933)
        self.assertEqual(result["carry_expected"], 0)
        self.assertEqual(result["carry_present"], 0)
        self.assertEqual(result["dropped_expected"], 795)
        self.assertEqual(result["translate_expected"], 11933)
        self.assertEqual(result["present"] + result["missing"], 11933)
        self.assertEqual(result["translate_present"] + result["missing"], 11933)

    def test_synthetic_complete_and_one_missing(self):
        entries = []
        root = self.root / "output"
        for index in range(12728):
            relative = Path(f"speaker/line_{index}.wav")
            entries.append(SimpleNamespace(output_path=root / relative, speaker="speaker",
                                             verdict="drop" if index < 795 else "translate",
                                             seconds=1.0, container="wav"))
        with patch.object(audio_qa, "build_path_map", return_value=entries):
            for entry in entries[795:]:
                entry.output_path.parent.mkdir(parents=True, exist_ok=True)
                entry.output_path.touch()
            result = audio_qa.verify_coverage(output_root=root)
            self.assertTrue(result["complete"])
            self.assertEqual(result["present"], 11933)
            self.assertEqual(result["dropped_expected"], 795)
            entries[0].output_path.touch()
            result = audio_qa.verify_coverage(output_root=root)
            self.assertFalse(result["complete"])
            self.assertEqual(result["dropped_present"], 1)
            entries[0].output_path.unlink()
            entries[-1].output_path.unlink()
            result = audio_qa.verify_coverage(output_root=root)
            self.assertFalse(result["complete"])
            self.assertEqual(result["missing"], 1)


if __name__ == "__main__":
    unittest.main()
