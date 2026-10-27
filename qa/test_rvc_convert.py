import hashlib
import json
import math
import tempfile
import unittest
import wave
from pathlib import Path
from types import SimpleNamespace

from pipeline import rvc_convert


def write_wav(path, rate=44100, duration=0.4, *, silence=False, clipped=False):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    frames = bytearray()
    for i in range(round(rate * duration)):
        t = i / rate
        envelope = 0.6 + 0.35 * math.sin(2 * math.pi * 2 * t)
        value = 0 if silence else (32767 if clipped else
                                  round(9000 * envelope * math.sin(2 * math.pi * 220 * t)))
        frames.extend(int(value).to_bytes(2, "little", signed=True))
    with wave.open(str(path), "wb") as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(rate)
        out.writeframes(frames)
    return path


class RvcParamsTests(unittest.TestCase):
    def test_valid_defaults_and_invalid_ranges_are_reported(self):
        self.assertEqual(rvc_convert.RvcParams().problems(), [])
        params = rvc_convert.RvcParams(f0_method="harvest", index_rate=1.1,
                                       rms_mix_rate=-1, protect=0.8,
                                       resample_sr=8000, output_format="ogg", seed=True)
        self.assertEqual(len(params.problems()), 7)


class ModelAndCommandTests(unittest.TestCase):
    def test_model_verification_and_hash_check(self):
        with tempfile.TemporaryDirectory(dir=rvc_convert.ROOT / "bin/staging") as temp:
            root = Path(temp)
            weight = root / "model.pth"
            weight.write_bytes(b"weights")
            digest = hashlib.sha256(b"weights").hexdigest()
            (root / "provenance.txt").write_text(json.dumps(
                {"model_hash": digest, "dataset_hash": "dataset"}))
            (root / "index.faiss").write_bytes(b"index")
            info = rvc_convert.verify_rvc_model(root, check_hash=True)
            self.assertEqual(info["model_hash"], digest)
            self.assertTrue(info["index_path"].is_file())
            weight.write_bytes(b"different")
            with self.assertRaises(ValueError):
                rvc_convert.verify_rvc_model(root, check_hash=True)

    def test_model_verification_rejects_missing_model_and_provenance(self):
        with tempfile.TemporaryDirectory(dir=rvc_convert.ROOT / "bin/staging") as temp:
            with self.assertRaises((FileNotFoundError, ValueError)):
                rvc_convert.verify_rvc_model(temp)
            Path(temp, "model.pth").touch()
            with self.assertRaises((FileNotFoundError, ValueError)):
                rvc_convert.verify_rvc_model(temp)

    def test_command_index_switch_and_environment_redirect(self):
        command = rvc_convert.build_rvc_command(
            "model.pth", "in.wav", "out.wav", index_path="index.faiss",
            rvc_python="python", rvc_root="rvc", overwrite=False)
        self.assertIn("index.faiss", command)
        self.assertIn("0.75", command)
        no_index = rvc_convert.build_rvc_command(
            "model.pth", "in.wav", "out.wav", rvc_python="python",
            rvc_root="rvc")
        self.assertNotIn("--index", no_index)
        self.assertIn("0.0", no_index)
        self.assertEqual(no_index[1], str(Path("rvc") / "infer/cli.py"))
        seeded = rvc_convert.build_rvc_command(
            "model.pth", "in.wav", "out.wav", rvc_python="python",
            rvc_root="rvc", seed=42)
        self.assertEqual(seeded[1], str((rvc_convert.ROOT / "pipeline/rvc_seed.py").resolve()))
        self.assertEqual(seeded[2:4], [str((Path("rvc") / "infer/cli.py").resolve()), "--seed"])
        self.assertEqual(seeded[4], "42")
        self.assertEqual(seeded[5:], no_index[2:])
        self.assertEqual(seeded, rvc_convert.build_rvc_command(
            "model.pth", "in.wav", "out.wav", rvc_python="python",
            rvc_root="rvc", seed=42))
        changed_seed = rvc_convert.build_rvc_command(
            "model.pth", "in.wav", "out.wav", rvc_python="python",
            rvc_root="rvc", seed=43)
        self.assertNotEqual(seeded, changed_seed)
        for seed in (-1, 2**32, True, 1.5):
            with self.assertRaises(ValueError):
                rvc_convert.build_rvc_command("m", "i", "o", seed=seed)
        env = rvc_convert.build_rvc_env(
            rvc_root="rvc", tmp_dir="scratch", hf_home="hf",
            base_env={"PATH": "bin", "PYTHONPATH": "existing"})
        self.assertEqual(env["TMPDIR"], str(Path("scratch").resolve()))
        self.assertEqual(env["HF_HOME"], str(Path("hf").resolve()))
        self.assertTrue(env["PYTHONPATH"].startswith(str(Path("rvc").resolve())))


