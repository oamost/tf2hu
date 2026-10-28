"""Offline checks for the RVC step adapter (no torch, no GPU, no training)."""

import ast
import contextlib
import io
import json
import math
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
import wave

import av
import numpy

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "run"))
import rvc_step


def write_pcm16_wav(path, frames, rate=48000):
    with wave.open(str(path), "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(rate)
        handle.writeframes(numpy.zeros(frames, dtype="<i2").tobytes())
    return path


def write_float32_wav(path, frames, rate=48000):
    """Encode a real IEEE-float WAV with PyAV (no hand-written RIFF parser)."""
    container = av.open(str(path), "w")
    stream = container.add_stream("pcm_f32le", rate=rate)
    stream.layout = "mono"
    frame = av.AudioFrame.from_ndarray(
        numpy.zeros((1, frames), dtype=numpy.float32), format="flt", layout="mono")
    frame.sample_rate = rate
    for packet in stream.encode(frame):
        container.mux(packet)
    for packet in stream.encode(None):
        container.mux(packet)
    container.close()
    return path


def write_wav_for_length(path, target, hop_length=480, rate=48000):
    """Create a real PCM16 WAV whose measured sampler length is ``target``."""
    frames = max(1, target * 3 * hop_length // 2)
    for _ in range(20):
        write_pcm16_wav(path, frames, rate=rate)
        actual = rvc_step.sampler_length(path, hop_length)
        if actual == target:
            return frames
        frames = max(1, frames + (target - actual) * 3 * hop_length // 2)
    raise AssertionError(f"could not hit sampler length {target}")


def expected_rows(gt_frames, sample_rate=48000):
    frames16 = math.ceil(gt_frames * 16000 / sample_rate)
    return frames16, (frames16 - 400) // 320 + 1, frames16 // 160 + 1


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
            "data": {"sampling_rate": 48000, "hop_length": 480, "training_files": "old"},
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

    # --- T6.50 product reconciliation -------------------------------------

    def make_products(self, exp, names, *, version="v2", f0=True,
                      lengths=None, frames=None):
        """Create a fully consistent real-WAV product set.

        ``lengths`` maps a slice name to RVC's sampler length (bytes //
        (3 * hop)); the gt frame count and every downstream row count are
        derived from it, so the fixture obeys the upstream relations instead
        of hard-coded numbers.
        """
        exp = Path(exp)
        dirs = {
            "gt": exp / "0_gt_wavs",
            "wav16": exp / "1_16k_wavs",
            "features": exp / rvc_step.FEATURE_DIRECTORIES[version],
            "f0a": exp / rvc_step.F0_COARSE_DIR,
            "f0b": exp / rvc_step.F0_NSF_DIR,
        }
        for directory in dirs.values():
            directory.mkdir(parents=True, exist_ok=True)
        lengths = lengths or {}
        frames = frames or {}
        width = rvc_step.FEATURE_WIDTHS[version]
        for name in names:
            gt_frames = frames.get(name)
            if gt_frames is None:
                target = lengths.get(name, 150)
                gt_frames = write_wav_for_length(
                    dirs["gt"] / f"{name}.wav", target)
            else:
                write_pcm16_wav(dirs["gt"] / f"{name}.wav", gt_frames)
            frames16, feature_rows, f0_rows = expected_rows(gt_frames)
            write_pcm16_wav(dirs["wav16"] / f"{name}.wav", frames16,
                            rate=16000)
            numpy.save(dirs["features"] / f"{name}.npy",
                       numpy.zeros((feature_rows, width), dtype=numpy.float32))
            if f0:
                numpy.save(dirs["f0a"] / f"{name}.wav.npy",
                           numpy.ones(f0_rows, dtype=numpy.int64))
                numpy.save(dirs["f0b"] / f"{name}.wav.npy",
                           numpy.ones(f0_rows, dtype=numpy.float32))
        return dirs

    def reconcile(self, exp, **overrides):
        arguments = {"version": "v2", "f0": True, "hop_length": 480,
                     "sample_rate": 48000, "path_base": str(exp)}
        arguments.update(overrides)
        return rvc_step.reconcile_training_products(exp, **arguments)

    def problem_codes(self, exp, **overrides):
        with self.assertRaises(rvc_step.TrainingProductError) as raised:
            self.reconcile(exp, **overrides)
        return {item["code"] for item in raised.exception.problems}

    def test_sampler_length_uses_actual_bytes_not_frame_count(self):
        pcm = write_pcm16_wav(self.base / "pcm.wav", 72000)
        floating = write_float32_wav(self.base / "float.wav", 72000)
        self.assertGreater(floating.stat().st_size, pcm.stat().st_size)
        self.assertEqual(rvc_step.sampler_length(pcm, 480), 100)
        self.assertEqual(rvc_step.sampler_length(floating, 480), 200)
        self.assertIsNone(rvc_step.sampler_bucket(100)[0])
        self.assertEqual(rvc_step.sampler_bucket(200)[0], 0)
        self.assertEqual(
            rvc_step.sampler_length(floating, 480),
            floating.stat().st_size // (3 * 480))

    def test_sampler_boundaries_use_measured_bytes(self):
        cases = ((100, None, "length<=100"), (101, 0, None),
                 (200, 0, None), (201, 1, None),
                 (900, 7, None), (901, None, "length>900"))
        for length, expected_bucket, expected_reason in cases:
            path = self.base / f"boundary_{length}.wav"
            path.write_bytes(b"\0" * (length * 3 * 480))
            self.assertEqual(rvc_step.sampler_length(path, 480), length)
            bucket, reason = rvc_step.sampler_bucket(length)
            self.assertEqual(bucket, expected_bucket, length)
            self.assertEqual(reason, expected_reason, length)
        with self.assertRaises(ValueError):
            rvc_step.sampler_length(self.base / "absent.wav", 480)
        with self.assertRaises(ValueError):
            rvc_step.sampler_bucket(150, (100, 100))

    def test_missing_feature_or_f0_fails(self):
        exp = self.base / "exp"
        dirs = self.make_products(exp, ("a_1", "b_1"))
        (dirs["features"] / "b_1.npy").unlink()
        self.assertIn("missing_feature", self.problem_codes(exp))
        self.make_products(exp, ("b_1",))
        for directory in ("f0a", "f0b"):
            (dirs[directory] / "b_1.wav.npy").unlink()
        self.assertIn("missing_f0", self.problem_codes(exp))

    def test_orphan_feature_is_detected(self):
        exp = self.base / "exp"
        dirs = self.make_products(exp, ("a_1",))
        numpy.save(dirs["features"] / "orphan.npy",
                   numpy.zeros((3, 768), dtype=numpy.float32))
        codes = self.problem_codes(exp, read_filelist=False)
        self.assertIn("orphan_feature", codes)
        self.assertNotIn("missing_feature", codes)

    def test_malformed_feature_arrays_fail(self):
        exp = self.base / "exp"
        dirs = self.make_products(exp, ("a_1",))
        feature = dirs["features"] / "a_1.npy"
        cases = {
            "wrong width": numpy.zeros((4, 256), dtype=numpy.float32),
            "wrong rank": numpy.zeros(4, dtype=numpy.float32),
            "empty rows": numpy.zeros((0, 768), dtype=numpy.float32),
            "wrong dtype": numpy.zeros((4, 768), dtype=numpy.int64),
        }
        for label, array in cases.items():
            with self.subTest(label=label):
                numpy.save(feature, array)
                self.assertIn("invalid_feature",
                              self.problem_codes(exp, read_filelist=False))
        feature.write_bytes(b"not an npy file")
        self.assertIn("invalid_feature",
                      self.problem_codes(exp, read_filelist=False))
        numpy.save(feature, numpy.zeros((4, 768), dtype=numpy.float32))
        numpy.save(dirs["f0b"] / "a_1.wav.npy",
                   numpy.ones(5, dtype=numpy.float32))
        self.assertIn("invalid_f0",
                      self.problem_codes(exp, read_filelist=False))
        numpy.save(dirs["f0b"] / "a_1.wav.npy",
                   numpy.ones(4, dtype=numpy.float32))
        numpy.save(dirs["f0a"] / "a_1.wav.npy",
                   numpy.ones(4, dtype=numpy.float32))
        self.assertIn("invalid_f0",
                      self.problem_codes(exp, read_filelist=False))

    def test_complete_subset_filelist_is_unchanged_and_short_rows_stay(self):
        exp = self.base / "exp"
        lengths = {"short_1": 100, "ok_1": 150}
        dirs = self.make_products(exp, ("short_1", "ok_1"), lengths=lengths)
        rows = rvc_step.planned_filelist_rows(exp, "v2", f0=True)
        self.assertEqual(len(rows), 2)
        self.assertEqual(rvc_step.write_filelist(exp, "v2", f0=True, rows=rows), 2)
        expected = "\n".join([
            f"{dirs['gt']}/ok_1.wav|{dirs['features']}/ok_1.npy|"
            f"{dirs['f0a']}/ok_1.wav.npy|{dirs['f0b']}/ok_1.wav.npy|0",
            f"{dirs['gt']}/short_1.wav|{dirs['features']}/short_1.npy|"
            f"{dirs['f0a']}/short_1.wav.npy|{dirs['f0b']}/short_1.wav.npy|0",
        ]) + "\n"
        self.assertEqual((exp / "filelist.txt").read_text(), expected)
        evidence = self.reconcile(exp, filelist_rows=rows)
        self.assertEqual(evidence["filelist"]["missing"], [])
        expected_vectors = sum(
            expected_rows(length * 3 * 480 // 2)[1]
            for length in lengths.values())
        self.assertEqual(evidence["retrieval"]["feature_npys"], 2)
        self.assertEqual(evidence["retrieval"]["vectors"], expected_vectors)
        short = next(item for item in evidence["slices"]
                     if item["name"] == "short_1")
        self.assertEqual(short["filelist"], True)
        self.assertEqual(short["sampler_status"], "excluded")
        self.assertEqual(short["sampler_reason"], "length<=100")
        self.assertEqual(evidence["sampler"]["accepted"], 1)
        self.assertEqual(evidence["exclusions"], [])

    def test_no_effective_sampler_rows_fails_honestly(self):
        exp = self.base / "exp"
        self.make_products(exp, ("a_1", "b_1"),
                           lengths={"a_1": 100, "b_1": 90})
        rows = rvc_step.planned_filelist_rows(exp, "v2", f0=True)
        self.assertEqual(len(rows), 2)
        self.assertIn("no_effective_sampler_rows",
                      self.problem_codes(exp, filelist_rows=rows))

    def test_f0_disabled_v1_uses_feature256_and_three_field_rows(self):
        exp = self.base / "exp"
        dirs = self.make_products(exp, ("a_1", "b_1"), version="v1", f0=False)
        self.assertTrue((dirs["features"] / "a_1.npy").is_file())
        rows = rvc_step.planned_filelist_rows(exp, "v1", f0=False)
        self.assertEqual(len(rows), 2)
        self.assertTrue(all(len(row.split("|")) == 3 for row in rows))
        evidence = self.reconcile(exp, version="v1", f0=False,
                                  filelist_rows=rows)
        self.assertEqual(evidence["sampler"]["accepted"], 2)
        feature_rows = expected_rows(150 * 3 * 480 // 2)[1]
        self.assertEqual(evidence["retrieval"]["vectors"], 2 * feature_rows)
        self.assertEqual(evidence["products"]["counts"]["f0_coarse"], 0)

    def test_historical_local_log_is_an_unverified_exclusion(self):
        exp = self.base / "exp"
        dirs = self.make_products(exp, ("a_1", "b_1"))
        for directory in ("f0a", "f0b"):
            (dirs[directory] / "b_1.wav.npy").unlink()
        (exp / "extract_f0_feature.log").write_text(
            "All pitch values are zero; this audio is unusable and will be "
            f"skipped: {dirs['wav16']}/b_1.wav\n")
        rows = rvc_step.planned_filelist_rows(exp, "v2", f0=True)
        self.assertEqual(len(rows), 1)
        codes = self.problem_codes(exp, filelist_rows=rows)
        self.assertIn("unverified_exclusion", codes)
        self.assertNotIn("missing_f0", codes)

    def test_foreign_unvoiced_log_does_not_justify_missing_f0(self):
        exp = self.base / "exp"
        dirs = self.make_products(exp, ("a_1", "b_1"))
        for directory in ("f0a", "f0b"):
            (dirs[directory] / "b_1.wav.npy").unlink()
        (exp / "extract_f0_feature.log").write_text(
            "All pitch values are zero; this audio is unusable and will be "
            "skipped: /outside/1_16k_wavs/b_1.wav\n")
        rows = rvc_step.planned_filelist_rows(exp, "v2", f0=True)
        self.assertIn("missing_f0", self.problem_codes(exp, filelist_rows=rows))
        evidence = rvc_step.capture_unvoiced_evidence(
            exp, 0, rvc_step.snapshot_unvoiced_sources(exp))
        self.assertEqual(evidence, {})
        codes = self.problem_codes(exp, filelist_rows=rows,
                                   unvoiced_evidence=evidence)
        self.assertIn("unverified_exclusion", codes)
        self.assertNotIn("missing_f0", codes)

    def test_current_extraction_evidence_accepts_an_unvoiced_skip(self):
        exp = self.base / "exp"
        dirs = self.make_products(exp, ("a_1", "b_1"))
        for directory in ("f0a", "f0b"):
            (dirs[directory] / "b_1.wav.npy").unlink()
        log = exp / "extract_f0_feature.log"
        log.write_text("header\n")
        offset = log.stat().st_size
        snapshot = rvc_step.snapshot_unvoiced_sources(exp)
        with open(log, "a", encoding="utf-8") as handle:
            handle.write(
                "All pitch values are zero; this audio is unusable and will be "
                f"skipped: {dirs['wav16']}/b_1.wav\n")
        evidence = rvc_step.capture_unvoiced_evidence(exp, offset, snapshot)
        self.assertIn("b_1", evidence)
        self.assertEqual(evidence["b_1"]["log_offset"], offset)
        rows = rvc_step.planned_filelist_rows(exp, "v2", f0=True)
        products = self.reconcile(exp, filelist_rows=rows,
                                  unvoiced_evidence=evidence)
        self.assertEqual([item["name"] for item in products["exclusions"]],
                         ["b_1"])
        self.assertEqual(products["exclusions"][0]["reason"], "unvoiced-f0")
        self.assertIn("current-run log_offset=",
                      products["exclusions"][0]["evidence"])
        self.assertEqual(products["retrieval"]["not_in_filelist"], ["b_1"])
        self.assertIn("b_1", products["retrieval"]["rows_by_feature"])

    def test_tampered_or_foreign_current_evidence_fails_closed(self):
        exp = self.base / "exp"
        dirs = self.make_products(exp, ("a_1", "b_1"))
        for directory in ("f0a", "f0b"):
            (dirs[directory] / "b_1.wav.npy").unlink()
        log = exp / "extract_f0_feature.log"
        log.write_text(
            "All pitch values are zero; this audio is unusable and will be "
            f"skipped: {dirs['wav16']}/b_1.wav\n")
        captured = rvc_step.capture_unvoiced_evidence(
            exp, 0, rvc_step.snapshot_unvoiced_sources(exp))
        rows = rvc_step.planned_filelist_rows(exp, "v2", f0=True)
        tampered = {key: dict(value) for key, value in captured.items()}
        tampered["b_1"]["sha256"] = "0" * 64
        self.assertIn(
            "unverified_exclusion",
            self.problem_codes(exp, filelist_rows=rows,
                               unvoiced_evidence=tampered))
        foreign = {key: dict(value) for key, value in captured.items()}
        foreign["b_1"]["path"] = "/outside/1_16k_wavs/b_1.wav"
        self.assertIn(
            "unverified_exclusion",
            self.problem_codes(exp, filelist_rows=rows,
                                unvoiced_evidence=foreign))

    def test_extraction_skip_rejects_same_size_source_changed_after_extraction(self):
        exp = self.base / "changed-during-extraction"
        dirs = self.make_products(exp, ("a_1", "b_1"))
        for directory in ("f0a", "f0b"):
            (dirs[directory] / "b_1.wav.npy").unlink()
        source = dirs["wav16"] / "b_1.wav"
        log = exp / "extract_f0_feature.log"
        log.write_text("header\n")
        offset = log.stat().st_size
        snapshot = rvc_step.snapshot_unvoiced_sources(exp)
        with open(log, "a", encoding="utf-8") as handle:
            handle.write(
                "All pitch values are zero; this audio is unusable and will be "
                f"skipped: {source}\n")
        original = source.read_bytes()
        source.write_bytes(original[:-1] + bytes([original[-1] ^ 1]))
        self.assertEqual(source.stat().st_size, len(original))

        captured = rvc_step.capture_unvoiced_evidence(exp, offset, snapshot)
        self.assertEqual(captured["b_1"]["reason"],
                         "source bytes changed during F0 extraction")
        self.assertNotEqual(captured["b_1"]["expected_sha256"],
                            captured["b_1"]["observed_sha256"])
        with self.assertRaises(rvc_step.TrainingProductError) as raised:
            self.reconcile(
                exp, filelist_rows=rvc_step.planned_filelist_rows(exp, "v2"),
                unvoiced_evidence=captured)
        problem = next(item for item in raised.exception.problems
                       if item["code"] == "unverified_exclusion")
        self.assertIn("source bytes changed during F0 extraction", problem["detail"])
        self.assertIn(captured["b_1"]["expected_sha256"], problem["detail"])
        self.assertIn(captured["b_1"]["observed_sha256"], problem["detail"])

    def test_extraction_skip_evidence_fails_closed_on_source_set_change(self):
        exp = self.base / "source-set-changed"
        dirs = self.make_products(exp, ("a_1", "b_1"))
        log = exp / "extract_f0_feature.log"
        log.write_text("header\n")
        offset = log.stat().st_size
        snapshot = rvc_step.snapshot_unvoiced_sources(exp)
        with open(log, "a", encoding="utf-8") as handle:
            handle.write(
                "All pitch values are zero; this audio is unusable and will be "
                f"skipped: {dirs['wav16']}/a_1.wav\n")
        write_pcm16_wav(dirs["wav16"] / "new.wav", 150 * 240, rate=16000)

        evidence = rvc_step.capture_unvoiced_evidence(exp, offset, snapshot)
        self.assertEqual(evidence["a_1"]["reason"],
                         "source set changed during F0 extraction")

    def test_main_refuses_incomplete_reused_products_before_writing_or_training(self):
        dataset = self.base / "dataset" / "scout"
        (dataset / "train").mkdir(parents=True)
        (dataset / "train" / "clip.wav").write_bytes(b"audio")
        exp = self.rvc / "logs" / "tx"
        dirs = self.make_products(exp, ("a_1", "b_1"))
        (dirs["features"] / "b_1.npy").unlink()
        filelist = exp / "filelist.txt"
        filelist.write_text("previously-valid\n")
        out = self.base / "models" / "scout"
        with patch.object(rvc_step, "stream") as stream:
            with self.assertRaisesRegex(SystemExit, "missing_feature"):
                rvc_step.main([
                    "--speaker", "scout", "--dataset", str(dataset),
                    "--output", str(out), "--rvc", str(self.rvc),
                    "--python", sys.executable, "--exp", "tx",
                    "--reuse-features"])
            stream.assert_not_called()
        self.assertEqual(filelist.read_text(), "previously-valid\n")
        self.assertFalse(out.exists())

    # --- M1: decode real WAV bytes, never trust a plausible size ----------

    def test_plausible_size_garbage_gt_and_16k_wavs_are_rejected(self):
        for label, directory, code in (
                ("gt", "gt", "invalid_gt_wav"),
                ("16k", "wav16", "invalid_16k_wav")):
            with self.subTest(label=label):
                exp = self.base / f"garbage-{label}"
                dirs = self.make_products(exp, ("a_1",))
                target = dirs[directory] / "a_1.wav"
                target.write_bytes(b"g" * target.stat().st_size)
                self.assertIn(code, self.problem_codes(exp))

    def test_wrong_rate_and_truncated_wavs_are_rejected(self):
        exp = self.base / "wrong-rate"
        dirs = self.make_products(exp, ("a_1",))
        write_pcm16_wav(dirs["gt"] / "a_1.wav", 108000, rate=16000)
        self.assertIn("invalid_gt_wav", self.problem_codes(exp))

        exp = self.base / "truncated"
        dirs = self.make_products(exp, ("a_1",))
        target = dirs["gt"] / "a_1.wav"
        data = target.read_bytes()
        target.write_bytes(data[:len(data) // 2])
        codes = self.problem_codes(exp)
        self.assertTrue(
            codes & {"invalid_gt_wav", "duration_mismatch",
                     "feature_shape_mismatch"}, codes)

    def test_float32_wavs_are_decoded_and_sampled_by_actual_bytes(self):
        exp = self.base / "float"
        dirs = self.make_products(exp, ("a_1",))
        gt_frames = 54000  # float32 bytes / 1440 == 150
        write_float32_wav(dirs["gt"] / "a_1.wav", gt_frames)
        frames16, feature_rows, f0_rows = expected_rows(gt_frames)
        write_float32_wav(dirs["wav16"] / "a_1.wav", frames16, rate=16000)
        numpy.save(dirs["features"] / "a_1.npy",
                   numpy.zeros((feature_rows, 768), dtype=numpy.float32))
        numpy.save(dirs["f0a"] / "a_1.wav.npy",
                   numpy.ones(f0_rows, dtype=numpy.int64))
        numpy.save(dirs["f0b"] / "a_1.wav.npy",
                   numpy.ones(f0_rows, dtype=numpy.float32))
        evidence = self.reconcile(exp)
        entry = evidence["slices"][0]
        self.assertEqual(entry["gt_sample_rate"], 48000)
        self.assertEqual(entry["wav16_frames"], frames16)
        self.assertEqual(entry["wav16_sample_rate"], 16000)
        self.assertEqual(entry["sampler_status"], "accepted")
        self.assertEqual(
            entry["sampler_length"],
            (dirs["gt"] / "a_1.wav").stat().st_size // (3 * 480))

    # --- M2: full paths, and evidence bound to current extraction ----------

    def test_foreign_filelist_path_is_rejected(self):
        exp = self.base / "foreign"
        self.make_products(exp, ("a_1", "b_1"))
        rows = rvc_step.planned_filelist_rows(exp, "v2", f0=True)
        foreign_fields = {
            0: "/outside/0_gt_wavs/a_1.wav",
            1: "/outside/3_feature768/a_1.npy",
            2: "/outside/2a_f0/a_1.wav.npy",
            3: "/outside/2b-f0nsf/a_1.wav.npy",
        }
        for index, foreign in foreign_fields.items():
            with self.subTest(field=index):
                changed = list(rows)
                parts = changed[0].split("|")
                parts[index] = foreign
                changed[0] = "|".join(parts)
                codes = self.problem_codes(exp, filelist_rows=changed)
                self.assertIn("foreign_filelist_path", codes)
                self.assertNotIn("filelist_missing_row", codes)

    def test_non_wav_container_with_wav_suffix_is_rejected(self):
        exp = self.base / "disguised"
        dirs = self.make_products(exp, ("a_1",))
        target = dirs["gt"] / "a_1.wav"
        try:
            container = av.open(str(target), "w", format="flac")
            stream = container.add_stream("flac", rate=48000)
            stream.layout = "mono"
            frame = av.AudioFrame.from_ndarray(
                numpy.zeros((1, 108000), dtype=numpy.float32),
                format="flt", layout="mono")
            frame.sample_rate = 48000
            for packet in stream.encode(frame):
                container.mux(packet)
            for packet in stream.encode(None):
                container.mux(packet)
            container.close()
        except Exception as error:  # encoder availability differs by build
            self.skipTest(f"cannot encode FLAC fixture: {error}")
        self.assertIn("invalid_gt_wav", self.problem_codes(exp))

    def test_relative_filelist_paths_require_and_use_an_explicit_base(self):
        exp = self.base / "relative"
        self.make_products(exp, ("a_1", "b_1"))
        rows = []
        for row in rvc_step.planned_filelist_rows(exp, "v2", f0=True):
            parts = row.split("|")
            for index in range(len(parts) - 1):
                parts[index] = os.path.relpath(parts[index], exp)
            rows.append("|".join(parts))
        self.assertEqual(
            self.problem_codes(exp, filelist_rows=rows, path_base=None),
            {"invalid_filelist_path"})
        evidence = self.reconcile(exp, filelist_rows=rows, path_base=str(exp))
        self.assertEqual(evidence["filelist"]["rows"], 2)
        self.assertEqual(evidence["filelist"]["missing"], [])

    def test_duplicate_and_missing_filelist_rows_are_rejected(self):
        exp = self.base / "rows"
        self.make_products(exp, ("a_1", "b_1"))
        rows = rvc_step.planned_filelist_rows(exp, "v2", f0=True)
        self.assertIn("duplicate_filelist_row",
                      self.problem_codes(exp, filelist_rows=rows + [rows[0]]))
        codes = self.problem_codes(exp, filelist_rows=rows[1:])
        self.assertIn("filelist_missing_row", codes)

    def test_existing_filelist_duplicate_and_missing_products_are_rejected(self):
        exp = self.base / "existing"
        dirs = self.make_products(exp, ("a_1", "b_1"))
        rows = rvc_step.planned_filelist_rows(exp, "v2", f0=True)
        (exp / "filelist.txt").write_text("\n".join(rows + [rows[0]]) + "\n")
        self.assertIn("duplicate_filelist_row", self.problem_codes(exp))
        parts = rows[0].split("|")
        parts[1] = "/outside/3_feature768/a_1.npy"
        (exp / "filelist.txt").write_text(
            "\n".join(["|".join(parts)] + rows[1:]) + "\n")
        self.assertIn("foreign_filelist_path", self.problem_codes(exp))
        (exp / "filelist.txt").write_text("\n".join(rows) + "\n")
        (dirs["features"] / "b_1.npy").unlink()
        codes = self.problem_codes(exp)
        self.assertIn("filelist_missing_product", codes)
        self.assertIn("missing_feature", codes)

    def test_symlinked_filelist_path_is_rejected(self):
        exp = self.base / "symlink"
        dirs = self.make_products(exp, ("a_1",))
        link_dir = self.base / "link-dir"
        link_dir.mkdir()
        link = link_dir / "a_1.wav"
        try:
            link.symlink_to(dirs["gt"] / "a_1.wav")
        except OSError as error:
            self.skipTest(f"symlinks unavailable: {error}")
        rows = rvc_step.planned_filelist_rows(exp, "v2", f0=True)
        parts = rows[0].split("|")
        parts[0] = str(link)
        rows[0] = "|".join(parts)
        self.assertIn("invalid_filelist_path",
                      self.problem_codes(exp, filelist_rows=rows))

    # --- M3: proven upstream row relations, not invented tolerances --------

    def test_feature_and_f0_row_mismatches_are_rejected(self):
        exp = self.base / "shape"
        dirs = self.make_products(exp, ("a_1",))
        _, feature_rows, f0_rows = expected_rows(150 * 3 * 480 // 2)
        feature = dirs["features"] / "a_1.npy"
        numpy.save(feature, numpy.zeros((feature_rows + 1, 768),
                                        dtype=numpy.float32))
        self.assertIn("feature_shape_mismatch",
                      self.problem_codes(exp, read_filelist=False))
        numpy.save(feature, numpy.zeros((feature_rows, 768),
                                        dtype=numpy.float32))
        for directory, dtype in (("f0a", numpy.int64), ("f0b", numpy.float32)):
            numpy.save(dirs[directory] / "a_1.wav.npy",
                       numpy.ones(f0_rows + 1, dtype=dtype))
        self.assertIn("f0_shape_mismatch",
                      self.problem_codes(exp, read_filelist=False))

    def test_stale_16k_duration_is_rejected(self):
        exp = self.base / "duration"
        dirs = self.make_products(exp, ("a_1",))
        _, feature_rows, f0_rows = expected_rows(150 * 3 * 480 // 2)
        write_pcm16_wav(dirs["wav16"] / "a_1.wav", 150 * 240 + 160,
                        rate=16000)
        self.assertIn("duration_mismatch",
                      self.problem_codes(exp, read_filelist=False))

    # --- L1: non-finite product arrays ------------------------------------

    def test_nonfinite_feature_and_f0_arrays_are_rejected(self):
        exp = self.base / "finite"
        dirs = self.make_products(exp, ("a_1",))
        _, feature_rows, f0_rows = expected_rows(150 * 3 * 480 // 2)
        feature = numpy.zeros((feature_rows, 768), dtype=numpy.float32)
        feature[0, 0] = numpy.nan
        numpy.save(dirs["features"] / "a_1.npy", feature)
        with self.assertRaises(rvc_step.TrainingProductError) as raised:
            self.reconcile(exp, read_filelist=False)
        details = " ".join(item["detail"] for item in raised.exception.problems)
        self.assertIn("NaN/Inf", details)
        self.assertIn("invalid_feature", {item["code"]
                                          for item in raised.exception.problems})

        numpy.save(dirs["features"] / "a_1.npy",
                   numpy.zeros((feature_rows, 768), dtype=numpy.float32))
        f0 = numpy.ones(f0_rows, dtype=numpy.float32)
        f0[0] = numpy.inf
        numpy.save(dirs["f0b"] / "a_1.wav.npy", f0)
        self.assertIn("invalid_f0",
                      self.problem_codes(exp, read_filelist=False))

    # --- L3: destructive cleanup only after a clean reconciliation ---------

    def test_fresh_preserves_old_checkpoints_and_export_on_invalid_products(self):
        dataset = self.base / "dataset" / "scout"
        (dataset / "train").mkdir(parents=True)
        (dataset / "train" / "clip.wav").write_bytes(b"audio")
        exp = self.rvc / "logs" / "fresh"
        dirs = self.make_products(exp, ("a_1", "b_1"))
        (dirs["features"] / "b_1.npy").unlink()
        weights = self.rvc / "assets" / "weights"
        weights.mkdir(parents=True)
        preserved = {
            exp / "G_10.pth": b"old generator",
            exp / "D_10.pth": b"old discriminator",
            weights / "fresh.pth": b"old export",
        }
        for path, data in preserved.items():
            path.write_bytes(data)
        out = self.base / "models" / "scout"
        with patch.object(rvc_step, "stream") as stream:
            with self.assertRaises(SystemExit):
                rvc_step.main([
                    "--speaker", "scout", "--dataset", str(dataset),
                    "--output", str(out), "--rvc", str(self.rvc),
                    "--python", sys.executable, "--exp", "fresh",
                    "--reuse-features", "--fresh"])
            stream.assert_not_called()
        for path, data in preserved.items():
            self.assertEqual(path.read_bytes(), data, path)
        self.assertFalse(out.exists())

    # --- Upstream parity and long-slice reporting -------------------------

    def test_sampler_boundaries_match_pinned_upstream_ast(self):
        source = (ROOT / "thirdparty" / "rvc" / "train" / "train.py").read_text(
            encoding="utf-8")
        calls = [
            node for node in ast.walk(ast.parse(source))
            if isinstance(node, ast.Call)
            and isinstance(node.func, ast.Name)
            and node.func.id == "DistributedBucketSampler"]
        self.assertEqual(len(calls), 1)
        node = calls[0].args[2]
        self.assertIsInstance(node, ast.List)
        self.assertEqual(tuple(ast.literal_eval(element) for element in node.elts),
                         rvc_step.SAMPLER_BOUNDARIES)

    def test_long_slice_is_excluded_but_retained_in_filelist_and_retrieval(self):
        exp = self.base / "long"
        self.make_products(exp, ("ok_1", "long_1"),
                           lengths={"ok_1": 150, "long_1": 1000})
        rows = rvc_step.planned_filelist_rows(exp, "v2", f0=True)
        evidence = self.reconcile(exp, filelist_rows=rows)
        long = next(item for item in evidence["slices"]
                    if item["name"] == "long_1")
        self.assertEqual(long["sampler_status"], "excluded")
        self.assertEqual(long["sampler_reason"], "length>900")
        self.assertEqual(long["filelist"], True)
        self.assertEqual(evidence["sampler"]["excluded_long"], 1)
        self.assertEqual(evidence["sampler"]["excluded_short"], 0)
        self.assertEqual(evidence["exclusions"], [])
        self.assertEqual(evidence["retrieval"]["not_in_filelist"], [])

if __name__ == "__main__":
    unittest.main()
