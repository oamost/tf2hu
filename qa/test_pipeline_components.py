from __future__ import annotations

import ast
import hashlib
import tempfile
import unittest
from pathlib import Path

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


if __name__ == "__main__":
    unittest.main()
