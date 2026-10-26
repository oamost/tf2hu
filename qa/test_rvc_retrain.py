"""Candidate isolation and interruption recovery for pretrained RVC retraining."""

import hashlib
import json
from pathlib import Path
import tempfile
import unittest

from run import rvc_retrain


ROOT = Path(__file__).resolve().parents[1]


class CandidateTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(dir=ROOT / "thirdparty/tmp")
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.active = self.root / "speaker"
        self.active.mkdir()
        (self.active / "model.pth").write_bytes(b"old")
        self.trains = 0

    def train(self, candidate):
        self.trains += 1
        candidate.mkdir(parents=True, exist_ok=True)
        (candidate / "model.pth").write_bytes(b"candidate")
        (candidate / "provenance.txt").write_text(json.dumps({
            "model_hash": hashlib.sha256(b"candidate").hexdigest(),
            "dataset_hash": "dataset",
        }))

    def pass_gate(self, candidate):
        return {"passed": True, "model_hash": hashlib.sha256(
            (candidate / "model.pth").read_bytes()).hexdigest()}

    def run_candidate(self, validate, **kwargs):
        return rvc_retrain.process_candidate(
            "speaker", self.root, "identity", self.train, validate, **kwargs)

    def test_rejection_does_not_replace_canonical(self):
        result = self.run_candidate(lambda path: {"passed": False})
        self.assertFalse(result["passed"])
        self.assertEqual((self.active / "model.pth").read_bytes(), b"old")

    def test_gate_exception_preserves_candidate_for_validation_only_retry(self):
        def crash(path):
            raise RuntimeError("ASR unavailable")
        with self.assertRaisesRegex(RuntimeError, "ASR unavailable"):
            self.run_candidate(crash)
        self.assertEqual((self.active / "model.pth").read_bytes(), b"old")
        self.run_candidate(self.pass_gate)
        self.assertEqual(self.trains, 1)
        self.assertEqual((self.active / "model.pth").read_bytes(), b"candidate")

    def test_promoted_hash_is_bound_to_gate_and_full_bundle_is_preserved(self):
        self.run_candidate(self.pass_gate)
        record = json.loads((self.active / "provenance.txt").read_text())
        self.assertEqual(record["training_identity"], "identity")
        self.assertEqual(record["validation"]["model_hash"], record["model_hash"])
        self.assertEqual((self.root / "_retired_scratch/speaker/model.pth").read_bytes(), b"old")
        self.run_candidate(self.pass_gate)
        self.assertEqual(self.trains, 1)

    def test_wrong_gate_hash_cannot_promote(self):
        with self.assertRaisesRegex(ValueError, "hash"):
            self.run_candidate(lambda path: {"passed": True, "model_hash": "wrong"})
        self.assertEqual((self.active / "model.pth").read_bytes(), b"old")

    def test_changed_identity_does_not_reuse_candidate(self):
        self.run_candidate(lambda path: {"passed": False})
        rvc_retrain.process_candidate("speaker", self.root, "different",
                                      self.train, lambda path: {"passed": False})
        self.assertEqual(self.trains, 2)

    def test_unvalidated_existing_model_is_adopted_without_training(self):
        self.train(self.active)
        self.trains = 0
        result = self.run_candidate(self.pass_gate, adopt=self.active)
        self.assertTrue(result["passed"])
        self.assertEqual(self.trains, 0)

    def test_training_failure_never_changes_canonical(self):
        def broken(candidate):
            candidate.mkdir(parents=True, exist_ok=True)
            (candidate / "model.pth").write_bytes(b"partial")
            raise RuntimeError("training failed")
        with self.assertRaisesRegex(RuntimeError, "training failed"):
            rvc_retrain.process_candidate("speaker", self.root, "identity",
                                          broken, self.pass_gate)
        self.assertEqual((self.active / "model.pth").read_bytes(), b"old")

    def test_missing_canonical_recovers_from_backup_before_validation(self):
        backup = self.root / "_retired_scratch/speaker"
        backup.parent.mkdir()
        self.active.rename(backup)
        self.run_candidate(lambda path: {"passed": False})
        self.assertEqual((self.active / "model.pth").read_bytes(), b"old")


if __name__ == "__main__":
    unittest.main()
