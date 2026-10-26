"""Offline tests for speech intelligibility checks."""

from __future__ import annotations

import csv
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from qa import audio_intel


ROOT = Path(__file__).resolve().parents[1]


class AudioIntelTests(unittest.TestCase):
    def temp_dir(self):
        return tempfile.TemporaryDirectory(dir=ROOT / "bin/staging")

    def test_similarity_uses_shared_punctuation_and_case_normalization(self):
        self.assertEqual(audio_intel.speech_similarity("Állj! Most.", "ÁLLJ, MOST!"), 1.0)

    def test_report_passes_at_threshold_and_fails_below(self):
        with self.temp_dir() as directory:
            audio = Path(directory) / "take.wav"
            expected = "Állj! Most."
            passing = audio_intel.intelligibility_report(
                expected, audio, language="hu", min_similarity=1.0,
                transcriber=lambda path: "ÁLLJ, MOST!")
            failing = audio_intel.intelligibility_report(
                expected, audio, language="hu", min_similarity=1.0,
                transcriber=lambda path: "Más szöveg")
        self.assertTrue(passing["passed"])
        self.assertFalse(failing["passed"])
        self.assertEqual(passing["expected_normalized"], "állj most")

    def test_batch_aggregates_and_fails_closed_on_transcriber_exception(self):
        with self.temp_dir() as directory:
            items = [("egy", Path(directory) / "1.wav"),
                     ("ketto", Path(directory) / "2.wav"),
                     ("harom", Path(directory) / "3.wav")]
            def transcriber(path):
                if path.name == "2.wav":
                    raise RuntimeError("ASR unavailable")
                return "egy" if path.name == "1.wav" else "nincs egyezés"
            result = audio_intel.gate_batch(items, language="hu", transcriber=transcriber)
        self.assertEqual(result["checked"], 3)
        self.assertEqual(result["passed"], 1)
        self.assertEqual(result["failed"], 2)
        self.assertFalse(result["passed_all"])
        self.assertTrue(any("ASR unavailable" in problem
                            for problem in result["failures"][0]["problems"]))

    def test_empty_batch_does_not_pass(self):
        result = audio_intel.gate_batch([], language="hu")
        self.assertEqual(result["checked"], 0)
        self.assertEqual(result["mean_similarity"], None)
        self.assertFalse(result["passed_all"])

    def test_known_bad_conversion_fails_the_production_threshold(self):
        with self.temp_dir() as directory:
            audio = Path(directory) / "bad.wav"
            report = audio_intel.intelligibility_report(
                "Az ellenőrzőpont mostantól aktív.", audio, language="hu",
                min_similarity=0.65,
                transcriber=lambda path: "Köszönöm, ez a bontos kaptány!")
        self.assertLess(report["similarity"], 0.65)
        self.assertFalse(report["passed"])
        self.assertIn("below minimum", report["problems"][0])

    def test_transcribe_injects_model_factory_without_loading_real_model(self):
        class Model:
            def transcribe(self, path, **kwargs):
                return ([type("Segment", (), {"text": "Hello"})()], None)
        result = audio_intel.transcribe("clip.wav", language="hu",
                                        model_factory=lambda *args, **kwargs: Model())
        self.assertEqual(result, "Hello")

    def test_cli_json_and_usage_error(self):
        with self.temp_dir() as directory:
            base = Path(directory)
            audio_dir = base / "audio"
            audio_dir.mkdir()
            tsv = base / "expected.tsv"
            with tsv.open("w", encoding="utf-8", newline="") as handle:
                writer = csv.DictWriter(handle, fieldnames=("id", "path", "hungarian"), delimiter="\t")
                writer.writeheader()
                writer.writerow({"id": "A1", "path": "ignored.wav", "hungarian": "Jó napot!"})
            output = __import__("io").StringIO()
            with patch("sys.stdout", output):
                code = audio_intel.main(["--expected-file", str(tsv), "--audio-dir", str(audio_dir),
                                         "--language", "hu", "--json"],
                                        transcriber=lambda path: "JÓ NAPOT!")
            self.assertEqual(code, 0)
            self.assertTrue(json.loads(output.getvalue())["passed_all"])
        self.assertEqual(audio_intel.main([]), 2)


if __name__ == "__main__":
    unittest.main()
