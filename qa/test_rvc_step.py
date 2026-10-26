"""Offline checks for the RVC step adapter (no torch, no GPU, no training)."""

import contextlib
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest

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

if __name__ == "__main__":
    unittest.main()
