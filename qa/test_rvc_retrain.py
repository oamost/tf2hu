"""Candidate isolation and interruption recovery for pretrained RVC retraining."""

import hashlib
import contextlib
import io
import json
from pathlib import Path
import tempfile
import unittest

from run import rvc_retrain
from unittest.mock import patch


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
        candidate = json.loads((self.root / "_candidates/speaker/identity/provenance.txt").read_text())
        self.assertEqual(candidate["validation"]["model_hash"], candidate["model_hash"])
        self.assertFalse(candidate["validation"]["passed"])

    def test_repeated_pass_then_failure_updates_latest_without_replacing_weights(self):
        self.run_candidate(self.pass_gate)
        passing = json.loads((self.active / "provenance.txt").read_text())
        old_hash = passing["model_hash"]
        failure = {"passed": False, "status": "FAIL", "model_hash": old_hash,
                   "gate": {"status": "FAIL", "clips": [{"id": "holdout", "score": .2}]}}
        self.run_candidate(lambda path: failure, validation_identity="new-gate")
        latest = json.loads((self.active / "provenance.txt").read_text())
        self.assertEqual((self.active / "model.pth").read_bytes(), b"candidate")
        self.assertEqual(latest["model_hash"], old_hash)
        self.assertFalse(latest["validation"]["passed"])
        self.assertEqual(latest["validation_history"][0], passing["validation"])
        self.assertEqual(latest["validation"]["gate"]["clips"][0]["id"], "holdout")

    def test_gate_crash_is_recorded_and_retry_does_not_train(self):
        def crash(path):
            raise RuntimeError("ASR unavailable")
        with self.assertRaisesRegex(RuntimeError, "ASR unavailable"):
            self.run_candidate(crash)
        record = json.loads((self.root / "_candidates/speaker/identity/provenance.txt").read_text())
        self.assertEqual(record["validation"]["status"], "ERROR")
        self.assertEqual(record["validation"]["model_hash"], record["model_hash"])
        self.run_candidate(self.pass_gate)
        self.assertEqual(self.trains, 1)

    def test_crash_after_rejection_keeps_rejection_in_candidate_history(self):
        rejected = {"passed": False, "status": "FAIL", "gate": {"status": "FAIL"}}
        self.run_candidate(lambda path: rejected)
        with self.assertRaisesRegex(RuntimeError, "ASR unavailable"):
            self.run_candidate(lambda path: (_ for _ in ()).throw(RuntimeError("ASR unavailable")))
        record = json.loads((self.root / "_candidates/speaker/identity/provenance.txt").read_text())
        self.assertEqual(record["validation"]["status"], "ERROR")
        self.assertEqual(record["validation"]["model_hash"], record["model_hash"])
        self.assertEqual(record["validation_history"][0]["status"], "FAIL")
        self.assertFalse(record["validation_history"][0]["passed"])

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

    def test_validation_command_uses_project_not_training_interpreter(self):
        command = rvc_retrain.validation_command(self.active, self.root, self.root / "audio")
        self.assertEqual(Path(command[0]), ROOT / "thirdparty/venv/bin/python")
        self.assertEqual(command[1:3], ["-m", "qa.rvc_roundtrip"])
        self.assertEqual(command[command.index("--seed") + 1], "42")
        self.assertNotIn("--clips", command)

    def test_validation_command_includes_only_configured_clip_manifest(self):
        manifest = self.root / "clips.tsv"
        command = rvc_retrain.validation_command(
            self.active, self.root, self.root / "audio", clips=manifest)
        self.assertEqual(command[command.index("--clips") + 1], str(manifest.resolve()))

    def test_text_bearing_speaker_dry_run_stays_unchanged(self):
        dataset = self.root / "datasets" / "medic"
        (dataset / "train").mkdir(parents=True)
        (dataset / "train" / "sample.wav").write_bytes(b"sample")
        output = io.StringIO()
        with contextlib.redirect_stdout(output), patch.object(
                rvc_retrain, "current_validation_identity", return_value="test"):
            code = rvc_retrain.main(["medic", "--dataset-root", str(dataset.parent),
                                     "--model-root", str(self.root), "--dry-run"])
        self.assertEqual(code, 0)
        self.assertIn("medic: TRAIN + VALIDATE", output.getvalue())

    def test_dry_run_reports_the_adoption_it_will_actually_perform(self):
        """A re-validation must not be announced as hours of retraining.

        ``process_candidate`` adopts the installed bundle when its identity
        already matches, but the dry run only counted an explicit ``--adopt``, so
        a revalidation wave looked like a full retrain of every speaker.
        """
        dataset = self.root / "datasets" / "medic"
        (dataset / "train").mkdir(parents=True)
        (dataset / "train" / "sample.wav").write_bytes(b"sample")
        models = self.root / "models"
        active = models / "medic"
        active.mkdir(parents=True)
        (active / "model.pth").write_bytes(b"installed")
        (active / "provenance.txt").write_text(json.dumps({
            "model_hash": hashlib.sha256(b"installed").hexdigest(),
            "dataset_hash": "d" * 64, "training_identity": "identity-x"}))
        output = io.StringIO()
        with contextlib.redirect_stdout(output), \
                patch.object(rvc_retrain, "current_validation_identity", return_value="test"), \
                patch.object(rvc_retrain, "training_identity", return_value="identity-x"), \
                patch.object(rvc_retrain, "dataset_hash", return_value="d" * 64):
            code = rvc_retrain.main(["medic", "--dataset-root", str(dataset.parent),
                                     "--model-root", str(models), "--dry-run"])
        self.assertEqual(code, 0)
        self.assertIn("medic: ADOPT + VALIDATE", output.getvalue())

    def test_dry_run_still_reports_a_retrain_for_a_changed_identity(self):
        dataset = self.root / "datasets" / "medic"
        (dataset / "train").mkdir(parents=True)
        (dataset / "train" / "sample.wav").write_bytes(b"sample")
        models = self.root / "models"
        active = models / "medic"
        active.mkdir(parents=True)
        (active / "model.pth").write_bytes(b"installed")
        (active / "provenance.txt").write_text(json.dumps({
            "model_hash": hashlib.sha256(b"installed").hexdigest(),
            "dataset_hash": "d" * 64, "training_identity": "older-identity"}))
        output = io.StringIO()
        with contextlib.redirect_stdout(output), \
                patch.object(rvc_retrain, "current_validation_identity", return_value="test"), \
                patch.object(rvc_retrain, "training_identity", return_value="identity-x"), \
                patch.object(rvc_retrain, "dataset_hash", return_value="d" * 64):
            code = rvc_retrain.main(["medic", "--dataset-root", str(dataset.parent),
                                     "--model-root", str(models), "--dry-run"])
        self.assertEqual(code, 0)
        self.assertIn("medic: TRAIN + VALIDATE", output.getvalue())

    def test_adoption_refuses_different_dataset_or_scratch_training(self):
        self.train(self.active)
        with self.assertRaisesRegex(ValueError, "dataset"):
            rvc_retrain.check_adoption(self.active, "changed")
        with self.assertRaisesRegex(ValueError, "fine-tune"):
            rvc_retrain.check_adoption(self.active, "dataset")

    def adoptable(self, command):
        (self.active / "provenance.txt").write_text(json.dumps({
            "model_hash": hashlib.sha256(b"old").hexdigest(),
            "dataset_hash": "dataset", "command": command}))

    def test_adoption_accepts_an_existing_model_the_current_tooling_trained(self):
        # Current runs name the experiment ..._ft_<identity> and pass --attempt-id
        # instead of --fresh; both used to be rejected by an --exp string match.
        self.adoptable([
            "thirdparty/rvc_env/bin/python", "run/rvc_step.py", "--speaker", "speaker",
            "--exp", "tf2hu_speaker_ft_6c4726c94384cbcf", "--attempt-id", "6c4726c94384cbcf",
            "--epochs", "40", "--save-every", "10", "--batch", "32", "--cache-gpu", "1",
            "--pretrain-g", "f0G48k.pth", "--pretrain-d", "f0D48k.pth"])
        self.assertEqual(rvc_retrain.check_adoption(self.active, "dataset")["dataset_hash"],
                         "dataset")

    def test_adoption_refuses_a_record_that_allowed_scratch_training(self):
        self.adoptable([
            "run/rvc_step.py", "--exp", "tf2hu_speaker_ft_6c4726c94384cbcf", "--allow-scratch",
            "--epochs", "40", "--save-every", "10", "--batch", "32", "--cache-gpu", "1",
            "--pretrain-g", "f0G48k.pth", "--pretrain-d", "f0D48k.pth"])
        with self.assertRaisesRegex(ValueError, "scratch"):
            rvc_retrain.check_adoption(self.active, "dataset")

    def test_adoption_refuses_a_pitch_extraction_change(self):
        self.adoptable([
            "run/rvc_step.py", "--exp", "tf2hu_speaker_ft_6c4726c94384cbcf",
            "--epochs", "40", "--save-every", "10", "--batch", "32", "--cache-gpu", "1",
            "--f0", "0", "--pretrain-g", "f0G48k.pth", "--pretrain-d", "f0D48k.pth"])
        with self.assertRaisesRegex(ValueError, "f0"):
            rvc_retrain.check_adoption(self.active, "dataset")

    def test_adoption_refuses_a_scratch_record_without_any_command(self):
        self.adoptable(None)
        with self.assertRaisesRegex(ValueError, "fine-tune"):
            rvc_retrain.check_adoption(self.active, "dataset")

    def test_adoption_refuses_a_different_recipe(self):
        self.adoptable([
            "run/rvc_step.py", "--exp", "tf2hu_speaker_ft_6c4726c94384cbcf",
            "--epochs", "200", "--save-every", "10", "--batch", "32", "--cache-gpu", "1",
            "--pretrain-g", "f0G48k.pth", "--pretrain-d", "f0D48k.pth"])
        with self.assertRaisesRegex(ValueError, "recipe"):
            rvc_retrain.check_adoption(self.active, "dataset")

    def test_training_identity_changes_on_parameter_or_dependency_bytes(self):
        dependency = self.root / "code.py"
        dependency.write_text("first")
        first = rvc_retrain.training_identity("dataset", {"epochs": 40}, [dependency])
        changed_params = rvc_retrain.training_identity("dataset", {"epochs": 41}, [dependency])
        dependency.write_text("second")
        changed_code = rvc_retrain.training_identity("dataset", {"epochs": 40}, [dependency])
        self.assertNotEqual(first, changed_params)
        self.assertNotEqual(first, changed_code)

    def test_training_command_binds_attempt_and_never_forces_fresh(self):
        command = rvc_retrain.candidate_training_command(
            "speaker", self.root / "dataset", self.root / "candidate",
            "identity", "dataset-hash")
        self.assertNotIn("--fresh", command)
        self.assertEqual(command[command.index("--attempt-id") + 1], "identity")
        self.assertEqual(command[command.index("--dataset-hash") + 1], "dataset-hash")

    def test_completed_candidate_with_old_identity_requires_migration(self):
        old = self.root / "_candidates" / "speaker" / "old-identity"
        old.mkdir(parents=True)
        (old / "model.pth").write_bytes(b"completed")
        (old / "provenance.txt").write_text(json.dumps({
            "model_hash": hashlib.sha256(b"completed").hexdigest(),
            "dataset_hash": "same-dataset",
            "training_identity": "old-identity",
            "training_parameters": rvc_retrain.PARAMETERS,
        }))
        with self.assertRaisesRegex(ValueError, "migration"):
            rvc_retrain.guard_identity_migration(
                self.root, "speaker", "new-identity", "same-dataset",
                rvc_retrain.PARAMETERS)

    def test_completed_experiment_without_candidate_provenance_requires_migration(self):
        identity = "a" * 64
        dataset_digest = "d" * 64
        logs, exports = self.root / "rvc-logs", self.root / "rvc-weights"
        experiment = logs / f"tf2hu_speaker_ft_{identity[:16]}"
        experiment.mkdir(parents=True)
        export = exports / f"{experiment.name}.pth"
        export.parent.mkdir(parents=True)
        export.write_bytes(b"finished model")
        (experiment / "attempt.json").write_text(json.dumps({
            "identity": identity, "dataset_hash": dataset_digest,
            "parameters": rvc_retrain.PARAMETERS, "config_hash": "c" * 64,
            "status": "complete", "export_hash": hashlib.sha256(
                b"finished model").hexdigest(),
        }))
        with self.assertRaisesRegex(ValueError, "experiment|migration"):
            rvc_retrain.guard_identity_migration(
                self.root, "speaker", "new-identity", dataset_digest,
                rvc_retrain.PARAMETERS, experiment_root=logs, export_root=exports)

    def test_experiment_completion_marker_with_bad_export_hash_fails_closed(self):
        identity = "b" * 64
        dataset_digest = "d" * 64
        logs, exports = self.root / "rvc-logs", self.root / "rvc-weights"
        experiment = logs / f"tf2hu_speaker_ft_{identity[:16]}"
        experiment.mkdir(parents=True)
        export = exports / f"{experiment.name}.pth"
        export.parent.mkdir(parents=True)
        export.write_bytes(b"changed model")
        (experiment / "attempt.json").write_text(json.dumps({
            "identity": identity, "dataset_hash": dataset_digest,
            "parameters": rvc_retrain.PARAMETERS, "config_hash": "c" * 64,
            "status": "complete", "export_hash": hashlib.sha256(
                b"original model").hexdigest(),
        }))
        with self.assertRaisesRegex(ValueError, "hash|ambiguous"):
            rvc_retrain.guard_identity_migration(
                self.root, "speaker", "new-identity", dataset_digest,
                rvc_retrain.PARAMETERS, experiment_root=logs, export_root=exports)

    def test_ambiguous_experiment_marker_is_not_treated_as_completion(self):
        logs = self.root / "rvc-logs"
        experiment = logs / "tf2hu_speaker_ft_aaaaaaaaaaaaaaaa"
        experiment.mkdir(parents=True)
        (experiment / "attempt.json").write_text(json.dumps({
            "identity": "b" * 64, "dataset_hash": "same-dataset",
            "parameters": rvc_retrain.PARAMETERS, "config_hash": "config",
            "status": "complete",
        }))
        with self.assertRaisesRegex(ValueError, "ambiguous"):
            rvc_retrain.guard_identity_migration(
                self.root, "speaker", "new-identity", "same-dataset",
                rvc_retrain.PARAMETERS, experiment_root=logs,
                export_root=self.root / "weights")

    def test_unmarked_historical_experiment_or_export_blocks_new_identity(self):
        logs = self.root / "historical-logs"
        exports = self.root / "historical-weights"
        experiment = logs / ("tf2hu_speaker_ft_" + "a" * 16)
        experiment.mkdir(parents=True)
        exports.mkdir()
        checkpoint = experiment / "G_10.pth"
        checkpoint.write_bytes(b"preserve partial checkpoint")
        arguments = (self.root, "speaker", "b" * 64, "c" * 64,
                     rvc_retrain.PARAMETERS)
        with self.assertRaisesRegex(ValueError, "unmarked|ambiguous"):
            rvc_retrain.guard_identity_migration(
                *arguments, experiment_root=logs, export_root=exports)
        self.assertEqual(checkpoint.read_bytes(), b"preserve partial checkpoint")
        self.assertFalse((experiment / "attempt.json").exists())

        checkpoint.unlink()
        experiment.rmdir()
        logs.rmdir()
        exported = exports / ("tf2hu_speaker_ft_" + "a" * 16 + ".pth")
        exported.write_bytes(b"preserve orphan export")
        with self.assertRaisesRegex(ValueError, "unmarked|ambiguous"):
            rvc_retrain.guard_identity_migration(
                *arguments, experiment_root=logs, export_root=exports)
        self.assertEqual(exported.read_bytes(), b"preserve orphan export")
        self.assertFalse(experiment.exists())

    def test_snapshot_exports_are_bound_to_their_marked_parent_experiment(self):
        logs = self.root / "snapshot-logs"
        exports = self.root / "snapshot-weights"
        name = "tf2hu_speaker_ft_" + "a" * 16
        experiment = logs / name
        experiment.mkdir(parents=True)
        exports.mkdir()
        final = exports / (name + ".pth")
        final.write_bytes(b"completed final export")
        snapshot = exports / (name + "_e10_s430.pth")
        snapshot.write_bytes(b"preserved intermediate export")
        marker = {"identity": "a" * 64, "dataset_hash": "c" * 64,
                  "parameters": rvc_retrain.PARAMETERS, "config_hash": "d" * 64,
                  "status": "complete", "export_hash": hashlib.sha256(final.read_bytes()).hexdigest()}
        (experiment / "attempt.json").write_text(json.dumps(marker))
        before = snapshot.read_bytes()
        try:
            rvc_retrain.guard_identity_migration(
                self.root, "speaker", "b" * 64, "e" * 64,
                rvc_retrain.PARAMETERS, experiment_root=logs, export_root=exports)
        except ValueError as error:
            self.fail(f"snapshot should bind to its marked parent experiment: {error}")
        self.assertEqual(snapshot.read_bytes(), before)

    def test_promotion_failure_restores_previous_model(self):
        original = Path.rename

        def interrupted(path, target):
            if "_candidates" in path.parts:
                raise OSError("interrupted promotion")
            return original(path, target)
        with patch.object(Path, "rename", interrupted):
            with self.assertRaisesRegex(OSError, "interrupted promotion"):
                self.run_candidate(self.pass_gate)
        self.assertEqual((self.active / "model.pth").read_bytes(), b"old")

    def test_recovery_proves_completed_export_and_last_run_pretrained_pair(self):
        rvc = self.root / "rvc"
        experiment = rvc / "logs/proof"
        experiment.mkdir(parents=True)
        weights = rvc / "assets/weights"
        weights.mkdir(parents=True)
        (weights / "proof.pth").write_bytes(b"candidate")
        (experiment / "filelist.txt").write_text("clip|feature|pitch|0\n")
        pretrained = rvc / "assets/pretrained_v2"
        pretrained.mkdir()
        for name in ("f0G48k.pth", "f0D48k.pth"):
            (pretrained / name).write_bytes(name.encode())
        settings = {"pretrainG": "assets/pretrained_v2/f0G48k.pth",
                    "pretrainD": "assets/pretrained_v2/f0D48k.pth",
                    "total_epoch": 40, "version": "v2", "sample_rate": "48k"}
        log = experiment / "train.log"
        log.write_text("stamp\tproof\tINFO\t" + repr(settings) + "\n"
                       "<All keys matched successfully>\n" * 2 +
                       "====> Epoch: 40\nTraining completed; saving the final model\n")
        evidence = rvc_retrain.recover_training_evidence(rvc, "proof", weights / "proof.pth")
        self.assertIn("pretrained", evidence)
        settings["pretrainG"] = ""
        with log.open("a") as handle:
            handle.write("stamp\tproof\tINFO\t" + repr(settings) + "\n")
        with self.assertRaisesRegex(ValueError, "pretrained|completed"):
            rvc_retrain.recover_training_evidence(rvc, "proof", weights / "proof.pth")

    def test_cli_dry_run_does_not_train_or_mutate_models(self):
        dataset = self.root / "datasets/speaker/train"
        dataset.mkdir(parents=True)
        (dataset / "clip.wav").write_bytes(b"audio")
        before = (self.active / "model.pth").read_bytes()
        with contextlib.redirect_stdout(io.StringIO()) as output:
            code = rvc_retrain.main(["speaker", "--dataset-root", str(dataset.parent.parent),
                                     "--model-root", str(self.root), "--dry-run"])
        self.assertEqual(code, 0)
        self.assertIn("speaker", output.getvalue())
        self.assertEqual((self.active / "model.pth").read_bytes(), before)
        self.assertFalse((self.root / "_candidates").exists())

    def test_changed_validator_rechecks_without_retraining(self):
        rvc_retrain.process_candidate("speaker", self.root, "identity", self.train,
                                      self.pass_gate, validation_identity="first")
        checks = []

        def changed(candidate):
            checks.append(candidate)
            return self.pass_gate(candidate)
        rvc_retrain.process_candidate("speaker", self.root, "identity", self.train,
                                      changed, validation_identity="second")
        self.assertEqual(self.trains, 1)
        self.assertEqual(len(checks), 1)

    def test_validation_identity_binds_asr_weights_and_runtime_versions(self):
        model = self.root / "model.bin"
        model.write_bytes(b"first-asr")
        first = rvc_retrain.validation_identity([model], {"faster-whisper": "1"})
        other_runtime = rvc_retrain.validation_identity([model], {"faster-whisper": "2"})
        model.write_bytes(b"different-asr")
        other_asr = rvc_retrain.validation_identity([model], {"faster-whisper": "1"})
        self.assertNotEqual(first, other_runtime)
        self.assertNotEqual(first, other_asr)

    def test_evaluation_environment_changes_validation_not_training_identity(self):
        dependency = self.root / "train.py"
        dependency.write_bytes(b"training code")
        training = rvc_retrain.training_identity("dataset", {"seed": 42}, [dependency])
        base = {}
        first = rvc_retrain.validation_identity(
            [dependency], {"seed": 42, "evaluation_environment":
                           rvc_retrain.evaluation_environment(base)})
        settings = {
            "CUDA_VISIBLE_DEVICES": "",
            "RVC_CUDA_GRAPH": "1",
            "RVC_CUDA_GRAPH_MAX_CACHE": "8",
            "PYTORCH_CUDA_ALLOC_CONF": "expandable_segments:True",
            "PYTORCH_ALLOC_CONF": "max_split_size_mb:128",
        }
        for name, value in settings.items():
            changed = {**base, name: value}
            identity = rvc_retrain.validation_identity(
                [dependency], {"seed": 42, "evaluation_environment":
                               rvc_retrain.evaluation_environment(changed)})
            self.assertNotEqual(first, identity, name)
            self.assertEqual(training, rvc_retrain.training_identity(
                "dataset", {"seed": 42}, [dependency]))
        self.assertNotEqual(rvc_retrain.evaluation_environment({}),
                            rvc_retrain.evaluation_environment({"CUDA_VISIBLE_DEVICES": ""}))

    def test_cuda_graph_executor_is_an_evaluation_dependency(self):
        deps = rvc_retrain.evaluation_dependencies([], self.root / "infer", root=self.root)
        self.assertIn(self.root / "thirdparty/rvc/tools/cuda_graph.py", deps)

    def test_repeated_same_weight_passes_update_metadata_without_backup_collision(self):
        for identity in ("first", "second", "third"):
            rvc_retrain.process_candidate("speaker", self.root, "identity", self.train,
                                          self.pass_gate, validation_identity=identity)
        self.assertEqual(self.trains, 1)
        current = json.loads((self.active / "provenance.txt").read_text())
        self.assertEqual(current["validation"]["validation_identity"], "third")
        self.assertFalse((self.root / "_retired_models").exists())

    def test_successful_retry_keeps_previous_rejection_in_history(self):
        def reject(candidate):
            return {"passed": False, "model_hash": hashlib.sha256(b"candidate").hexdigest(),
                    "gate": {"status": "FAIL", "reasons": ["below threshold"]}}
        self.run_candidate(reject)
        self.run_candidate(self.pass_gate)
        current = json.loads((self.active / "provenance.txt").read_text())
        self.assertTrue(current["validation"]["passed"])
        self.assertEqual(len(current["validation_history"]), 1)
        self.assertFalse(current["validation_history"][0]["passed"])

    def test_seed_adapter_bytes_are_in_evaluation_dependency_selection(self):
        adapter = self.root / "pipeline/rvc_seed.py"
        adapter.parent.mkdir()
        adapter.write_bytes(b"first adapter")
        deps = rvc_retrain.evaluation_dependencies([], self.root / "infer", root=self.root)
        for dependency in deps:
            if not dependency.exists():
                dependency.parent.mkdir(parents=True, exist_ok=True)
                dependency.write_bytes(b"dependency")
        first = rvc_retrain.validation_identity(deps, {"seed": 42})
        adapter.write_bytes(b"changed adapter")
        deps = rvc_retrain.evaluation_dependencies([], self.root / "infer", root=self.root)
        second = rvc_retrain.validation_identity(deps, {"seed": 42})
        self.assertIn(adapter, deps)
        self.assertNotEqual(first, second)


if __name__ == "__main__":
    unittest.main()
