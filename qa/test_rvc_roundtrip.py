import math
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from qa.rvc_roundtrip import evaluate_gate, resolve_clips, similarity, convert_clip
from pipeline.rvc_convert import RvcParams, build_rvc_command
from qa.audio_qa import token_similarity


ROOT = Path(__file__).resolve().parents[1]


class GateTests(unittest.TestCase):
    def test_frozen_gate_accepts_metrics_and_binds_hashes(self):
        result = evaluate_gate(self.rows(), "model-hash")
        self.assertEqual(result["status"], "PASS")
        self.assertEqual(len(result["evidence_sha256"]), 64)

    def test_missing_holdout_is_blocked(self):
        result = evaluate_gate(self.rows()[:3], "model-hash")
        self.assertEqual(result["status"], "BLOCKED")

    def test_unknown_role_cannot_be_ignored_beside_a_passing_probe_set(self):
        for role in (None, "unknown"):
            with self.subTest(role=role):
                rows = self.rows() + [{**self.rows()[0], "role": role, "name": "extra.wav"}]
                result = evaluate_gate(rows, "model-hash")
                self.assertEqual(result["status"], "BLOCKED")
                self.assertTrue(any("role" in reason for reason in result["reasons"]))

    def test_nan_cannot_pass(self):
        clips = self.rows()
        clips[0]["idx0"] = math.nan
        self.assertNotEqual(evaluate_gate(clips, "h")["status"], "PASS")

    def test_low_envelope_fails_and_model_identity_changes_evidence(self):
        rows = self.rows()
        rows[0]["envelope"] = .49
        first = evaluate_gate(rows, "model-a")
        second = evaluate_gate(rows, "model-b")
        self.assertEqual(first["status"], "FAIL")
        self.assertNotEqual(first["evidence_sha256"], second["evidence_sha256"])

    @staticmethod
    def rows():
        return [{"role": role, "idx0": score, "idx050": .01, "envelope": .50,
                 "name": f"{role}{i}.wav", "clip_sha256": f"clip-{role}-{i}",
                 "converted_sha256": f"out-{role}-{i}"}
                for role, count, score in (("train", 3, .80), ("holdout", 2, .75))
                for i in range(count)]

    def test_idx050_is_diagnostic_only_and_clip_identity_must_be_distinct(self):
        rows = self.rows()
        self.assertEqual(evaluate_gate(rows, "h")["status"], "PASS")
        rows[1]["name"] = rows[0]["name"]
        rows[1]["clip_sha256"] = rows[0]["clip_sha256"]
        self.assertNotEqual(evaluate_gate(rows, "h")["status"], "PASS")

    def test_same_source_content_cannot_be_train_and_holdout(self):
        rows = self.rows()
        rows[3]["clip_sha256"] = rows[0]["clip_sha256"]
        result = evaluate_gate(rows, "h")
        self.assertEqual(result["status"], "BLOCKED")
        self.assertTrue(any("train/holdout" in reason for reason in result["reasons"]))

    def test_same_basename_with_different_role_content_is_allowed(self):
        rows = self.rows()
        rows[3]["name"] = rows[0]["name"]
        self.assertEqual(evaluate_gate(rows, "h")["status"], "PASS")

    def test_similarity_is_exact_project_token_similarity(self):
        self.assertEqual(similarity("Jaj!", "Aha."), token_similarity("Jaj!", "Aha."))
        self.assertEqual(similarity("one two three", "one two"), .7)

    def test_clip_manifest_header_paths_and_duplicate_identity(self):
        with tempfile.TemporaryDirectory(dir=ROOT / "thirdparty/tmp") as temp:
            root = Path(temp)
            for role in ("train", "holdout"):
                (root / role).mkdir()
            tsv = root / "clips.tsv"
            tsv.write_text("role\tname\ntrain\ta.wav\nholdout\tb.wav\n")
            self.assertEqual(len(resolve_clips(root, tsv)), 2)
            tsv.write_text("role\tname\ntrain\t../outside.wav\n")
            with self.assertRaises(ValueError): resolve_clips(root, tsv)

    def test_gate_reports_blocked_before_asr_model_load(self):
        with tempfile.TemporaryDirectory(dir=ROOT / "thirdparty/tmp") as temp:
            root = Path(temp)
            with patch("qa.rvc_roundtrip.verify_rvc_model", return_value={"model_hash": "h"}), \
                 patch("qa.rvc_roundtrip.load_asr") as load:
                from qa.rvc_roundtrip import run
                result = run(root, root, root / "out", clips=[])
                self.assertEqual(result["gate"]["status"], "BLOCKED")
                load.assert_not_called()

    def test_overlapping_source_bytes_block_before_asr_or_conversion(self):
        from qa.rvc_roundtrip import run
        with tempfile.TemporaryDirectory(dir=ROOT / "thirdparty/tmp") as temp:
            root = Path(temp)
            selected = []
            for role, count in (("train", 3), ("holdout", 2)):
                for i in range(count):
                    path = root / role / f"{i}.wav"
                    path.parent.mkdir(exist_ok=True)
                    path.write_bytes(b"train0" if role == "holdout" and i == 0 else f"{role}{i}".encode())
                    selected.append((role, path))
            with patch("qa.rvc_roundtrip.verify_rvc_model", return_value={"model_hash": "h"}), \
                 patch("qa.rvc_roundtrip.resolve_clips", return_value=selected), \
                 patch("qa.rvc_roundtrip.load_asr") as load, \
                 patch("qa.rvc_roundtrip.convert_clip") as convert:
                result = run(root, root, root / "out")
            self.assertEqual(result["gate"]["status"], "BLOCKED")
            load.assert_not_called()
            convert.assert_not_called()

    def test_empty_original_is_execution_error_before_conversion(self):
        with tempfile.TemporaryDirectory(dir=ROOT / "thirdparty/tmp") as temp:
            root = Path(temp)
            selected = []
            for role, count in (("train", 3), ("holdout", 2)):
                for i in range(count):
                    path = root / role / f"{i}.wav"
                    path.parent.mkdir(exist_ok=True); path.write_bytes(f"{role}{i}".encode())
                    selected.append((role, path))
            with patch("qa.rvc_roundtrip.verify_rvc_model", return_value={"model_hash": "h"}), \
                 patch("qa.rvc_roundtrip.resolve_clips", return_value=selected), \
                 patch("qa.rvc_roundtrip.load_asr", return_value=object()), \
                 patch("qa.rvc_roundtrip.transcribe", return_value=""), \
                 patch("qa.rvc_roundtrip.convert_clip") as convert:
                from qa.rvc_roundtrip import run
                with self.assertRaisesRegex(ValueError, "non-speech/empty original"):
                    run(root, root, root / "out")
                convert.assert_not_called()

    def test_conversion_uses_rvc_boundary_and_rejects_stale_or_missing_output(self):
        with tempfile.TemporaryDirectory(dir=ROOT / "thirdparty/tmp") as temp:
            root = Path(temp); source = root / "source.wav"; source.write_bytes(b"source")
            destination = root / "converted.wav"; destination.write_bytes(b"stale")
            with patch("qa.rvc_roundtrip.subprocess.run") as child:
                child.return_value.returncode = 0
                child.return_value.stdout = "noise"
                child.return_value.stderr = ""
                command = build_rvc_command(root / "model.pth", source, destination,
                                            params=RvcParams(index_rate=0))
                with self.assertRaises(RuntimeError): convert_clip(command, source, destination)
                called, kwargs = child.call_args
                self.assertEqual(Path(called[0][0]), Path("thirdparty/rvc_env/bin/python").absolute())
                self.assertIn("thirdparty/rvc", kwargs["env"]["PYTHONPATH"])
                self.assertNotIn("thirdparty/venv", kwargs["env"]["PYTHONPATH"])

    def test_seed_changes_evidence_identity_without_changing_thresholds(self):
        first = evaluate_gate(self.rows(), "h", seed=42)
        second = evaluate_gate(self.rows(), "h", seed=43)
        self.assertEqual(first["status"], "PASS")
        self.assertNotEqual(first["evidence_sha256"], second["evidence_sha256"])

    def test_seeded_validation_forwards_seed_to_every_conversion(self):
        from qa.rvc_roundtrip import run
        with tempfile.TemporaryDirectory(dir=ROOT / "thirdparty/tmp") as temp:
            root = Path(temp)
            selected = []
            for role, count in (("train", 3), ("holdout", 2)):
                for i in range(count):
                    path = root / role / f"{i}.wav"
                    path.parent.mkdir(exist_ok=True)
                    path.write_bytes(f"{role}-{i}".encode())
                    selected.append((role, path))
            commands = []

            def convert(command, source, destination):
                commands.append(command)
                destination.write_bytes(source.read_bytes())

            model = {"model_hash": "h", "model_path": root / "model.pth", "index_path": None}
            with patch("qa.rvc_roundtrip.verify_rvc_model", return_value=model), \
                 patch("qa.rvc_roundtrip.resolve_clips", return_value=selected), \
                 patch("qa.rvc_roundtrip.load_asr", return_value=object()), \
                 patch("qa.rvc_roundtrip.transcribe", return_value="one two three"), \
                 patch("qa.rvc_roundtrip.convert_clip", side_effect=convert), \
                 patch("qa.rvc_roundtrip.preservation_metrics", return_value={"envelope_correlation": .9}):
                result = run(root, root, root / "out", seed=42)
            self.assertEqual(result["gate"]["status"], "PASS")
            self.assertEqual(result["protocol"]["seed"], 42)
            self.assertEqual(result["protocol"]["mode"], "seeded-v1")
            self.assertEqual(len(commands), 10)
            self.assertTrue(all(command[command.index("--seed") + 1] == "42" for command in commands))


if __name__ == "__main__":
    unittest.main()
