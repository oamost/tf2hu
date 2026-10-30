from __future__ import annotations

import ast
import hashlib
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from pipeline.component_contract import (
    DatasetRow,
    load_dataset_manifest,
    manifest_fingerprint,
    write_dataset_manifest,
)
from pipeline.text_normalizer import (
    count_syllables,
    ingest_and_normalize,
    normalize_dialogue,
    split_stage_annotation,
)
from pipeline.translator import (
    CallableTranslationBackend,
    TableLookupBackend,
    TranslationItem,
    translate_with_validation,
)


ROOT = Path(__file__).resolve().parents[1]


class ComponentContractTests(unittest.TestCase):
    def test_pipeline_components_have_no_forbidden_imports_or_game_names(self):
        forbidden_imports = {"mapping", "qa", "run"}
        game_names = {"tf2", "team fortress", "scout", "soldier", "pyro",
                      "demoman", "heavy", "engineer", "medic", "sniper", "spy"}
        for filename in ("component_contract.py", "text_normalizer.py", "translator.py"):
            source = (ROOT / "pipeline" / filename).read_text(encoding="utf-8")
            tree = ast.parse(source)
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    names = [alias.name.split(".")[0] for alias in node.names]
                elif isinstance(node, ast.ImportFrom):
                    names = [(node.module or "").split(".")[0]]
                else:
                    continue
                self.assertFalse(forbidden_imports.intersection(names), filename)
            lowered = source.lower()
            for name in game_names:
                self.assertNotIn(name, lowered, f"{filename}: {name}")

    def test_manifest_round_trip_sorting_and_fingerprint(self):
        rows = [
            DatasetRow("b", "speaker", "audio/b.wav", 1.2, "carry"),
            DatasetRow("a", "speaker", "audio/a.wav", 0.8, "translate", "Hello"),
        ]
        with tempfile.TemporaryDirectory(dir=ROOT / "bin/staging") as temp:
            path = Path(temp) / "manifest.tsv"
            digest = write_dataset_manifest(rows, path)
            self.assertEqual(load_dataset_manifest(path), sorted(rows, key=lambda row: row.item_id))
            self.assertEqual(digest, hashlib.sha256(path.read_bytes()).hexdigest())
            self.assertEqual(manifest_fingerprint(rows), manifest_fingerprint(list(reversed(rows))))

    def test_dataset_row_reports_invalid_fields(self):
        row = DatasetRow("", "", "", 0, "unknown")
        self.assertGreaterEqual(len(row.problems()), 5)
        self.assertTrue(DatasetRow("id", "s", "a.wav", 1, "translate").problems())


class TextNormalizerTests(unittest.TestCase):
    def test_normalization_and_stage_annotation(self):
        self.assertEqual(normalize_dialogue("  “Hi”   there…  "), '"Hi" there...')
        self.assertEqual(split_stage_annotation("[laughs] Hello (quietly)"), ("Hello", "[laughs] (quietly)"))

    def test_syllable_count_ignores_scoped_markup(self):
        self.assertEqual(count_syllables("<emphasis>hello</emphasis>"), count_syllables("hello"))

    def test_ingest_reports_control_bracket_and_unbalanced_tag(self):
        result = ingest_and_normalize("hello [stray <emphasis>world", seconds=0.5)
        self.assertTrue(any("bracket" in problem for problem in result.problems))
        self.assertTrue(any("tag" in problem for problem in result.problems))


class TranslatorTests(unittest.TestCase):
    def test_table_lookup_backend_and_glossary(self):
        items = [TranslationItem("one", "Keep Nova safe")]
        output = translate_with_validation(
            TableLookupBackend({"one": ("Nova maradjon biztonságban", "[angry]")}),
            items,
            never_translate=("Nova",),
        )
        self.assertEqual(output[0].target_text, "Nova maradjon biztonságban")
        self.assertEqual(output[0].problems, ())

    def test_callable_backend_and_validation_errors(self):
        backend = CallableTranslationBackend(
            "callable", lambda items, glossary: [("Elveszett!", "[not-a-tag]") for _ in items]
        )
        output = translate_with_validation(
            backend, [TranslationItem("one", "Nova is gone")], never_translate=("Nova",)
        )[0]
        self.assertTrue(any("Nova" in problem for problem in output.problems))
        self.assertTrue(any("tag" in problem.lower() for problem in output.problems))


