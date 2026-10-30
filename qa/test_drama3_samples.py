"""Offline contract tests for the Drama 3 triple-take sample runner."""

import io
import json
import tempfile
import unittest
import wave
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from pipeline import drama3_adapter as adapter
from run import drama3_samples as samples


def wav_bytes(*, frames=4410, value=1000):
    with tempfile.TemporaryDirectory(dir=adapter.ROOT / "bin/staging") as directory:
        path = Path(directory) / "sample.wav"
        with wave.open(str(path), "wb") as wav:
            wav.setnchannels(1)
            wav.setsampwidth(2)
            wav.setframerate(44100)
            wav.writeframes(value.to_bytes(2, "little", signed=True) * frames)
        return path.read_bytes()


def silent_wav_bytes(*, frames=4410):
    return wav_bytes(frames=frames, value=0)


def row(line_id, tags="[neutral]", seconds=2.0, tts="szöveg", **extra):
    values = {"line_id": line_id, "rel_path": f"sound/{line_id.lower()}.mp3",
              "tts_text": tts, "tags": tags, "style": "", "seconds": seconds,
              "timing_risk": "LOW", "voice_speaker": "scout"}
    values.update(extra)
    return values


class SelectSampleLinesTests(unittest.TestCase):
    def test_select_sample_lines_is_deterministic_and_diverse(self):
        rows = []
        for i in range(25):
            rows.append(row(f"SCOUT-{i+1:04d}",
                            tags=f"[tag{i % 5}]",
                            seconds=1.0 + (i % 7) * 0.8,
                            timing_risk="REVIEW" if i % 4 == 0 else "LOW"))
        first = samples.select_sample_lines(rows, 10)
        second = samples.select_sample_lines(rows, 10)
        self.assertEqual(first, second)
        self.assertEqual(len(first), 10)
        self.assertGreaterEqual(len({r["tags"] for r in first}), 4)
        self.assertTrue(all(r["tts_text"] for r in first))
        self.assertEqual([r["line_id"] for r in first],
                         sorted(r["line_id"] for r in first))

    def test_select_sample_lines_skips_empty_tts_text(self):
        rows = [row(f"SCOUT-{i+1:04d}", tags=f"[tag{i % 3}]") for i in range(12)]
        rows[3]["tts_text"] = ""
        rows[7]["tts_text"] = "   "
        selected = samples.select_sample_lines(rows, 10)
        self.assertEqual(len(selected), 10)
        self.assertNotIn("SCOUT-0004", {r["line_id"] for r in selected})
        self.assertNotIn("SCOUT-0008", {r["line_id"] for r in selected})

    def test_select_sample_lines_returns_all_eligible_when_few(self):
        rows = [row(f"SCOUT-{i+1:04d}") for i in range(4)]
        self.assertEqual(len(samples.select_sample_lines(rows, 10)), 4)


class BuildSamplePlanTests(unittest.TestCase):
    def test_build_sample_plan_layout_and_seeds(self):
        with tempfile.TemporaryDirectory(dir=samples.ROOT / "bin/staging") as staging:
            plan = samples.build_sample_plan(speakers=["scout"], count=10, takes=3,
                                             staging_root=Path(staging))
            speaker = plan["speakers"]["scout"]
            self.assertEqual(len(speaker["lines"]), 10)
            for line in speaker["lines"]:
                self.assertEqual(line["drama3_seeds"], [42, 1042, 2042])
                self.assertEqual(len(line["drama3_paths"]), 3)
                self.assertEqual(len(line["rvc_paths"]), 3)
                for index in range(3):
                    take = f"take_{index+1:02d}"
                    self.assertTrue(
                        line["drama3_paths"][index].endswith(
                            f"drama3/scout/{line['line_id']}/{take}.wav"),
                        line["drama3_paths"][index])
                    self.assertTrue(
                        line["rvc_paths"][index].endswith(
                            f"rvc/scout/{line['line_id']}/{take}.wav"),
                        line["rvc_paths"][index])
                # The line's own recording must never be its own reference.
                ref_paths = {Path(p).name for p, _ in line["refs"]}
                self.assertNotIn(Path(line["rel_path"]).name, ref_paths)
                self.assertTrue(line["tts_text"].strip())
            self.assertTrue(speaker["model_dir"].endswith("/scout"))
            self.assertTrue(speaker["model_hash"])
            self.assertTrue(speaker["rvc_seed"] is not None
                            and 0 <= speaker["rvc_seed"] <= 2**32 - 1)


class DryRunTests(unittest.TestCase):
    def test_dry_run_prints_plan_without_writes(self):
        with tempfile.TemporaryDirectory(dir=samples.ROOT / "bin/staging") as staging:
            with patch("sys.stdout", new=io.StringIO()) as fake_stdout:
                exit_code = samples.main(["--dry-run", "--speakers", "scout",
                                          "--staging-root", staging])
            text = fake_stdout.getvalue()
            self.assertEqual(exit_code, 0)
            plan = json.loads(text)
            self.assertEqual(len(plan["speakers"]["scout"]["lines"]), 10)
            for line in plan["speakers"]["scout"]["lines"]:
                self.assertEqual(len(line["drama3_paths"]), 3)
            self.assertFalse((Path(staging) / "drama3").exists())
            self.assertFalse((Path(staging) / "rvc").exists())


