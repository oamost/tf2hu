"""Evidence-preserving repair of concatenated RVC provenance records."""

import hashlib
import json
from pathlib import Path
import tempfile
import unittest

from run import rvc_provenance


ROOT = Path(__file__).resolve().parents[1]


class ProvenanceRepairTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(dir=ROOT / "thirdparty/tmp")
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.model = self.root / "model.pth"
        self.model.write_bytes(b"model weights")
        self.digest = hashlib.sha256(self.model.read_bytes()).hexdigest()
        self.provenance = self.root / "provenance.txt"
        self.training = {
            "command": ["trainer", "--epochs", "40"],
            "dataset_hash": "dataset-sha256",
            "diagnostics": [{"status": "ERROR", "reason": "old diagnostic"}],
            "model_hash": self.digest,
            "pretrained": {"g": "g-sha256"},
            "training_identity": "candidate-id",
            "training_parameters": {"epochs": 40},
            "validation": {"passed": False, "status": "FAIL"},
            "validation_history": [{"passed": False, "status": "FAIL"}],
        }

    def diagnostic(self, label):
        return {
            "diagnostic": label,
            "model_hash": self.digest,
            "results": {"clip": {"idx0": ["recognized", 0.93]}},
            "settings": {"device": "cpu", "seed": 42},
        }

    def stream(self, *objects):
        self.provenance.write_bytes(b"\n".join(
            json.dumps(obj, allow_nan=False).encode() for obj in objects))

    def test_dry_run_accepts_training_plus_cpu_diagnostic_without_mutation(self):
        original = json.dumps(self.training).encode() + b"\n" + json.dumps(
            self.diagnostic("CPU diagnostic only")).encode()
        self.provenance.write_bytes(original)

        result = rvc_provenance.repair(self.provenance, self.model, apply=False)

        self.assertTrue(result["changed"])
        self.assertEqual(self.provenance.read_bytes(), original)
        self.assertFalse(list(self.root.glob("provenance.original-*.txt")))

    def test_apply_preserves_training_metadata_and_appends_every_diagnostic(self):
        diagnostics = [self.diagnostic("CPU diagnostic only"),
                       self.diagnostic("CPU masked-ASR diagnostic")]
        original = json.dumps(self.training).encode() + b"\n" + b"\n".join(
            json.dumps(item).encode() for item in diagnostics)
        self.provenance.write_bytes(original)

        result = rvc_provenance.repair(self.provenance, self.model, apply=True)

        repaired = json.loads(self.provenance.read_text())
        self.assertEqual(result["backup"].read_bytes(), original)
        for key, value in self.training.items():
            if key != "diagnostics":
                self.assertEqual(repaired[key], value)
        self.assertEqual(repaired["diagnostics"][:1], self.training["diagnostics"])
        self.assertEqual(repaired["diagnostics"][-2:], diagnostics)
        self.assertTrue(all(item["settings"]["device"] == "cpu"
                            for item in repaired["diagnostics"][-2:]))

    def test_truncated_and_unknown_trailing_records_refuse_without_mutation(self):
        for tail in (b'{"diagnostic":', b'{"mystery": "not evidence"}'):
            with self.subTest(tail=tail):
                original = json.dumps(self.training).encode() + b"\n" + tail
                self.provenance.write_bytes(original)
                with self.assertRaises(ValueError):
                    rvc_provenance.repair(self.provenance, self.model, apply=True)
                self.assertEqual(self.provenance.read_bytes(), original)

    def test_duplicate_keys_in_training_or_nested_diagnostic_refuse_without_mutation(self):
        valid_training = json.dumps(self.training)
        valid_diagnostic = json.dumps(self.diagnostic("CPU diagnostic only"))
        cases = (
            valid_training.replace('"model_hash":', '"model_hash": "conflict", "model_hash":', 1)
            + "\n" + valid_diagnostic,
            valid_training + "\n" + valid_diagnostic.replace(
                '"idx0": ["recognized", 0.93]',
                '"idx0": ["first", 0.1], "idx0": ["recognized", 0.93]', 1),
        )
        for original_text in cases:
            with self.subTest(original=original_text):
                original = original_text.encode()
                self.provenance.write_bytes(original)
                with self.assertRaisesRegex(ValueError, "duplicate"):
                    rvc_provenance.repair(self.provenance, self.model, apply=True)
                self.assertEqual(self.provenance.read_bytes(), original)

    def test_nonlist_existing_diagnostics_refuse_without_mutation_even_on_noop(self):
        for malformed in ({"status": "ERROR"}, "legacy diagnostic", None):
            with self.subTest(malformed=malformed):
                self.training["diagnostics"] = malformed
                original = json.dumps(self.training).encode()
                self.provenance.write_bytes(original)
                with self.assertRaisesRegex(ValueError, "diagnostics"):
                    rvc_provenance.repair(self.provenance, self.model, apply=True)
                self.assertEqual(self.provenance.read_bytes(), original)

    def test_absent_or_list_existing_diagnostics_remain_supported(self):
        for diagnostics in ("absent", []):
            with self.subTest(diagnostics=diagnostics):
                if diagnostics == "absent":
                    self.training.pop("diagnostics", None)
                else:
                    self.training["diagnostics"] = diagnostics
                original = json.dumps(self.training).encode()
                self.provenance.write_bytes(original)
                result = rvc_provenance.repair(self.provenance, self.model, apply=True)
                self.assertFalse(result["changed"])
                self.assertEqual(self.provenance.read_bytes(), original)

    def test_hash_mismatch_refuses_without_mutation(self):
        bad = self.diagnostic("CPU diagnostic only")
        bad["model_hash"] = "0" * 64
        original = json.dumps(self.training).encode() + b"\n" + json.dumps(bad).encode()
        self.provenance.write_bytes(original)

        with self.assertRaisesRegex(ValueError, "hash"):
            rvc_provenance.repair(self.provenance, self.model, apply=True)
        self.assertEqual(self.provenance.read_bytes(), original)

    def test_nonfinite_json_refuses_without_mutation(self):
        original = json.dumps(self.training).encode() + b'\n{"diagnostic":"x","value":NaN}'
        self.provenance.write_bytes(original)

        with self.assertRaises(ValueError):
            rvc_provenance.repair(self.provenance, self.model, apply=True)
        self.assertEqual(self.provenance.read_bytes(), original)

    def test_backup_conflict_refuses_without_mutation(self):
        original = json.dumps(self.training).encode() + b"\n" + json.dumps(
            self.diagnostic("CPU diagnostic only")).encode()
        self.provenance.write_bytes(original)
        backup = self.root / f"provenance.original-{hashlib.sha256(original).hexdigest()}.txt"
        backup.write_bytes(b"conflicting content")

        with self.assertRaisesRegex(ValueError, "backup"):
            rvc_provenance.repair(self.provenance, self.model, apply=True)
        self.assertEqual(self.provenance.read_bytes(), original)
        self.assertEqual(backup.read_bytes(), b"conflicting content")

    def test_retry_after_repair_is_noop_and_keeps_original_backup(self):
        original = json.dumps(self.training).encode() + b"\n" + json.dumps(
            self.diagnostic("CPU diagnostic only")).encode()
        self.provenance.write_bytes(original)
        first = rvc_provenance.repair(self.provenance, self.model, apply=True)
        repaired = self.provenance.read_bytes()

        second = rvc_provenance.repair(self.provenance, self.model, apply=True)

        self.assertFalse(second["changed"])
        self.assertEqual(self.provenance.read_bytes(), repaired)
        self.assertEqual(first["backup"].read_bytes(), original)

    def test_replace_failure_leaves_original_and_backup_evidence(self):
        original = json.dumps(self.training).encode() + b"\n" + json.dumps(
            self.diagnostic("CPU diagnostic only")).encode()
        self.provenance.write_bytes(original)

        from unittest.mock import patch
        with patch.object(rvc_provenance.os, "replace", side_effect=OSError("injected")):
            with self.assertRaisesRegex(OSError, "injected"):
                rvc_provenance.repair(self.provenance, self.model, apply=True)

        backup = self.root / f"provenance.original-{hashlib.sha256(original).hexdigest()}.txt"
        self.assertEqual(self.provenance.read_bytes(), original)
        self.assertEqual(backup.read_bytes(), original)


if __name__ == "__main__":
    unittest.main()