class VoiceSynthRawCaptureTests(unittest.TestCase):
    """T6.57.capture.raw: per-attempt raw Drama capture at the synthesis boundary."""

    def _profile(self):
        from pipeline.voice_synth import SpeakerVoiceProfile
        from pipeline.synthesis_request import Reference
        return SpeakerVoiceProfile(
            speaker_id="unit",
            references=(Reference(audio_path="ref1.wav", text="Reference one"),))

    def _attempt(self, **overrides):
        from pipeline import take_lineage
        reference = take_lineage.ReferenceEvidence(
            index=0, text_sha256="b" * 64, audio_sha256="c" * 64, audio_bytes=1234)
        request = take_lineage.RequestEvidence(
            task="clon", text="Szia", options={"seed": 7},
            references=(reference,), identity_sha256="d" * 64)
        values = dict(component="drama3_adapter", component_version="drama3/1",
                      stage="drama3.raw", status="complete", outcome="accepted",
                      attempt=0, seed=7, part=1, part_count=1, request=request,
                      output_sha256="e" * 64, output_bytes=2048,
                      artifact="raw_0/l1.wav", selected=True)
        values.update(overrides)
        return take_lineage.record_to_dict(take_lineage.AttemptRecord(**values))

    def _run(self, adapter_items, line_ids=("l1",)):
        from pipeline.voice_synth import SynthLineSpec, synthesize_speaker_batch
        with tempfile.TemporaryDirectory(dir=ROOT / "bin/staging") as temp:
            def adapter(requests, **kwargs):
                return {"items": adapter_items, "session": {}}
            with mock.patch("pipeline.drama3_adapter.run_sequence", side_effect=adapter):
                return synthesize_speaker_batch(
                    self._profile(),
                    [SynthLineSpec(line_id, "Szia") for line_id in line_ids],
                    staging_dir=temp)

    def test_raw_capture_persists_per_attempt_bytes_hash_seed_and_ordered_references(self):
        items = [{"line_id": "l1", "output_path": "raw_0/l1.wav",
                  "attempt_records": [
                      self._attempt(),
                      self._attempt(attempt=1, seed=1007, selected=False,
                                    status="failed", outcome="generation_limit_reached",
                                    failure="generation_limit_reached",
                                    output_sha256=None, output_bytes=None,
                                    artifact=None)]}]
        result = self._run(items)
        capture = result["items"][0]["raw_capture"]
        self.assertEqual(len(capture["attempts"]), 2)
        first, second = capture["attempts"]
        self.assertEqual(first["attempt"], 0)
        self.assertEqual(first["seed"], 7)
        self.assertEqual(first["output_sha256"], "e" * 64)
        self.assertEqual(first["output_bytes"], 2048)
        self.assertTrue(first["selected"])
        self.assertEqual(first["references"], [
            {"index": 0, "text_sha256": "b" * 64,
             "audio_sha256": "c" * 64, "audio_bytes": 1234}])
        self.assertEqual(second["attempt"], 1)
        self.assertEqual(second["seed"], 1007)
        self.assertIsNone(second["output_sha256"])
        self.assertIsNone(second["output_bytes"])
        self.assertEqual(second["failure"], "generation_limit_reached")
        self.assertEqual(second["references"][0]["audio_sha256"], "c" * 64)

    def test_raw_capture_is_explicit_when_the_adapter_reports_no_attempts(self):
        result = self._run([{"line_id": "l1", "output_path": "raw_0/l1.wav"}])
        self.assertEqual(result["items"][0]["raw_capture"]["attempts"], [])

    def test_raw_capture_is_explicit_for_a_line_absent_from_the_adapter_session(self):
        result = self._run([], line_ids=("l1",))
        item = result["items"][0]
        self.assertEqual(item["line_id"], "l1")
        self.assertEqual(item["raw_capture"]["attempts"], [])
        self.assertEqual(item["stages"][0]["status"], "unknown")

    def test_raw_capture_rejects_invalid_attempt_records(self):
        broken = self._attempt()
        del broken["output_sha256"]
        with self.assertRaises(ValueError):
            self._run([{"line_id": "l1", "output_path": "raw_0/l1.wav",
                        "attempt_records": [broken]}])


if __name__ == "__main__":
    unittest.main()
