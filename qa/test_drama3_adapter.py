"""Offline contract tests for the pinned Drama 3 synthesis adapter."""

import hashlib
import json
import os
import tempfile
import unittest
import wave
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from pipeline import drama3_adapter as adapter
from pipeline import synthesis_request as sr


def wav_bytes(*, frames=4410, value=1000):
    with tempfile.TemporaryDirectory(dir=adapter.ROOT / "bin/staging") as directory:
        path = Path(directory) / "sample.wav"
        with wave.open(str(path), "wb") as wav:
            wav.setnchannels(1)
            wav.setsampwidth(2)
            wav.setframerate(44100)
            wav.writeframes(value.to_bytes(2, "little", signed=True) * frames)
        return path.read_bytes()


def request(**overrides):
    values = dict(line_id="alpha / one", text="Hello.",
                  output_path="out/alpha.wav")
    values.update(overrides)
    return sr.Request(**values)


class PinnedAssetsTests(unittest.TestCase):
    def test_checks_declared_assets_and_returns_hashes(self):
        with tempfile.TemporaryDirectory(dir=adapter.ROOT / "bin/staging") as root:
            root = Path(root)
            model, cli, spec, runtime = (root / name for name in
                                         ("model", "cli", "spec", "runtime"))
            model.write_bytes(b"m")
            cli.write_bytes(b"cli")
            spec.write_bytes(b"spec")
            runtime.mkdir()
            for name in adapter.REQUIRED_RUNTIME_LIBS:
                (runtime / name).touch()
            info = adapter.verify_pinned_assets(
                model_path=model, cli_path=cli, spec_path=spec,
                runtime_dir=runtime, expected_model_bytes=1,
                expected_cli_sha256=hashlib.sha256(b"cli").hexdigest(),
                expected_spec_sha256=hashlib.sha256(b"spec").hexdigest())
            self.assertEqual(info["model_bytes"], 1)
            self.assertEqual(info["cli_sha256"], hashlib.sha256(b"cli").hexdigest())
            self.assertEqual(info["spec_sha256"], hashlib.sha256(b"spec").hexdigest())

    def test_rejects_mismatched_pinned_size(self):
        with tempfile.TemporaryDirectory(dir=adapter.ROOT / "bin/staging") as root:
            root = Path(root)
            for name in ("model", "cli", "spec"):
                (root / name).write_bytes(b"x")
            runtime = root / "runtime"
            runtime.mkdir()
            for name in adapter.REQUIRED_RUNTIME_LIBS:
                (runtime / name).touch()
            with self.assertRaises(ValueError):
                adapter.verify_pinned_assets(
                    model_path=root / "model", cli_path=root / "cli",
                    spec_path=root / "spec", runtime_dir=runtime,
                    expected_model_bytes=2,
                    expected_cli_sha256=hashlib.sha256(b"x").hexdigest(),
                    expected_spec_sha256=hashlib.sha256(b"x").hexdigest())


class ReferenceTests(unittest.TestCase):
    def test_converts_and_reuses_deterministic_cache(self):
        with tempfile.TemporaryDirectory(dir=adapter.ROOT / "bin/staging") as root:
            root = Path(root)
            src, cache = root / "clip.mp3", root / "cache"
            src.write_bytes(b"audio source")
            calls = []

            def fake_runner(command, **kwargs):
                calls.append(command)
                Path(command[-1]).write_bytes(b"RIFFconverted")

            first = adapter.prepare_reference_wav(src, cache, runner=fake_runner)
            second = adapter.prepare_reference_wav(src, cache, runner=fake_runner)
            self.assertEqual(first, second)
            self.assertEqual(len(calls), 1)
            self.assertEqual(first.read_bytes()[:4], b"RIFF")

    def test_accepts_a_riff_wav_without_conversion(self):
        with tempfile.TemporaryDirectory(dir=adapter.ROOT / "bin/staging") as root:
            path = Path(root) / "voice.WAV"
            path.write_bytes(b"RIFFwhatever")
            self.assertEqual(adapter.prepare_reference_wav(path, root), path.resolve())


