from __future__ import annotations

import unittest
from pathlib import Path

import numpy as np

from qa.identity_check import calibrate, centroid, gate_batch, identity_report, score


class IdentityCheckTests(unittest.TestCase):
    def setUp(self):
        self.embeddings = {
            "a": np.array([1.0, 0.0]),
            "b": np.array([0.8, 0.6]),
            "c": np.array([0.0, 1.0]),
            "d": np.array([-1.0, 0.0]),
        }
        self.embedder = lambda path: self.embeddings[Path(path).name]

    def test_centroid_normalizes_mean_and_score_is_cosine(self):
        center = centroid(["a", "b"], embedder=self.embedder)
        self.assertAlmostEqual(float(np.linalg.norm(center)), 1.0)
        self.assertAlmostEqual(score(center, "a", embedder=self.embedder), 0.9 / np.sqrt(0.9))

    def test_calibration_uses_disjoint_halves(self):
        value = calibrate(["a", "b", "c", "d"], embedder=self.embedder)
        left = np.stack([self.embedder("a"), self.embedder("b")])
        right = np.stack([self.embedder("c"), self.embedder("d")])
        self.assertAlmostEqual(value, float(np.mean(left @ right.T)))

    def test_report_fails_below_threshold_and_embedding_errors_fail_closed(self):
        report = identity_report(np.array([1.0, 0.0]), "a", min_score=1.01,
                                 embedder=self.embedder)
        self.assertFalse(report["passed"])
        broken = identity_report(np.array([1.0, 0.0]), "missing", embedder=self.embedder)
        self.assertFalse(broken["passed"])
        self.assertTrue(broken["problems"])

    def test_batch_fails_closed_when_empty_and_counts_reports(self):
        empty = gate_batch([], np.array([1.0, 0.0]), embedder=self.embedder)
        self.assertFalse(empty["passed_all"])
        batch = gate_batch(["a", "c"], np.array([1.0, 0.0]), min_score=0.5,
                           embedder=self.embedder)
        self.assertEqual((batch["checked"], batch["passed"], batch["failed"]), (2, 1, 1))

    def test_default_embedder_reports_missing_model_without_download(self):
        from qa.identity_check import embed_audio
        with self.assertRaisesRegex(FileNotFoundError, "ONNX"):
            embed_audio("unused.wav", model_path="missing-model.onnx")


if __name__ == "__main__":
    unittest.main()
