"""Speaker-boundary regression tests for returned translation blocks."""

import contextlib
import io
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from mapping import ingest_translation as ingest
from pipeline.drama3_tags import EVENTS, VOCABULARY


class IngestTagTests(unittest.TestCase):
    def test_published_compound_direction(self):
        self.assertEqual(ingest.check_tags("[panicked, speaking fast]"), [])

    def test_all_published_directions_and_events(self):
        for tag in [row[0] for row in VOCABULARY] + [row[0] for row in EVENTS]:
            with self.subTest(tag=tag):
                self.assertEqual(ingest.check_tags(tag), [])

    def test_legacy_standalone_tags_and_empty_field_still_work(self):
        for tags in ("", "[panicked]", "[speaking fast]", " [EXCITED] "):
            with self.subTest(tags=tags):
                self.assertEqual(ingest.check_tags(tags), [])

    def test_unknown_compounds_unknown_singles_and_empty_brackets_are_rejected(self):
        for tags in ("[angry, speaking fast]", "[panicked, dancing]", "[dancing]", "[]", "[  ]"):
            with self.subTest(tags=tags):
                self.assertTrue(ingest.check_tags(tags))


class IngestIsolationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(dir="thirdparty/tmp")
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.corpus = self.root / "translation"
        self.corpus.mkdir()
        self.packages = self.root / "packages"
        for speaker, entries in {
            "scout": (("SCOUT-0001", "scout.mp3"), ("SCOUT-0002", "scout2.mp3")),
            "sniper": (("SNIPE-0001", "sniper.mp3"),),
            "mann_brothers": (("MB-0001", "mann.mp3"),),
        }.items():
            directory = self.packages / speaker
            directory.mkdir(parents=True)
            (directory / "ids.tsv").write_text(
                "id\tpath\n" + "".join(f"{line_id}\t{path}\n" for line_id, path in entries),
                encoding="utf-8",
            )
            (directory / "lines.md").write_text("synthetic package\n", encoding="utf-8")
        budgets = {
            "SCOUT-0001": ("scout.mp3", 10, 2.0),
            "SCOUT-0002": ("scout2.mp3", 10, 2.0),
            "SNIPE-0001": ("sniper.mp3", 10, 2.0),
            "MB-0001": ("mann.mp3", 10, 2.0),
        }
        patcher = patch.object(ingest, "budget_table", return_value=budgets)
        patcher.start()
        self.addCleanup(patcher.stop)
        patcher = patch.object(ingest, "CORPUS", str(self.corpus))
        patcher.start()
        self.addCleanup(patcher.stop)
        patcher = patch.object(ingest, "PACKAGES", str(self.packages))
        patcher.start()
        self.addCleanup(patcher.stop)

    def ingest(self, speaker, text, *flags):
        answer = self.root / "answer.txt"
        answer.write_text(text, encoding="utf-8")
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            status = ingest.main([speaker, str(answer), *flags])
        return status, output.getvalue()

    def test_foreign_only_rejected_without_corpus_file(self):
        status, output = self.ingest("scout", "SNIPE-0001|Szia!|[excited]\n")
        self.assertEqual(status, 1)
        self.assertIn("SNIPE-0001", output)
        self.assertFalse((self.corpus / "scout.tsv").exists())

    def test_published_compound_tag_survives_ingest_unchanged(self):
        status, output = self.ingest("scout", "SCOUT-0001|Futás!|[panicked, speaking fast]\n")
        self.assertEqual(status, 0, output)
        self.assertEqual(
            (self.corpus / "scout.tsv").read_text(encoding="utf-8"),
            "id\tpath\thungarian\ttags\nSCOUT-0001\tscout.mp3\tFutás!\t[panicked, speaking fast]\n",
        )

    def test_reingest_preserves_derived_enrichment_columns(self):
        # Seed a corpus that already carries derived timing/enrichment columns.
        target = self.corpus / "scout.tsv"
        target.write_text(
            "id\tpath\thungarian\ttags\toriginal_duration_sec\t"
            "estimated_hu_syllables\trequired_syllables_per_second\t"
            "timing_risk\ttts_text\tsuggested_shorter_hungarian\t"
            "suggested_syllables_per_second\n"
            "SCOUT-0001\tscout.mp3\tFutás!\t[panicked, speaking fast]\t2.0\t4"
            "\t2.0\tLOW\t[panicked, speaking fast] Futás!\t\t\n",
            encoding="utf-8")
        # Re-ingesting the identical line must keep the derived cells intact.
        status, _ = self.ingest("scout", "SCOUT-0001|Futás!|[panicked, speaking fast]\n")
        self.assertEqual(status, 0)
        content = target.read_text(encoding="utf-8")
        self.assertIn("original_duration_sec", content)
        self.assertIn(
            "SCOUT-0001\tscout.mp3\tFutás!\t[panicked, speaking fast]\t2.0\t4"
            "\t2.0\tLOW\t[panicked, speaking fast] Futás!",
            content)

    def test_mixed_block_accepts_requested_rows_only_and_reports_failure(self):
        status, output = self.ingest(
            "scout", "SCOUT-0001|Szia!|[excited]\nSNIPE-0001|Viszlát!|[excited]\n"
        )
        self.assertEqual(status, 1)
        self.assertIn("SNIPE-0001", output)
        self.assertEqual(
            (self.corpus / "scout.tsv").read_text(encoding="utf-8"),
            "id\tpath\thungarian\ttags\nSCOUT-0001\tscout.mp3\tSzia!\t[excited]\n",
        )

    def test_requested_rows_append_and_idempotently_preserve_approved_text(self):
        first, _ = self.ingest("scout", "SCOUT-0001|Szia!|[excited]\n")
        self.assertEqual(first, 0)
        existing = (self.corpus / "scout.tsv").read_text(encoding="utf-8")
        again, _ = self.ingest("scout", "SCOUT-0001|Szia!|[excited]\n")
        self.assertEqual(again, 0)
        self.assertEqual((self.corpus / "scout.tsv").read_text(encoding="utf-8"), existing)
        appended, output = self.ingest("scout", "SCOUT-0002|Helló!|[excited]\n")
        self.assertEqual(appended, 0)
        self.assertNotIn("package lines not answered yet:", output)
        self.assertEqual(
            (self.corpus / "scout.tsv").read_text(encoding="utf-8"),
            existing + "SCOUT-0002\tscout2.mp3\tHelló!\t[excited]\n",
        )

    def test_existing_translation_requires_explicit_revision(self):
        self.ingest("scout", "SCOUT-0001|Szia!|[excited]\n")
        target = self.corpus / "scout.tsv"
        original = target.read_text(encoding="utf-8")
        status, output = self.ingest("scout", "SCOUT-0001|Helló!|[excited]\n")
        self.assertEqual(status, 1)
        self.assertIn("--accept-revisions", output)
        self.assertEqual(target.read_text(encoding="utf-8"), original)
        status, _ = self.ingest("scout", "SCOUT-0001|Helló!|[excited]\n", "--accept-revisions")
        self.assertEqual(status, 0)
        self.assertIn("SCOUT-0001\tscout.mp3\tHelló!\t[excited]\n", target.read_text(encoding="utf-8"))

    def test_multiword_prefix_accepts_its_own_id_only(self):
        status, _ = self.ingest("mann_brothers", "MB-0001|Szia!|[excited]\n")
        self.assertEqual(status, 0)
        self.assertIn("MB-0001\tmann.mp3", (self.corpus / "mann_brothers.tsv").read_text(encoding="utf-8"))

    def test_unknown_speaker_does_not_create_arbitrary_corpus_file(self):
        status, output = self.ingest("not_a_package", "SCOUT-0001|Szia!|[excited]\n")
        self.assertEqual(status, 1)
        self.assertIn("unknown speaker package", output)
        self.assertFalse((self.corpus / "not_a_package.tsv").exists())

    def test_unknown_speaker_with_colliding_five_letter_prefix_is_rejected(self):
        status, output = self.ingest("scoutish", "SCOUT-0001|Szia!|[excited]\n")
        self.assertEqual(status, 1)
        self.assertIn("unknown speaker package", output)
        self.assertFalse((self.corpus / "scoutish.tsv").exists())

    def test_unknown_multiword_speaker_with_colliding_initials_is_rejected(self):
        status, output = self.ingest("mystery_brother", "MB-0001|Szia!|[excited]\n")
        self.assertEqual(status, 1)
        self.assertIn("unknown speaker package", output)
        self.assertFalse((self.corpus / "mystery_brother.tsv").exists())

    def test_path_traversal_speaker_cannot_escape_corpus(self):
        status, output = self.ingest("../scout", "SCOUT-0001|Szia!|[excited]\n")
        self.assertEqual(status, 1)
        self.assertIn("unknown speaker package", output)
        self.assertFalse((self.root / "scout.tsv").exists())


if __name__ == "__main__":
    unittest.main()