class RunSamplesTests(unittest.TestCase):
    def _fake_drama_runner(self):
        def fake_runner(command, **kwargs):
            command = [str(item) for item in command]
            if "--request-sequence" in command:
                sequence_path = Path(command[command.index("--request-sequence") + 1])
                sequence = json.loads(sequence_path.read_text(encoding="utf-8"))
                out_dir = Path(command[command.index("--out-dir") + 1])
                for item in sequence:
                    (out_dir / f"{item['id']}.wav").write_bytes(wav_bytes())
                return SimpleNamespace(
                    returncode=0,
                    stdout=("session prepare_ms=2 wall_ms=3 family=fish_drama3 "
                            "task=clon mode=cuda\n" + "\n".join(
                                f"request id={item['id']} reached_limit=false"
                                for item in sequence)),
                    stderr="")
            # ffmpeg reference preparation: write a RIFF header to the last arg.
            Path(command[-1]).write_bytes(b"RIFF" + b"fake reference wav")
            return SimpleNamespace(returncode=0, stdout="", stderr="")
        return fake_runner

    def _fake_rvc_runner(self, *, silent_for=()):
        def fake_runner(command, **kwargs):
            command = [str(item) for item in command]
            source = Path(command[command.index("--input") + 1])
            target = Path(command[command.index("--output") + 1])
            for wav_file in sorted(source.rglob("*.wav")):
                relative = wav_file.relative_to(source)
                destination = target / relative
                destination.parent.mkdir(parents=True, exist_ok=True)
                destination.write_bytes(
                    silent_wav_bytes() if relative.parts[0] in silent_for
                    else wav_bytes())
            return SimpleNamespace(returncode=0, stdout="", stderr="")
        return fake_runner

    def _tiny_plan(self, staging: Path, takes=3):
        plan = samples.build_sample_plan(speakers=["scout"], count=2, takes=takes,
                                         staging_root=staging)
        plan["speakers"]["scout"]["lines"] = plan["speakers"]["scout"]["lines"][:2]
        return plan

    def _adapter_options(self, root: Path):
        model, cli, spec = root / "model", root / "cli", root / "spec"
        model.write_bytes(b"m")
        cli.write_bytes(b"cli")
        spec.write_bytes(b"spec")
        runtime = root / "runtime"
        runtime.mkdir()
        for name in adapter.REQUIRED_RUNTIME_LIBS:
            (runtime / name).touch()
        return {"model_path": model, "cli_path": cli, "spec_path": spec,
                "runtime_dir": runtime, "tmp_dir": root / "tmp"}

    def test_run_samples_writes_all_takes_per_speaker(self):
        with tempfile.TemporaryDirectory(dir=samples.ROOT / "bin/staging") as staging:
            root = Path(staging)
            plan = self._tiny_plan(root)
            with patch.object(adapter, "verify_pinned_assets",
                              return_value={"verified": True}):
                result = samples.run_samples(
                    plan, adapter_runner=self._fake_drama_runner(),
                    rvc_runner=self._fake_rvc_runner(),
                    skip_gpu_check=True, adapter_options=self._adapter_options(root))
            for line in plan["speakers"]["scout"]["lines"]:
                for take in ("take_01", "take_02", "take_03"):
                    drama = Path(line["line_id"]) / take
                    self.assertTrue(Path(line["drama3_paths"][0]).parent.is_dir())
                    self.assertTrue(
                        (Path(line["drama3_paths"][0]).parent /
                         f"{take}.wav").is_file(), drama)
                    self.assertTrue(
                        (Path(line["rvc_paths"][0]).parent /
                         f"{take}.wav").is_file(), drama)
            self.assertEqual(result["written"], 12)
            self.assertFalse(result["warnings"])
            manifest = json.loads(
                (root / "samples_manifest.json").read_text(encoding="utf-8"))
            self.assertEqual(len(manifest["speakers"]["scout"]["lines"]), 2)
            entry = manifest["speakers"]["scout"]["lines"][0]
            self.assertEqual(entry["drama3_seeds"], [42, 1042, 2042])
            self.assertTrue(entry["files"]["take_01"]["drama3_sha256"])
            self.assertTrue(entry["files"]["take_01"]["rvc_sha256"])

    def test_run_samples_keeps_take_when_preservation_qa_flags(self):
        with tempfile.TemporaryDirectory(dir=samples.ROOT / "bin/staging") as staging:
            root = Path(staging)
            plan = self._tiny_plan(root, takes=1)
            flagged = plan["speakers"]["scout"]["lines"][0]["line_id"]
            with patch.object(adapter, "verify_pinned_assets",
                              return_value={"verified": True}):
                result = samples.run_samples(
                    plan, adapter_runner=self._fake_drama_runner(),
                    rvc_runner=self._fake_rvc_runner(silent_for={flagged}),
                    skip_gpu_check=True, adapter_options=self._adapter_options(root))
            take_dir = Path(plan["speakers"]["scout"]["lines"][0]["rvc_paths"][0]).parent
            self.assertTrue((take_dir / "take_01.wav").is_file())
            self.assertEqual(len(result["warnings"]), 1)
            self.assertEqual(result["warnings"][0]["line_id"], flagged)
            self.assertTrue(result["warnings"][0]["problems"])

    def test_run_samples_fails_honest_on_missing_model(self):
        with tempfile.TemporaryDirectory(dir=samples.ROOT / "bin/staging") as staging:
            root = Path(staging)
            plan = self._tiny_plan(root, takes=1)
            missing = root / "empty_model_store"
            missing.mkdir()
            (missing / "scout").mkdir()
            for line in plan["speakers"]["scout"]["lines"]:
                line["model_dir"] = str(missing / "scout")
            plan["speakers"]["scout"]["model_dir"] = str(missing / "scout")
            with self.assertRaises(FileNotFoundError) as raised:
                samples.run_samples(plan, adapter_runner=self._fake_drama_runner(),
                                    rvc_runner=self._fake_rvc_runner(),
                                    skip_gpu_check=True, skip_rvc=False,
                                    adapter_options=self._adapter_options(root))
            self.assertIn("scout", str(raised.exception))


if __name__ == "__main__":
    unittest.main()
