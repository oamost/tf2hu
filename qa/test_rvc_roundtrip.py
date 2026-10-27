import math
from array import array
import tempfile
import unittest
import wave
from pathlib import Path
from unittest.mock import patch

from qa.rvc_roundtrip import evaluate_gate, resolve_clips, similarity, convert_clip
from pipeline.rvc_convert import RvcParams, build_rvc_command, preservation_metrics
from qa.audio_qa import token_similarity


ROOT = Path(__file__).resolve().parents[1]


class GateTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(dir=ROOT / "thirdparty/tmp")
        self.addCleanup(temp.cleanup)
        self.input_root = Path(temp.name) / "input"
        self.input_root.mkdir()
        self.evidence_file = self.input_root / "phonemes.txt"
        self.evidence_file.write_text("".join(
            f"vo/{role}{i}.mp3\n[Textless]\n"
            for role, count in (("train", 3), ("holdout", 2)) for i in range(count))
            + "vo/textless.mp3\n[Textless]\n")
        binding = patch("qa.rvc_roundtrip.INPUT_ROOT", self.input_root, create=True)
        binding.start()
        self.addCleanup(binding.stop)

    @staticmethod
    def clean_metrics(envelope=.50):
        return {"source_duration_s": .5, "converted_duration_s": .5,
                "duration_delta_s": 0., "envelope_correlation": envelope,
                "voiced_ratio_delta": 0., "clipping_ratio": 0., "problems": []}

    def test_frozen_gate_accepts_metrics_and_binds_hashes(self):
        result = evaluate_gate(self.rows(), "model-hash")
        self.assertEqual(result["status"], "PASS")
        self.assertEqual(result["acceptance_basis"], "asr")
        self.assertEqual(result["criteria_version"], "textless-v2")
        self.assertEqual(len(result["evidence_sha256"]), 64)

    def test_text_bearing_thresholds_are_unchanged(self):
        for index in (0, 3):
            with self.subTest(index=index):
                rows = self.rows()
                rows[index]["idx0"] -= .001
                self.assertEqual(evaluate_gate(rows, "h")["status"], "FAIL")

    def test_pyro_shaped_textless_set_uses_envelope_not_bad_asr(self):
        rows = self.rows()
        for row in rows:
            row.update(textless=True, envelope=.830573,
                       idx0=.298316 if row["role"] == "train" else .335381)
        result = evaluate_gate(rows, "h")
        self.assertEqual(result["status"], "PASS")
        self.assertEqual(result["acceptance_basis"], "textless")
        self.assertEqual(result["role_basis"], {"train": "textless", "holdout": "textless"})
        self.assertIsNone(result["train_idx0_mean"])
        self.assertIsNone(result["holdout_idx0_mean"])
        for row in rows:
            row["textless"] = False
        lexical = evaluate_gate(rows, "h")
        self.assertEqual(lexical["status"], "FAIL")
        self.assertEqual(lexical["acceptance_basis"], "asr")
        self.assertNotEqual(result["evidence_sha256"], lexical["evidence_sha256"])

    def test_textless_requires_finite_envelope_and_conversion_identity(self):
        for field, value in (("envelope", .49), ("envelope", None),
                             ("envelope", math.nan), ("envelope", math.inf),
                             ("idx0", math.nan), ("converted_sha256", None)):
            with self.subTest(field=field, value=value):
                rows = self.rows()
                for row in rows:
                    row["textless"] = True
                rows[0][field] = value
                self.assertNotEqual(evaluate_gate(rows, "h")["status"], "PASS")

    def test_textless_does_not_require_an_asr_metric(self):
        rows = self.rows()
        for row in rows:
            row["textless"] = True
            del row["idx0"]
        self.assertEqual(evaluate_gate(rows, "h")["status"], "PASS")

    def test_unknown_textless_flag_is_blocked_including_legacy_rows(self):
        for value in (None, "false", "true", "unknown", 0, 1, []):
            with self.subTest(value=value):
                rows = self.rows()
                rows[0]["textless"] = value
                result = evaluate_gate(rows, "h")
                self.assertEqual(result["status"], "BLOCKED")
                self.assertTrue(any("textless" in r for r in result["reasons"]))
        rows = self.rows()
        del rows[0]["textless"]
        self.assertEqual(evaluate_gate(rows, "h")["status"], "BLOCKED")

    def test_mixed_role_reports_both_bases_and_cannot_hide_bad_asr(self):
        rows = self.rows()
        rows.append({**rows[0], "name": "textless.wav", "clip_sha256": "other",
                     "textless": True, "idx0": .01,
                     "textless_evidence": "input/phonemes.txt:11-12 [Textless]"})
        result = evaluate_gate(rows, "h")
        self.assertEqual(result["status"], "PASS")
        self.assertEqual(result["acceptance_basis"], "mixed")
        self.assertEqual(result["role_basis"], {"train": "mixed", "holdout": "asr"})
        self.assertAlmostEqual(result["train_idx0_mean"], .80)
        rows[0]["idx0"] = 0
        self.assertEqual(evaluate_gate(rows, "h")["status"], "FAIL")

    def test_textless_cannot_fill_text_bearing_sample_quota(self):
        for index in (0, 3):
            with self.subTest(index=index):
                rows = self.rows()
                rows[index]["textless"] = True
                result = evaluate_gate(rows, "h")
                self.assertEqual(result["status"], "BLOCKED")
                self.assertTrue(any("text-bearing" in r for r in result["reasons"]))

    def test_asr_role_and_textless_role_report_overall_mix(self):
        rows = self.rows()
        for row in rows[3:]:
            row.update(textless=True, idx0=.01)
        result = evaluate_gate(rows, "h")
        self.assertEqual(result["status"], "PASS")
        self.assertEqual(result["acceptance_basis"], "mixed")
        self.assertEqual(result["role_basis"], {"train": "asr", "holdout": "textless"})
        self.assertIsNone(result["holdout_idx0_mean"])

    def test_textless_still_requires_full_role_sample_counts(self):
        rows = self.rows()
        for row in rows:
            row["textless"] = True
        for index in (0, 3):
            with self.subTest(index=index):
                subset = rows[:index] + rows[index + 1:]
                self.assertEqual(evaluate_gate(subset, "h")["status"], "BLOCKED")

    def test_textless_identity_requirements_are_not_waived(self):
        for field, index in (("name", 1), ("clip_sha256", 1), ("clip_sha256", 3)):
            with self.subTest(field=field, index=index):
                rows = self.rows()
                for row in rows:
                    row["textless"] = True
                rows[index][field] = rows[0][field]
                self.assertEqual(evaluate_gate(rows, "h")["status"], "BLOCKED")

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

    def test_textless_requires_resolvable_game_marker_for_the_same_clip(self):
        invalid = (None, "", "   ", "input/missing.txt:1-2 [Textless]",
                   "input/phonemes.txt:999-1000 [Textless]",
                   "input/phonemes.txt: no matching phoneme/lexical entry",
                   "input/phonemes.txt:1-1 [Textless]",
                   "input/phonemes.txt:3-4 [Textless]",
                   "../phonemes.txt:1-2 [Textless]",
                   "clip-manifest:abc:line:2")
        for evidence in invalid:
            with self.subTest(evidence=evidence):
                rows = self.rows()
                for row in rows:
                    row["textless"] = True
                if evidence is None:
                    rows[0].pop("textless_evidence")
                else:
                    rows[0]["textless_evidence"] = evidence
                verdict = evaluate_gate(rows, "h")
                self.assertEqual(verdict["status"], "BLOCKED")
                self.assertTrue(any("evidence" in r for r in verdict["reasons"]))

    def test_textless_evidence_cannot_escape_input_through_symlink(self):
        outside = self.input_root.parent / "outside.txt"
        outside.write_text("vo/train0.mp3\n[Textless]\n")
        (self.input_root / "link.txt").symlink_to(outside)
        rows = self.rows()
        for row in rows:
            row["textless"] = True
        rows[0].update(textless=True, textless_evidence="input/link.txt:1-2 [Textless]")
        self.assertEqual(evaluate_gate(rows, "h")["status"], "BLOCKED")

    def test_textless_evidence_digest_binds_cited_game_bytes(self):
        rows = self.rows()
        for row in rows:
            row["textless"] = True
        first = evaluate_gate(rows, "h")
        self.evidence_file.write_text(self.evidence_file.read_text() + "// new game content\n")
        second = evaluate_gate(rows, "h")
        self.assertEqual(first["status"], "PASS")
        self.assertEqual(second["status"], "PASS")
        self.assertNotEqual(first["evidence_sha256"], second["evidence_sha256"])

    def test_unrelated_legacy_encoding_does_not_hide_valid_game_citation(self):
        self.evidence_file.write_bytes(self.evidence_file.read_bytes() + b"// game prose\x92\n")
        rows = self.rows()
        for row in rows:
            row["textless"] = True
        self.assertEqual(evaluate_gate(rows, "h")["status"], "PASS")

    def test_clipped_textless_audio_rejected_and_clean_audio_passes(self):
        source = self.input_root.parent / "source.wav"
        converted = self.input_root.parent / "converted.wav"
        for sample, status in ((32767, "FAIL"), (1000, "PASS")):
            for path, value in ((source, 1000), (converted, sample)):
                with wave.open(str(path), "wb") as wav:
                    wav.setparams((1, 2, 48000, 0, "NONE", "not compressed"))
                    wav.writeframes(array("h", [value] * 24000).tobytes())
            metrics = preservation_metrics(source, converted)
            self.assertEqual(metrics["envelope_correlation"], 1.)
            self.assertEqual(metrics["clipping_ratio"], 1. if sample == 32767 else 0.)
            rows = self.rows()
            for row in rows:
                row.update(textless=True, envelope=1., preservation=metrics)
            verdict = evaluate_gate(rows, "h")
            self.assertEqual(verdict["status"], status)
            self.assertEqual(verdict["checks"]["clips"][0]["preservation"], metrics)
            self.assertEqual(verdict["checks"]["thresholds"]["max_clipping_ratio"], .05)

    def test_preservation_failures_apply_to_both_bases(self):
        for textless in (False, True):
            for field, value in (("clipping_ratio", .050001), ("duration_delta_s", .150001),
                                 ("source_duration_s", 0.), ("converted_duration_s", 0.),
                                 ("clipping_ratio", math.nan), ("duration_delta_s", math.inf),
                                 ("voiced_ratio_delta", math.nan),
                                 ("problems", ["converted audio is silent"])):
                with self.subTest(textless=textless, field=field, value=value):
                    rows = self.rows()
                    for row in rows:
                        row["textless"] = textless
                    rows[0]["preservation"][field] = value
                    self.assertEqual(evaluate_gate(rows, "h")["status"], "FAIL")

    def test_preservation_boundary_and_recorded_evidence_identity(self):
        rows = self.rows()
        rows[0]["preservation"].update(clipping_ratio=.05, duration_delta_s=.15,
                                       source_duration_s=.1, converted_duration_s=.25)
        first = evaluate_gate(rows, "h")
        self.assertEqual(first["status"], "PASS")
        rows[0]["preservation"]["clipping_ratio"] = .04
        second = evaluate_gate(rows, "h")
        self.assertNotEqual(first["evidence_sha256"], second["evidence_sha256"])

    def test_legacy_report_without_preservation_measurements_blocks_not_passes(self):
        rows = self.rows()
        for row in rows:
            row.pop("preservation")
        verdict = evaluate_gate(rows, "h")
        self.assertEqual(verdict["status"], "BLOCKED")
        self.assertTrue(any("preservation" in r for r in verdict["reasons"]))
        self.assertAlmostEqual(verdict["train_idx0_mean"], .80)
        self.assertAlmostEqual(verdict["holdout_idx0_mean"], .75)

    def test_missing_or_unmeasurable_preservation_is_blocked(self):
        for value in ({}, None, {"measurement_error": "expected 16-bit PCM WAV"}):
            rows = self.rows()
            rows[0]["preservation"] = value
            self.assertEqual(evaluate_gate(rows, "h")["status"], "BLOCKED")

    def rows(self):
        return [{"role": role, "textless": False, "idx0": score, "idx050": .01, "envelope": .50,
                 "name": f"{role}{i}.wav", "clip_sha256": f"clip-{role}-{i}",
                 "converted_sha256": f"out-{role}-{i}", "preservation": self.clean_metrics(),
                 "textless_evidence": f"input/phonemes.txt:{offset + i * 2 + 1}-{offset + i * 2 + 2} [Textless]"}
                for role, count, score, offset in (("train", 3, .80, 0), ("holdout", 2, .75, 6))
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

    def test_resolve_clips_forwards_textless_flag_and_evidence(self):
        with tempfile.TemporaryDirectory(dir=ROOT / "thirdparty/tmp") as temp:
            root = Path(temp)
            for role in ("train", "holdout"):
                (root / role).mkdir()
            tsv = root / "clips.tsv"
            tsv.write_text("role\tname\ttextless\tevidence\n"
                           "train\tquiet.wav\ttrue\tphoneme registry line 1\n"
                           "holdout\tspeech.wav\tfalse\tphoneme registry line 2\n")
            resolved = resolve_clips(root, tsv)
            self.assertEqual([item["textless"] for item in resolved], [True, False])
            self.assertEqual(resolved[0]["textless_evidence"], "phoneme registry line 1")
            self.assertEqual(resolved[1]["textless"], False)

    def test_unknown_textless_tsv_value_is_forwarded_as_unknown(self):
        from qa.rvc_roundtrip import clip_declarations
        with tempfile.TemporaryDirectory(dir=ROOT / "thirdparty/tmp") as temp:
            tsv = Path(temp) / "clips.tsv"
            tsv.write_text("role\tname\ttextless\ntrain\ta.wav\tmaybe\n")
            self.assertIsNone(clip_declarations(tsv)[("train", "a.wav")]["textless"])

    def test_declared_textless_manifest_runs_without_asr_and_records_evidence(self):
        from qa.rvc_roundtrip import run
        with tempfile.TemporaryDirectory(dir=ROOT / "thirdparty/tmp") as temp:
            root = Path(temp)
            lines = ["role\tname\ttextless\tevidence"]
            for role, count in (("train", 3), ("holdout", 2)):
                for i in range(count):
                    path = root / role / f"{role}{i}.wav"
                    path.parent.mkdir(exist_ok=True)
                    path.write_bytes(f"{role}{i}".encode())
                    offset = 0 if role == "train" else 6
                    lines.append(f"{role}\t{path.name}\ttrue\tinput/phonemes.txt:"
                                 f"{offset + i * 2 + 1}-{offset + i * 2 + 2} [Textless]")
            manifest = root / "clips.tsv"
            manifest.write_text("\n".join(lines) + "\n")
            model = {"model_hash": "h", "model_path": root / "model.pth", "index_path": None}

            def convert(command, source, destination):
                destination.write_bytes(source.read_bytes())

            with patch("qa.rvc_roundtrip.verify_rvc_model", return_value=model), \
                 patch("qa.rvc_roundtrip.load_asr") as load, \
                 patch("qa.rvc_roundtrip.transcribe") as transcribe, \
                 patch("qa.rvc_roundtrip.convert_clip", side_effect=convert), \
                 patch("qa.rvc_roundtrip.preservation_metrics", return_value=self.clean_metrics(.83)):
                result = run(root, root, root / "out", clips=manifest)
                self.assertEqual(result["gate"]["status"], "PASS")
                self.assertEqual(result["gate"]["acceptance_basis"], "textless")
                self.assertTrue(all(c["textless"] is True and c["textless_evidence"]
                                    for c in result["clips"]))
                load.assert_not_called()
                transcribe.assert_not_called()
                clipped = self.clean_metrics(.83)
                clipped.update(clipping_ratio=1., problems=["clipping ratio 1.000 exceeds 0.050"])
                with patch("qa.rvc_roundtrip.preservation_metrics", return_value=clipped):
                    rejected = run(root, root, root / "out", clips=manifest)
                self.assertEqual(rejected["gate"]["status"], "FAIL")
                self.assertEqual(rejected["clips"][0]["preservation"], clipped)
                with patch("qa.rvc_roundtrip.preservation_metrics", side_effect=wave.Error("unknown format: 3")):
                    unmeasurable = run(root, root, root / "out", clips=manifest)
                self.assertEqual(unmeasurable["gate"]["status"], "BLOCKED")
                self.assertIn("measurement_error", unmeasurable["clips"][0]["preservation"])
                manifest.write_text("\n".join(line.rsplit("\t", 1)[0] for line in lines) + "\n")
                missing = run(root, root, root / "out", clips=manifest)
                self.assertEqual(missing["gate"]["status"], "BLOCKED")
                for flag in ("unknown", "", "1", "True"):
                    with self.subTest(flag=flag):
                        manifest.write_text(("\n".join(lines) + "\n").replace("\ttrue", f"\t{flag}", 1))
                        blocked = run(root, root, root / "out", clips=manifest)
                        self.assertEqual(blocked["gate"]["status"], "BLOCKED")
                        load.assert_not_called()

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
                    selected.append({"role": role, "name": path.name, "path": path,
                                     "textless": False,
                                     "textless_evidence": "test-default"})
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
                    selected.append({"role": role, "name": path.name, "path": path,
                                     "textless": False,
                                     "textless_evidence": "test-default"})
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

    def test_conversion_failure_reports_the_converter_own_stderr(self):
        with tempfile.TemporaryDirectory(dir=ROOT / "thirdparty/tmp") as temp:
            root = Path(temp); source = root / "source.wav"; source.write_bytes(b"source")
            destination = root / "converted.wav"
            with patch("qa.rvc_roundtrip.subprocess.run") as child:
                child.return_value.returncode = 1
                child.return_value.stdout = "loading model"
                child.return_value.stderr = "Traceback\nRuntimeError: index shape mismatch"
                with self.assertRaises(RuntimeError) as raised:
                    convert_clip(["x"], source, destination)
            message = str(raised.exception)
            self.assertIn("rc=1", message)
            self.assertIn("index shape mismatch", message)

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
                    selected.append({"role": role, "name": path.name, "path": path,
                                     "textless": False,
                                     "textless_evidence": "test-default"})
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
                 patch("qa.rvc_roundtrip.preservation_metrics", return_value=self.clean_metrics(.9)):
                result = run(root, root, root / "out", seed=42)
            self.assertEqual(result["gate"]["status"], "PASS")
            self.assertTrue(all(c["textless"] is False for c in result["clips"]))
            self.assertEqual(result["gate"]["acceptance_basis"], "asr")
            self.assertEqual(result["protocol"]["seed"], 42)
            self.assertEqual(result["protocol"]["mode"], "seeded-v1")
            self.assertEqual(len(commands), 10)
            self.assertTrue(all(command[command.index("--seed") + 1] == "42" for command in commands))


if __name__ == "__main__":
    unittest.main()
