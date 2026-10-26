"""Offline checks for the RVC step adapter (no torch, no GPU, no training)."""

import contextlib
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "run"))
import rvc_step


class RvcStepTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(dir=ROOT / "thirdparty" / "tmp")
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name)
        self.rvc = self.base / "rvc"
        (self.rvc / "configs" / "v2").mkdir(parents=True)
        (self.rvc / "train").mkdir()
        (self.rvc / "train" / "train.py").write_text("raise SystemExit(0)\n")
        (self.rvc / "configs" / "v2" / "48k.json").write_text(json.dumps({
            "data": {"sampling_rate": 48000, "training_files": "old"},
            "speaker_info": [{"id": 0, "name": "x"}],
            "version": "v2",
        }))
        original = rvc_step.RVC
        rvc_step.RVC = self.rvc
        self.addCleanup(setattr, rvc_step, "RVC", original)

    def test_prepare_experiment_copies_template_once(self):
        exp = self.base / "logs" / "tf2hu_scout"
        rvc_step.prepare_experiment(self.rvc, exp, "48k", "v2")
        data = json.loads((exp / "config.json").read_text())
        self.assertEqual(data["data"]["sampling_rate"], 48000)
        self.assertNotIn("speaker_info", data)
        self.assertEqual(data["train"]["log_interval"], 1)
        (exp / "config.json").write_text('{"sentinel": true, "train": {"log_interval": 200}}')
        rvc_step.prepare_experiment(self.rvc, exp, "48k", "v2")
        data = json.loads((exp / "config.json").read_text())
        self.assertTrue(data["sentinel"])
        self.assertEqual(data["train"]["log_interval"], 1)
        rvc_step.prepare_experiment(self.rvc, exp, "48k", "v2")
        self.assertEqual(json.loads((exp / "config.json").read_text()), data)

    def test_prepare_experiment_rejects_missing_template(self):
        with self.assertRaises(SystemExit):
            rvc_step.prepare_experiment(self.rvc, self.base / "logs" / "x", "40k", "v2")

    def test_parse_line_reads_both_locales_and_losses(self):
        state = {"epoch": 0, "g": "-", "d": "-"}
        self.assertEqual(rvc_step.parse_line(
            "[2026-10-25] | (0:00:01) 训练轮次：1 [50%]", state), 1)
        self.assertIsNone(rvc_step.parse_line("训练轮次：1 [99%]", state))
        self.assertEqual(rvc_step.parse_line(
            "loss_disc=1.500, loss_gen=2.250, loss_fm=0.1, loss_mel=3, loss_kl=4", state), None)
        self.assertEqual((state["g"], state["d"]), ("2.250", "1.500"))
        self.assertEqual(rvc_step.parse_line("====> 轮次：2 [2026] | (0:00:03)", state), 2)
        self.assertEqual(rvc_step.parse_line("Train Epoch: 7", state), 7)
        self.assertEqual(state["epoch"], 7)
        self.assertIsNone(rvc_step.parse_line("unrelated noise", state))

    def test_main_refuses_missing_dataset_and_non_rvc_checkout(self):
        out = self.base / "models" / "scout"
        dataset = self.base / "dataset" / "scout"
        (dataset / "train").mkdir(parents=True)
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            rvc_step.main(["--speaker", "scout", "--dataset", str(dataset),
                           "--output", str(out), "--rvc", str(self.rvc),
                           "--python", sys.executable])
        (dataset / "train" / "a.wav").write_bytes(b"RIFF")
        empty = self.base / "not-rvc"
        empty.mkdir()
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            rvc_step.main(["--speaker", "scout", "--dataset", str(dataset),
                           "--output", str(out), "--rvc", str(empty),
                           "--python", sys.executable])
        self.assertFalse(out.exists())


    def test_training_command_passes_pretrained_generator_and_discriminator(self):
        assets = self.rvc / "assets" / "pretrained_v2"
        assets.mkdir(parents=True)
        generator = assets / "f0G48k.pth"
        discriminator = assets / "f0D48k.pth"
        generator.write_bytes(b"g")
        discriminator.write_bytes(b"d")
        command, warnings = rvc_step.training_command(
            python=Path(sys.executable), exp="tf2hu_scout", rate="48k", f0=1,
            batch=32, gpus="0", epochs=40, save_every=10, cache_gpu=1,
            version="v2", rvc=self.rvc)
        self.assertEqual(command[:4], [sys.executable, "-m", "train.train", "-e"])
        self.assertEqual(command[command.index("-pg") + 1], str(generator))
        self.assertEqual(command[command.index("-pd") + 1], str(discriminator))
        self.assertEqual(command[command.index("-te") + 1], "40")
        self.assertEqual(command[command.index("-se") + 1], "10")
        self.assertEqual(warnings, [])

    def test_training_command_refuses_random_initialisation_by_default(self):
        with self.assertRaises(SystemExit) as caught:
            rvc_step.training_command(
                python=Path(sys.executable), exp="tf2hu_scout", rate="48k", f0=1,
                batch=32, gpus="0", epochs=40, save_every=10, cache_gpu=1,
                version="v2", rvc=self.rvc)
        self.assertIn("pretrained", str(caught.exception))

    def test_training_command_allows_scratch_only_when_asked_and_warns(self):
        command, warnings = rvc_step.training_command(
            python=Path(sys.executable), exp="tf2hu_scout", rate="48k", f0=1,
            batch=32, gpus="0", epochs=40, save_every=10, cache_gpu=1,
            version="v2", rvc=self.rvc, allow_scratch=True)
        self.assertNotIn("-pg", command)
        self.assertNotIn("-pd", command)
        self.assertEqual(len(warnings), 1)
        self.assertIn("pretrained", warnings[0])

    def test_training_command_accepts_explicit_pretrained_paths(self):
        generator = self.base / "customG.pth"
        discriminator = self.base / "customD.pth"
        generator.write_bytes(b"g")
        discriminator.write_bytes(b"d")
        command, warnings = rvc_step.training_command(
            python=Path(sys.executable), exp="tf2hu_scout", rate="48k", f0=1,
            batch=32, gpus="0", epochs=40, save_every=10, cache_gpu=1,
            version="v2", rvc=self.rvc,
            pretrain_g=generator, pretrain_d=discriminator)
        self.assertEqual(command[command.index("-pg") + 1], str(generator))
        self.assertEqual(command[command.index("-pd") + 1], str(discriminator))
        self.assertEqual(warnings, [])

    def test_effective_batch_shrinks_only_for_small_corpora(self):
        self.assertEqual(rvc_step.effective_batch(8, 32), 4)
        self.assertEqual(rvc_step.effective_batch(21, 32), 5)
        self.assertEqual(rvc_step.effective_batch(60, 32), 15)
        self.assertEqual(rvc_step.effective_batch(119, 32), 29)
        self.assertEqual(rvc_step.effective_batch(1256, 32), 32)
        self.assertEqual(rvc_step.effective_batch(3, 32), 4)

    def test_new_attempt_is_marked_and_matching_checkpoint_pair_resumes(self):
        exp = self.base / "logs" / "new"
        params = {"epochs": 40, "batch": 32, "rate": "48k"}
        mode = rvc_step.prepare_training_attempt(
            exp, identity="identity", dataset_hash="dataset", parameters=params,
            config_hash="config")
        self.assertEqual(mode, "fresh")
        marker = json.loads((exp / "attempt.json").read_text())
        self.assertEqual(marker["identity"], "identity")
        (exp / "G_10.pth").write_bytes(b"g")
        (exp / "D_10.pth").write_bytes(b"d")
        self.assertEqual(rvc_step.prepare_training_attempt(
            exp, identity="identity", dataset_hash="dataset", parameters=params,
            config_hash="config"), "resume")
        self.assertEqual((exp / "G_10.pth").read_bytes(), b"g")
        self.assertEqual((exp / "D_10.pth").read_bytes(), b"d")

    def test_attempt_mismatch_or_incomplete_pair_fails_without_writes(self):
        exp = self.base / "logs" / "guarded"
        exp.mkdir(parents=True)
        (exp / "G_10.pth").write_bytes(b"g")
        before = (exp / "G_10.pth").read_bytes()
        with self.assertRaisesRegex(ValueError, "marker|attempt"):
            rvc_step.prepare_training_attempt(
                exp, identity="identity", dataset_hash="dataset",
                parameters={"epochs": 40}, config_hash="config")
        self.assertEqual((exp / "G_10.pth").read_bytes(), before)
        self.assertFalse((exp / "attempt.json").exists())

        exp2 = self.base / "logs" / "pair"
        rvc_step.prepare_training_attempt(
            exp2, identity="identity", dataset_hash="dataset",
            parameters={"epochs": 40}, config_hash="config")
        (exp2 / "G_10.pth").write_bytes(b"g")
        with self.assertRaisesRegex(ValueError, "pair|checkpoint"):
            rvc_step.prepare_training_attempt(
                exp2, identity="identity", dataset_hash="dataset",
                parameters={"epochs": 40}, config_hash="config")
        self.assertEqual((exp2 / "G_10.pth").read_bytes(), b"g")

    def test_main_rejects_wrong_attempt_before_mutating_experiment_or_output(self):
        dataset = self.base / "dataset" / "scout"
        (dataset / "train").mkdir(parents=True)
        (dataset / "train" / "clip.wav").write_bytes(b"audio")
        exp = self.rvc / "logs" / "guarded"
        rvc_step.prepare_training_attempt(
            exp, identity="identity", dataset_hash="dataset",
            parameters={"epochs": 40}, config_hash="not-the-config")
        config = exp / "config.json"
        config.write_text('{"version":"old"}')
        generator, discriminator = exp / "G_10.pth", exp / "D_10.pth"
        generator.write_bytes(b"g")
        discriminator.write_bytes(b"d")
        before = {path.name: path.read_bytes() for path in exp.iterdir()}
        out = self.base / "models" / "scout"
        with self.assertRaisesRegex(ValueError, "mismatch"):
            rvc_step.main([
                "--speaker", "scout", "--dataset", str(dataset), "--output", str(out),
                "--rvc", str(self.rvc), "--python", sys.executable,
                "--exp", "guarded", "--attempt-id", "identity",
                "--dataset-hash", "dataset", "--attempt-parameters", '{"epochs":40}',
            ])
        self.assertEqual({path.name: path.read_bytes() for path in exp.iterdir()}, before)
        self.assertFalse(out.exists())

    def test_attempt_config_and_parameters_must_match(self):
        exp = self.base / "logs" / "mismatch"
        args = dict(identity="identity", dataset_hash="dataset",
                    parameters={"epochs": 40}, config_hash="config")
        rvc_step.prepare_training_attempt(exp, **args)
        (exp / "G_10.pth").write_bytes(b"g")
        (exp / "D_10.pth").write_bytes(b"d")
        for changes in ({"config_hash": "changed"},
                        {"parameters": {"epochs": 41}}):
            with self.subTest(changes=changes), self.assertRaisesRegex(ValueError, "mismatch"):
                rvc_step.prepare_training_attempt(exp, **(args | changes))

    def test_checkpoint_records_require_complete_rvc_schema_and_matching_iterations(self):
        class Tensor:
            def __init__(self, shape):
                self.shape = shape

        def record(step, keys):
            return {"model": {key: Tensor(shape) for key, shape in keys.items()},
                    "iteration": step, "learning_rate": 0.0001,
                    "optimizer": {"state": {}, "param_groups": []}}

        schema = {"weight": (2, 3), "bias": (2,)}
        generator, discriminator = record(5, schema), record(5, schema)
        rvc_step.validate_checkpoint_pair_records(
            generator, discriminator, schema, schema)
        with self.assertRaisesRegex(ValueError, "iteration"):
            rvc_step.validate_checkpoint_pair_records(
                generator, record(4, schema), schema, schema)
        corrupt = record(5, {"weight": (2, 3)})
        with self.assertRaisesRegex(ValueError, "keys"):
            rvc_step.validate_checkpoint_pair_records(
                corrupt, discriminator, schema, schema)
        corrupt = record(5, schema)
        del corrupt["optimizer"]
        with self.assertRaisesRegex(ValueError, "optimizer"):
            rvc_step.validate_checkpoint_record(corrupt, schema, "generator")

    def test_checkpoint_validator_subprocess_is_injectable_and_cpu_only(self):
        exp = self.base / "logs" / "valid"
        exp.mkdir(parents=True)
        for kind in ("G", "D"):
            (exp / f"{kind}_10.pth").write_bytes(b"checkpoint fixture")
        calls = []

        def runner(command, **kwargs):
            calls.append((command, kwargs))
            return rvc_step.subprocess.CompletedProcess(command, 0, "", "")

        rvc_step.validate_checkpoint_pair(
            exp, python=Path(sys.executable), rvc=self.rvc, experiment="valid",
            rate="48k", version="v2", f0=1, batch=8, epochs=40, runner=runner)
        command, kwargs = calls[0]
        self.assertEqual(command[0], sys.executable)
        self.assertEqual(kwargs["env"]["CUDA_VISIBLE_DEVICES"], "")
        self.assertIn("weights_only", command[2])

    def test_unloadable_nonempty_pair_fails_before_any_experiment_or_output_writes(self):
        dataset = self.base / "dataset" / "scout"
        (dataset / "train").mkdir(parents=True)
        (dataset / "train" / "clip.wav").write_bytes(b"audio")
        exp = self.rvc / "logs" / "badpair"
        config_hash = rvc_step.experiment_config_hash(self.rvc, exp, "48k", "v2")
        params = {"epochs": 40}
        rvc_step.prepare_training_attempt(
            exp, identity="identity", dataset_hash="dataset", parameters=params,
            config_hash=config_hash)
        rvc_step.prepare_experiment(self.rvc, exp, "48k", "v2")
        (exp / "G_10.pth").write_bytes(b"not a torch checkpoint")
        (exp / "D_10.pth").write_bytes(b"also corrupt")
        before = {path.name: path.read_bytes() for path in exp.iterdir()}
        out = self.base / "models" / "scout"
        failed = rvc_step.subprocess.CompletedProcess([], 1, "", "state key mismatch")
        with patch.object(rvc_step.subprocess, "run", return_value=failed), \
                self.assertRaisesRegex(ValueError, "checkpoint validation failed"):
            rvc_step.main([
                "--speaker", "scout", "--dataset", str(dataset), "--output", str(out),
                "--rvc", str(self.rvc), "--python", sys.executable, "--exp", "badpair",
                "--attempt-id", "identity", "--dataset-hash", "dataset",
                "--attempt-parameters", json.dumps(params),
            ])
        self.assertEqual({path.name: path.read_bytes() for path in exp.iterdir()}, before)
        self.assertFalse(out.exists())

    def test_unknown_attempt_status_refuses_without_writes(self):
        exp = self.base / "logs" / "unknown-status"
        arguments = dict(identity="identity", dataset_hash="dataset",
                         parameters={"epochs": 40}, config_hash="config")
        rvc_step.prepare_training_attempt(exp, **arguments)
        marker_path = exp / "attempt.json"
        marker = json.loads(marker_path.read_text())
        marker["status"] = "failed"
        marker_path.write_text(json.dumps(marker))
        before = {p.name: p.read_bytes() for p in exp.iterdir()}
        with self.assertRaisesRegex(ValueError, "status|ambiguous"):
            rvc_step.prepare_training_attempt(exp, **arguments)
        self.assertEqual({p.name: p.read_bytes() for p in exp.iterdir()}, before)

    def test_completed_attempt_reuses_export_instead_of_training_again(self):
        exp = self.base / "logs" / "completed"
        weight = self.base / "weights.pth"
        args = dict(identity="identity", dataset_hash="dataset",
                    parameters={"epochs": 40}, config_hash="config",
                    export_path=weight)
        self.assertEqual(rvc_step.prepare_training_attempt(exp, **args), "fresh")
        weight.write_bytes(b"final")
        rvc_step.complete_training_attempt(exp, weight)
        self.assertEqual(rvc_step.prepare_training_attempt(exp, **args), "complete")
        self.assertEqual(weight.read_bytes(), b"final")

    def test_export_required_for_completion(self):
        weight = self.base / "missing.pth"
        with self.assertRaisesRegex(SystemExit, "without exporting"):
            rvc_step.require_exported_weight(weight)
        weight.write_bytes(b"weight")
        self.assertEqual(rvc_step.require_exported_weight(weight), weight)

if __name__ == "__main__":
    unittest.main()