class CommandAndSequenceTests(unittest.TestCase):
    def test_build_sequence_sets_safe_ids_options_and_converts_refs(self):
        with tempfile.TemporaryDirectory(dir=adapter.ROOT / "bin/staging") as root:
            root = Path(root)
            ref = root / "ref.mp3"
            ref.write_bytes(b"mp3")

            def fake_runner(command, **kwargs):
                Path(command[-1]).write_bytes(b"RIFFwav")

            seq, mapping = adapter.build_cli_sequence(
                [request(references=(sr.Reference(str(ref), "words"),))], root / "cache",
                runner=fake_runner)
            self.assertEqual(seq[0]["id"], "req_0000_alpha_one")
            self.assertEqual(seq[0]["max_tokens"], adapter.DEFAULT_MAX_TOKENS)
            self.assertEqual(seq[0]["options"]["max_tokens"], adapter.DEFAULT_MAX_TOKENS)
            self.assertTrue(json.loads(seq[0]["options"]["multi_reference_cond"])[0]["audio_path"].endswith(".wav"))
            self.assertEqual(mapping[0][0], seq[0]["id"])

    def test_build_command_uses_prefixed_sorted_options_and_flags(self):
        command = adapter.build_command(
            "cli", "model", "sequence", "out", extra_session={"z": 1},
            batch_manifest_out="manifest", metrics=True)
        opts = [command[i + 1] for i, value in enumerate(command[:-1])
                if value == "--session-option"]
        self.assertEqual(opts, sorted(opts))
        self.assertIn("fish_drama3.z=1", opts)
        self.assertIn("--batch-manifest-out", command)
        self.assertIn("--metrics", command)

    def test_build_env_redirects_tmp_and_sets_no_bytecode(self):
        with tempfile.TemporaryDirectory(dir=adapter.ROOT / "bin/staging") as root:
            env = adapter.build_env(runtime_dir="runtime", tmp_dir=root,
                                    base_env={"LD_LIBRARY_PATH": "old"})
            self.assertEqual(env["LD_LIBRARY_PATH"], "runtime:old")
            self.assertEqual(env["TMPDIR"], str(Path(root).resolve()))
            self.assertEqual(env["TMP"], env["TMPDIR"])
            self.assertEqual(env["TEMP"], env["TMPDIR"])
            self.assertEqual(env["PYTHONDONTWRITEBYTECODE"], "1")


class AudioTests(unittest.TestCase):
    def test_verifies_non_silent_wav(self):
        with tempfile.TemporaryDirectory(dir=adapter.ROOT / "bin/staging") as root:
            path = Path(root) / "voice.wav"
            path.write_bytes(wav_bytes())
            info = adapter.verify_wav_output(path)
            self.assertEqual(info["sample_rate"], 44100)
            self.assertEqual(info["frames"], 4410)
            self.assertGreater(info["peak_abs"], 0)

    def test_rejects_silent_wav(self):
        with tempfile.TemporaryDirectory(dir=adapter.ROOT / "bin/staging") as root:
            path = Path(root) / "silent.wav"
            path.write_bytes(wav_bytes(value=0))
            with self.assertRaises(ValueError):
                adapter.verify_wav_output(path)

    def test_concatenates_compatible_parts_atomically(self):
        with tempfile.TemporaryDirectory(dir=adapter.ROOT / "bin/staging") as root:
            root = Path(root)
            left, right, output = root / "left.wav", root / "right.wav", root / "all.wav"
            left.write_bytes(wav_bytes(frames=2))
            right.write_bytes(wav_bytes(frames=3))
            adapter.concat_wav_parts([left, right], output)
            with wave.open(str(output), "rb") as result:
                self.assertEqual(result.getnframes(), 5)