class PreservationTests(unittest.TestCase):
    def test_matching_envelopes_at_different_rates_pass(self):
        with tempfile.TemporaryDirectory(dir=rvc_convert.ROOT / "bin/staging") as temp:
            src = write_wav(Path(temp) / "src.wav")
            out = write_wav(Path(temp) / "out.wav", rate=48000)
            metrics = rvc_convert.preservation_metrics(src, out)
            self.assertEqual(metrics["problems"], [])
            self.assertGreater(metrics["envelope_correlation"], 0.9)

    def test_silent_clipped_and_duration_mismatch_fail(self):
        with tempfile.TemporaryDirectory(dir=rvc_convert.ROOT / "bin/staging") as temp:
            src = write_wav(Path(temp) / "src.wav")
            silent = write_wav(Path(temp) / "silent.wav", silence=True)
            self.assertTrue(rvc_convert.preservation_metrics(src, silent)["problems"])
            clipped = write_wav(Path(temp) / "clip.wav", clipped=True)
            self.assertIn("clipping", " ".join(
                rvc_convert.preservation_metrics(src, clipped)["problems"]))
            long = write_wav(Path(temp) / "long.wav", duration=1.0)
            self.assertTrue(rvc_convert.preservation_metrics(src, long)["problems"])


class ConvertBatchTests(unittest.TestCase):
    def test_convert_batch_invokes_fake_runner_and_checks_output(self):
        with tempfile.TemporaryDirectory(dir=rvc_convert.ROOT / "bin/staging") as temp:
            root = Path(temp)
            model = root / "model"
            model.mkdir()
            payload = b"model"
            (model / "model.pth").write_bytes(payload)
            (model / "provenance.txt").write_text(json.dumps({
                "model_hash": hashlib.sha256(payload).hexdigest(),
                "dataset_hash": "dataset"}))
            source = root / "inputs"
            source.mkdir()
            write_wav(source / "line.wav")
            output = root / "outputs"
            calls = []

            def runner(command, **kwargs):
                calls.append((command, kwargs))
                write_wav(output / "line.wav", rate=48000)
                return SimpleNamespace(returncode=0, stdout="", stderr="")

            result = rvc_convert.convert_batch(source, output, model,
                                               runner=runner, rvc_root=root / "rvc",
                                               params=rvc_convert.RvcParams(seed=42))
            self.assertEqual(result["returncode"], 0)
            self.assertEqual(result["seed"], 42)
            self.assertIn("42", result["command"])
            self.assertEqual(len(result["items"]), 1)
            self.assertEqual(len(calls), 1)


class RvcAbTests(unittest.TestCase):
    def test_evaluate_emits_reports_from_small_synthetic_dataset(self):
        from qa import rvc_ab
        with tempfile.TemporaryDirectory(dir=rvc_convert.ROOT / "bin/staging") as temp:
            root = Path(temp)
            for speaker in ("administrator",):
                for base in ("t39", "t39_rvc"):
                    write_wav(root / "bin/staging/spike_drama3" / base / speaker / "id_role.wav")
            write_wav(root / "input/sound/vo/ref.wav")
            result = rvc_ab.evaluate(root=root, stimuli=[SimpleNamespace(
                speaker="administrator", line_id="id", role="role", clip_id="ref.wav",
                seconds=0.4)])
            self.assertEqual(result["t413_drama3_vs_rvc"]["count"], 1)
            self.assertTrue((root / "state/rvc_vs_drama3_ab.tsv").is_file())
            self.assertTrue((root / "state/rvc_ab_report.json").is_file())


if __name__ == "__main__":
    unittest.main()
