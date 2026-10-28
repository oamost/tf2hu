"""Offline contract tests for the pinned Drama 3 synthesis adapter."""

import hashlib
import json
import os
import subprocess
import tempfile
import unittest
import wave
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from pipeline import drama3_adapter as adapter
from pipeline import synthesis_request as sr
from pipeline import take_lineage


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
                                       stdout=("session prepare_ms=2 wall_ms=3 family=fish_drama3 task=tts mode=cuda\n" + "\n".join(f"request id={item['id']} reached_limit=false" for item in sequence)),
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


    def test_valid_wav_with_generation_limit_is_retried_not_installed(self):
        with tempfile.TemporaryDirectory(dir=adapter.ROOT / "bin/staging") as directory:
            root = Path(directory)
            target = root / "accepted.wav"
            calls = []

            def fake_runner(command, **kwargs):
                sequence_path = Path(command[command.index("--request-sequence") + 1])
                sequence = json.loads(sequence_path.read_text(encoding="utf-8"))
                out_dir = Path(command[command.index("--out-dir") + 1])
                calls.append(sequence)
                limit = len(calls) == 1
                for item in sequence:
                    (out_dir / f"{item['id']}.wav").write_bytes(wav_bytes(value=700 if limit else 1800))
                return SimpleNamespace(returncode=0, stderr="", stdout="\n".join(
                    f"request id={item['id']} reached_limit={'true' if limit else 'false'} frames=512"
                    for item in sequence))

            with patch.object(adapter, "verify_pinned_assets", return_value={"verified": True}):
                info = adapter.run_sequence([request(line_id="limit", output_path=str(target),
                                                     sampling=sr.Sampling(seed=42))],
                                            staging_dir=root / "stage", runner=fake_runner)
            self.assertEqual(len(calls), 2)
            self.assertEqual(calls[0][0]["seed"], 42)
            self.assertEqual(calls[1][0]["seed"], 1042)
            self.assertEqual(target.read_bytes(), wav_bytes(value=1800))
            item = info["items"][0]
            self.assertIs(item["reached_limit"], False)
            self.assertEqual([r["status"] for r in item["attempt_history"]],
                             ["generation_limit_reached", "accepted"])
            self.assertEqual([r["seed"] for r in item["attempt_history"]], [42, 1042])
            self.assertEqual(item["attempt"], 1)

    def test_generation_limit_all_retries_blocks_output_and_reports_provenance(self):
        with tempfile.TemporaryDirectory(dir=adapter.ROOT / "bin/staging") as directory:
            root = Path(directory)
            output = root / "should_not_exist.wav"
            def runner(command, **kwargs):
                sequence = json.loads(Path(command[command.index("--request-sequence") + 1]).read_text())
                out_dir = Path(command[command.index("--out-dir") + 1])
                for item in sequence:
                    (out_dir / f"{item['id']}.wav").write_bytes(wav_bytes())
                return SimpleNamespace(returncode=0, stderr="", stdout="\n".join(
                    f"request id={item['id']} reached_limit=true" for item in sequence))
            with patch.object(adapter, "verify_pinned_assets", return_value={"verified": True}):
                with self.assertRaisesRegex(ValueError, "generation_limit_reached") as caught:
                    adapter.run_sequence([request(line_id="truncated", output_path=str(output),
                                                  sampling=sr.Sampling(seed=12))],
                                         staging_dir=root / "stage", runner=runner, retries=1)
            self.assertFalse(output.exists())
            self.assertEqual([x["seed"] for x in caught.exception.attempt_history["truncated"]],
                             [12, 1012])

    def test_failed_chunk_retries_all_chunks_without_mixing_old_audio(self):
        with tempfile.TemporaryDirectory(dir=adapter.ROOT / "bin/staging") as directory:
            root = Path(directory)
            target = root / "combined.wav"
            attempts = []

            def fake_runner(command, **kwargs):
                sequence = json.loads(Path(command[command.index("--request-sequence") + 1]).read_text())
                out_dir = Path(command[command.index("--out-dir") + 1])
                attempts.append(sequence)
                lines = []
                for index, item in enumerate(sequence):
                    limited = len(attempts) == 1 and index == 1
                    value = 1000 if len(attempts) == 1 else 2300
                    (out_dir / f"{item['id']}.wav").write_bytes(wav_bytes(frames=4410, value=value))
                    lines.append(f"request id={item['id']} reached_limit={'true' if limited else 'false'}")
                return SimpleNamespace(returncode=0, stderr="", stdout="\n".join(lines))

            with patch.object(adapter, "verify_pinned_assets", return_value={"verified": True}):
                info = adapter.run_sequence(
                    [request(line_id="multi", text="Első. Második.", chunk_chars=6,
                             output_path=str(target), sampling=sr.Sampling(seed=19))],
                    staging_dir=root / "stage", runner=fake_runner)
            self.assertEqual([len(seq) for seq in attempts], [2, 2])
            with wave.open(str(target), "rb") as wav:
                self.assertEqual(wav.getnframes(), 8820)
                samples = wav.readframes(8820)
                self.assertEqual(samples, (2300).to_bytes(2, "little", signed=True) * 8820)
            history = info["items"][0]["attempt_history"]
            self.assertEqual([item["status"] for item in history],
                             ["superseded_by_retry", "generation_limit_reached", "accepted", "accepted"])
            self.assertEqual(info["items"][0]["attempt"], 1)
            selected = [record["request"]["identity_sha256"]
                        for record in info["items"][0]["attempt_records"]
                        if record["selected"]]
            self.assertEqual(info["items"][0]["stages"][0]["input_sha256"],
                             take_lineage.aggregate_request_identity(selected))

    def test_limit_hit_then_accepted_preserves_both_attempts_and_artifact(self):
        with tempfile.TemporaryDirectory(dir=adapter.ROOT / "thirdparty/tmp") as directory:
            root = Path(directory)
            target = root / "accepted.wav"
            calls = []

            def fake_runner(command, **kwargs):
                sequence = json.loads(Path(command[command.index("--request-sequence") + 1]).read_text())
                out_dir = Path(command[command.index("--out-dir") + 1])
                calls.append(sequence)
                limit = len(calls) == 1
                for item in sequence:
                    (out_dir / f"{item['id']}.wav").write_bytes(
                        wav_bytes(value=700 if limit else 1800))
                return SimpleNamespace(returncode=0, stderr="", stdout="\n".join(
                    f"request id={item['id']} reached_limit={'true' if limit else 'false'}"
                    for item in sequence))

            with patch.object(adapter, "verify_pinned_assets", return_value={"verified": True}):
                info = adapter.run_sequence(
                    [request(line_id="lineage", output_path=str(target),
                             sampling=sr.Sampling(seed=42))],
                    staging_dir=root / "stage", runner=fake_runner)
            item = info["items"][0]
            first, second = item["attempt_records"]
            self.assertEqual([first["status"], second["status"]],
                             ["failed", "complete"])
            self.assertEqual([first["seed"], second["seed"]], [42, 1042])
            self.assertNotEqual(first["request"]["identity_sha256"],
                                second["request"]["identity_sha256"])
            self.assertFalse(first["selected"])
            self.assertTrue(second["selected"])
            failed_bytes = Path(first["artifact"]).read_bytes()
            self.assertEqual(failed_bytes, wav_bytes(value=700))
            self.assertEqual(first["output_sha256"],
                             hashlib.sha256(failed_bytes).hexdigest())
            self.assertEqual(first["output_bytes"], len(failed_bytes))
            self.assertEqual(item["attempt_history"][0]["artifact"],
                             first["artifact"])
            stage = item["stages"][0]
            self.assertEqual(stage["status"], "complete")
            self.assertEqual(stage["output_sha256"],
                             hashlib.sha256(target.read_bytes()).hexdigest())

    def test_exhaustion_exception_carries_full_records_and_artifacts(self):
        with tempfile.TemporaryDirectory(dir=adapter.ROOT / "thirdparty/tmp") as directory:
            root = Path(directory)
            output = root / "never.wav"

            def runner(command, **kwargs):
                sequence = json.loads(Path(command[command.index("--request-sequence") + 1]).read_text())
                out_dir = Path(command[command.index("--out-dir") + 1])
                for item in sequence:
                    (out_dir / f"{item['id']}.wav").write_bytes(wav_bytes(value=500))
                return SimpleNamespace(returncode=0, stderr="", stdout="\n".join(
                    f"request id={item['id']} reached_limit=true" for item in sequence))

            with patch.object(adapter, "verify_pinned_assets", return_value={"verified": True}):
                with self.assertRaisesRegex(ValueError, "generation_limit_reached") as caught:
                    adapter.run_sequence(
                        [request(line_id="exhausted", output_path=str(output),
                                 sampling=sr.Sampling(seed=12))],
                        staging_dir=root / "stage", runner=runner, retries=1)
            records = caught.exception.attempt_records["exhausted"]
            self.assertEqual(len(records), 2)
            self.assertEqual([record["status"] for record in records],
                             ["failed", "failed"])
            self.assertEqual([record["seed"] for record in records], [12, 1012])
            for record in records:
                artifact = Path(record["artifact"])
                self.assertTrue(artifact.is_file())
                self.assertEqual(record["output_sha256"],
                                 hashlib.sha256(artifact.read_bytes()).hexdigest())
            self.assertFalse(output.exists())

    def test_reference_paths_do_not_change_request_identity_but_bytes_do(self):
        with tempfile.TemporaryDirectory(dir=adapter.ROOT / "thirdparty/tmp") as directory:
            root = Path(directory)
            first_ref, second_ref = root / "first.wav", root / "second.wav"
            first_ref.write_bytes(wav_bytes(frames=100))
            second_ref.write_bytes(first_ref.read_bytes())

            def fake_runner(command, **kwargs):
                sequence = json.loads(Path(command[command.index("--request-sequence") + 1]).read_text())
                out_dir = Path(command[command.index("--out-dir") + 1])
                for item in sequence:
                    (out_dir / f"{item['id']}.wav").write_bytes(wav_bytes())
                return SimpleNamespace(returncode=0, stderr="", stdout="\n".join(
                    f"request id={item['id']} reached_limit=false" for item in sequence))

            def identity(ref, tag, content=None):
                if content is not None:
                    ref.write_bytes(content)
                req = request(line_id="ref-line", text="Szia.",
                              output_path=str(root / f"{tag}.wav"),
                              references=(sr.Reference(str(ref), "szia"),),
                              sampling=sr.Sampling(seed=42))
                with patch.object(adapter, "verify_pinned_assets",
                                  return_value={"verified": True}):
                    info = adapter.run_sequence([req], staging_dir=root / tag,
                                                runner=fake_runner)
                return info["items"][0]["attempt_records"][0]["request"]["identity_sha256"]

            same = identity(first_ref, "one")
            other_path = identity(second_ref, "two")
            self.assertEqual(same, other_path)
            changed = identity(second_ref, "three",
                               content=wav_bytes(frames=101))
            self.assertNotEqual(same, changed)

    def test_asset_identity_reports_only_measured_model_hash(self):
        with tempfile.TemporaryDirectory(dir=adapter.ROOT / "thirdparty/tmp") as directory:
            root = Path(directory)
            model, cli, spec, runtime = (root / name for name in
                                         ("model", "cli", "spec", "runtime"))
            model.write_bytes(b"m")
            cli.write_bytes(b"cli")
            spec.write_bytes(b"spec")
            runtime.mkdir()
            for name in adapter.REQUIRED_RUNTIME_LIBS:
                (runtime / name).touch()
            common = dict(model_path=model, cli_path=cli, spec_path=spec,
                          runtime_dir=runtime, expected_model_bytes=1,
                          expected_cli_sha256=hashlib.sha256(b"cli").hexdigest(),
                          expected_spec_sha256=hashlib.sha256(b"spec").hexdigest())
            unverified = adapter.verify_pinned_assets(**common)
            self.assertIsNone(unverified["model_sha256"])
            self.assertFalse(unverified["model_hash_verified"])
            self.assertEqual(unverified["model_sha256_expected"],
                             adapter.EXPECTED_MODEL_SHA256)
            measured = adapter.verify_pinned_assets(
                **common, check_model_hash=True,
                expected_model_sha256=hashlib.sha256(b"m").hexdigest())
            self.assertEqual(measured["model_sha256"],
                             hashlib.sha256(b"m").hexdigest())
            self.assertTrue(measured["model_hash_verified"])
            self.assertTrue(measured["model_identity"]["verified"])

    def test_nonzero_exit_preserves_pending_bytes_without_completing_attempt(self):
        with tempfile.TemporaryDirectory(dir=adapter.ROOT / "thirdparty/tmp") as directory:
            root = Path(directory)
            output = root / "should_not_exist.wav"

            def runner(command, **kwargs):
                sequence = json.loads(Path(command[command.index("--request-sequence") + 1]).read_text())
                out_dir = Path(command[command.index("--out-dir") + 1])
                for item in sequence:
                    (out_dir / f"{item['id']}.wav").write_bytes(wav_bytes(value=900))
                return SimpleNamespace(returncode=1, stdout="", stderr="crashed")

            with patch.object(adapter, "verify_pinned_assets", return_value={"verified": True}):
                with self.assertRaises(subprocess.CalledProcessError) as caught:
                    adapter.run_sequence(
                        [request(line_id="crash", output_path=str(output),
                                 sampling=sr.Sampling(seed=42)),
                         request(line_id="crash2", output_path=str(root / "second.wav"),
                                 sampling=sr.Sampling(seed=43))],
                        staging_dir=root / "stage", runner=runner)
            exc = caught.exception
            self.assertEqual(exc.returncode, 1)
            self.assertFalse(output.exists())
            self.assertEqual(set(exc.attempt_records), {"crash", "crash2"})
            second = exc.attempt_records["crash2"][0]
            self.assertEqual(second["seed"], 43)
            self.assertEqual(Path(second["artifact"]).read_bytes(), wav_bytes(value=900))
            records = exc.attempt_records["crash"]
            self.assertEqual(len(records), 1)
            record = records[0]
            self.assertEqual(record["status"], "failed")
            self.assertEqual(record["outcome"], "runner_nonzero_exit")
            self.assertFalse(record["selected"])
            self.assertEqual(record["seed"], 42)
            self.assertEqual(record["detail"]["returncode"], 1)
            self.assertEqual(record["detail"]["completion"], "unknown")
            artifact = Path(record["artifact"])
            self.assertTrue(artifact.is_file())
            self.assertEqual(artifact.read_bytes(), wav_bytes(value=900))
            self.assertEqual(record["output_sha256"],
                             hashlib.sha256(artifact.read_bytes()).hexdigest())
            self.assertEqual(exc.attempt_history["crash"][0]["status"],
                             "runner_nonzero_exit")
            self.assertIsNone(exc.attempt_history["crash"][0]["reached_limit"])
            self.assertEqual(exc.attempt_history["crash"][0]["seed"], 42)

    def test_timeout_preserves_partial_bytes_and_reports_timeout(self):
        with tempfile.TemporaryDirectory(dir=adapter.ROOT / "thirdparty/tmp") as directory:
            root = Path(directory)
            output = root / "timeout.wav"

            def runner(command, **kwargs):
                sequence = json.loads(Path(command[command.index("--request-sequence") + 1]).read_text())
                out_dir = Path(command[command.index("--out-dir") + 1])
                for item in sequence:
                    (out_dir / f"{item['id']}.wav").write_bytes(wav_bytes(value=400))
                raise subprocess.TimeoutExpired(command, 7, output="partial")

            with patch.object(adapter, "verify_pinned_assets", return_value={"verified": True}):
                with self.assertRaises(subprocess.TimeoutExpired) as caught:
                    adapter.run_sequence(
                        [request(line_id="timeout", output_path=str(output),
                                 sampling=sr.Sampling(seed=7))],
                        staging_dir=root / "stage", runner=runner)
            record = caught.exception.attempt_records["timeout"][0]
            self.assertEqual(record["status"], "failed")
            self.assertEqual(record["outcome"], "runner_timeout")
            self.assertEqual(record["detail"]["timeout_s"], 7)
            self.assertEqual(record["detail"]["completion"], "unknown")
            self.assertEqual(record["seed"], 7)
            self.assertEqual(Path(record["artifact"]).read_bytes(),
                             wav_bytes(value=400))

    def test_execution_error_preserves_partial_bytes(self):
        with tempfile.TemporaryDirectory(dir=adapter.ROOT / "thirdparty/tmp") as directory:
            root = Path(directory)

            def runner(command, **kwargs):
                sequence = json.loads(Path(command[command.index("--request-sequence") + 1]).read_text())
                out_dir = Path(command[command.index("--out-dir") + 1])
                for item in sequence:
                    (out_dir / f"{item['id']}.wav").write_bytes(wav_bytes(value=600))
                raise OSError("exec failed")

            with patch.object(adapter, "verify_pinned_assets", return_value={"verified": True}):
                with self.assertRaises(OSError) as caught:
                    adapter.run_sequence(
                        [request(line_id="exec", output_path=str(root / "exec.wav"))],
                        staging_dir=root / "stage", runner=runner)
            record = caught.exception.attempt_records["exec"][0]
            self.assertEqual(record["outcome"], "runner_execution_error")
            self.assertEqual(record["detail"]["error"], "exec failed")
            self.assertEqual(Path(record["artifact"]).read_bytes(),
                             wav_bytes(value=600))

    def test_process_failure_keeps_prior_attempt_records(self):
        with tempfile.TemporaryDirectory(dir=adapter.ROOT / "thirdparty/tmp") as directory:
            root = Path(directory)
            calls = []

            def runner(command, **kwargs):
                sequence = json.loads(Path(command[command.index("--request-sequence") + 1]).read_text())
                out_dir = Path(command[command.index("--out-dir") + 1])
                calls.append(sequence)
                for item in sequence:
                    (out_dir / f"{item['id']}.wav").write_bytes(
                        wav_bytes(value=500 if len(calls) == 1 else 800))
                if len(calls) == 1:
                    return SimpleNamespace(returncode=0, stderr="", stdout="\n".join(
                        f"request id={item['id']} reached_limit=true" for item in sequence))
                return SimpleNamespace(returncode=2, stdout="", stderr="second crashed")

            with patch.object(adapter, "verify_pinned_assets", return_value={"verified": True}):
                with self.assertRaises(subprocess.CalledProcessError) as caught:
                    adapter.run_sequence(
                        [request(line_id="prior", output_path=str(root / "prior.wav"),
                                 sampling=sr.Sampling(seed=12))],
                        staging_dir=root / "stage", runner=runner)
            records = caught.exception.attempt_records["prior"]
            self.assertEqual([record["outcome"] for record in records],
                             ["generation_limit_reached", "runner_nonzero_exit"])
            self.assertEqual([record["seed"] for record in records], [12, 1012])
            self.assertEqual([Path(record["artifact"]).read_bytes() for record in records],
                             [wav_bytes(value=500), wav_bytes(value=800)])
            self.assertEqual([record["status"] for record in records],
                             ["failed", "failed"])

    def test_missing_completion_status_must_not_silently_approve_wav(self):
        with tempfile.TemporaryDirectory(dir=adapter.ROOT / "bin/staging") as directory:
            root = Path(directory)
            output = root / "unknown.wav"
            def runner(command, **kwargs):
                sequence = json.loads(Path(command[command.index("--request-sequence") + 1]).read_text())
                out_dir = Path(command[command.index("--out-dir") + 1])
                for item in sequence:
                    (out_dir / f"{item['id']}.wav").write_bytes(wav_bytes())
                return SimpleNamespace(returncode=0, stderr="", stdout="session wall_ms=3")
            with patch.object(adapter, "verify_pinned_assets", return_value={"verified": True}):
                with self.assertRaisesRegex(ValueError, "generation_limit_unknown"):
                    adapter.run_sequence([request(line_id="unknown", output_path=str(output))],
                                         staging_dir=root / "stage", runner=runner, retries=0)
            self.assertFalse(output.exists())


if __name__ == "__main__":
    unittest.main()
