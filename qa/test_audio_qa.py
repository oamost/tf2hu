from __future__ import annotations

from array import array
from pathlib import Path
import tempfile
import unittest
import wave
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


class CoverageTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory(dir=ROOT / "bin/staging")
        self.root = Path(self.temp.name)

    def tearDown(self) -> None:
        self.temp.cleanup()

    def test_real_output_coverage_counts(self):
        result = audio_qa.verify_coverage()
        self.assertEqual(result["carry_expected"], 722)
        self.assertEqual(result["carry_present"], 722)
        self.assertEqual(result["translate_expected"], 12006)
        self.assertEqual(result["present"] + result["missing"], 12728)
        self.assertEqual(result["translate_present"] + result["missing"], 12006)

    def test_synthetic_complete_and_one_missing(self):
        entries = []
        root = self.root / "output"
        for index in range(12728):
            relative = Path(f"speaker/line_{index}.wav")
            entries.append(SimpleNamespace(output_path=root / relative, speaker="speaker",
                                            verdict="carry" if index < 722 else "translate",
                                            seconds=1.0, container="wav"))
        with patch.object(audio_qa, "build_path_map", return_value=entries):
            for entry in entries:
                entry.output_path.parent.mkdir(parents=True, exist_ok=True)
                entry.output_path.touch()
            result = audio_qa.verify_coverage(output_root=root)
            self.assertTrue(result["complete"])
            entries[-1].output_path.unlink()
            result = audio_qa.verify_coverage(output_root=root)
            self.assertFalse(result["complete"])
            self.assertEqual(result["missing"], 1)


if __name__ == "__main__":
    unittest.main()