class OutputParsingTests(unittest.TestCase):
    def test_parses_session_and_request_metrics(self):
        output = ('session prepare_ms=10 wall_ms=20 family=fish_drama3 task=tts mode=cuda\n'
                  'request id=req_0000_x wall_ms=15 audio_duration_ms=30 rtf=0.5 '
                  'x_realtime=2 peak_rss_mb=40 sample_rate=44100 channels=1 frames=1323 '
                  'reached_limit=false schema_wall_ms=1')
        parsed = adapter.parse_cli_output(output)
        self.assertEqual(parsed["session"]["family"], "fish_drama3")
        self.assertEqual(parsed["requests"]["req_0000_x"]["frames"], 1323)
        self.assertEqual(parsed["requests"]["req_0000_x"]["reached_limit"], False)

    def test_parses_json_metric_records_and_fills_absent_fields(self):
        output = '\n'.join((
            json.dumps({"type": "session", "prepare_ms": 1, "wall_ms": 2,
                        "family": "fish_drama3", "task": "tts", "mode": "cuda"}),
            json.dumps({"type": "request", "id": "req_0000_x", "wall_ms": 3,
                        "frames": 44}),
        ))
        parsed = adapter.parse_cli_output(output)
        self.assertEqual(parsed["session"]["wall_ms"], 2)
        self.assertEqual(parsed["requests"]["req_0000_x"]["frames"], 44)
        self.assertIsNone(parsed["requests"]["req_0000_x"]["rtf"])


    def test_parses_real_audiocpp_cli_metrics_output(self):
        output = "\n".join((
            "family=fish_drama3",
            "task=clon",
            "mode=offline",
            "request_index=0",
            "request_id=req_0000_SCOUT_0001",
            "[TIMING] request.req_0000_SCOUT_0001.wall_ms 956.472",
            'custom_schema_output={"schema":"drama3_generation_v1","data":{"wall_ms":817.523902,"reached_limit":false,"frames":32}}',
            "metrics[req_0000_SCOUT_0001].wall_ms=956.472",
            "metrics[req_0000_SCOUT_0001].memory.peak_rss_mb=4285",
            "metrics[req_0000_SCOUT_0001].audio_duration_ms=1486.08",
            "metrics[req_0000_SCOUT_0001].rtf=0.643622",
            "metrics[req_0000_SCOUT_0001].x_realtime=1.55371",
            "metrics[req_0000_SCOUT_0001].sample_rate=44100",
            "metrics[req_0000_SCOUT_0001].channels=1",
            "[TIMING] session.prepare_ms 14200.5",
            "[TIMING] session.wall_ms 980.25",
        ))
        parsed = adapter.parse_cli_output(output)
        self.assertEqual(parsed["session"]["family"], "fish_drama3")
        self.assertEqual(parsed["session"]["task"], "clon")
        self.assertEqual(parsed["session"]["mode"], "offline")
        self.assertAlmostEqual(parsed["session"]["prepare_ms"], 14200.5)
        self.assertAlmostEqual(parsed["session"]["wall_ms"], 980.25)
        req = parsed["requests"]["req_0000_SCOUT_0001"]
        self.assertAlmostEqual(req["wall_ms"], 956.472)
        self.assertEqual(req["peak_rss_mb"], 4285)
        self.assertAlmostEqual(req["audio_duration_ms"], 1486.08)
        self.assertAlmostEqual(req["rtf"], 0.643622)
        self.assertEqual(req["frames"], 32)
        self.assertEqual(req["reached_limit"], False)
        self.assertAlmostEqual(req["schema_wall_ms"], 817.523902)


class RunSequenceTests(unittest.TestCase):
    def test_runs_offline_fake_cli_and_installs_verified_output(self):
        with tempfile.TemporaryDirectory(dir=adapter.ROOT / "bin/staging") as root:
            root = Path(root)
            model, cli, spec = root / "model", root / "cli", root / "spec"
            model.write_bytes(b"m")
            cli.write_bytes(b"cli")
            spec.write_bytes(b"spec")
            runtime = root / "runtime"
            runtime.mkdir()
            for name in adapter.REQUIRED_RUNTIME_LIBS:
                (runtime / name).touch()
            output = root / "final.wav"
            req = request(output_path=str(output))
            calls = []

            def fake_runner(command, **kwargs):
                calls.append(command)
                sequence_path = Path(command[command.index("--request-sequence") + 1])
                sequence = json.loads(sequence_path.read_text(encoding="utf-8"))
                out_dir = Path(command[command.index("--out-dir") + 1])
                for item in sequence:
                    (out_dir / f"{item['id']}.wav").write_bytes(wav_bytes())
                return SimpleNamespace(returncode=0,
                                       stdout="session prepare_ms=2 wall_ms=3 family=fish_drama3 task=tts mode=cuda",
                                       stderr="")

            # The public API pins the expected values; patch asset validation to
            # keep this process-only test independent of multi-GB downloads.
            with patch.object(adapter, "verify_pinned_assets", return_value={"verified": True}):
                info = adapter.run_sequence(
                    [req], staging_dir=root / "work", model_path=model, cli_path=cli,
                    spec_path=spec, runtime_dir=runtime, tmp_dir=root / "tmp",
                    runner=fake_runner)
            self.assertEqual(info["returncode"], 0)
            self.assertTrue(output.is_file())
            self.assertEqual(info["session"]["family"], "fish_drama3")
            self.assertEqual(len(calls), 1)


if __name__ == "__main__":
    unittest.main()
