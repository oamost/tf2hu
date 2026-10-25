import tempfile
import unittest
from pathlib import Path

from qa.verify_translation import build_report, tag_groups, verify_corpus

HEADER = "id\tpath\thungarian\ttags\n"


class TagGroupTests(unittest.TestCase):
    def test_comma_is_part_of_one_token(self):
        self.assertEqual(tag_groups("[panicked, speaking fast]"),
                         ["[panicked, speaking fast]"])

    def test_adjacent_tags_are_separate_tokens(self):
        self.assertEqual(tag_groups("[whispering][mocking]"),
                         ["[whispering]", "[mocking]"])

    def test_spacing_and_case_are_normalised(self):
        self.assertEqual(tag_groups("  [ Mocking ]  "), ["[mocking]"])


class VerifyCorpusTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(dir="thirdparty/tmp")
        self.dir = Path(self.temp.name)
        self.ids = self.dir / "ids.tsv"
        self.ids.write_text(
            "id\tpath\nTEST-0001\ta.mp3\nTEST-0002\tb.mp3\n", encoding="utf-8")
        self.corpus = self.dir / "test.tsv"

    def tearDown(self):
        self.temp.cleanup()

    def write(self, body: str):
        self.corpus.write_text(HEADER + body, encoding="utf-8")
        return verify_corpus(self.corpus, self.ids)

    def test_clean_corpus_passes(self):
        report = self.write(
            "TEST-0001\ta.mp3\tSzia, világ.\t[mocking]\n"
            "TEST-0002\tb.mp3\tEz <emphasis>nagyon</emphasis> jó.\t\n")
        self.assertEqual(report["errors"], [])
        self.assertEqual(report["rows"], 2)

    def test_undocumented_tag_fails(self):
        report = self.write(
            "TEST-0001\ta.mp3\tSzia.\t[panicked]\n"
            "TEST-0002\tb.mp3\tSzia.\t\n")
        self.assertEqual(len(report["errors"]), 1)
        self.assertIn("undocumented tag [panicked]", report["errors"][0])

    def test_documented_comma_tag_passes(self):
        report = self.write(
            "TEST-0001\ta.mp3\tSzia.\t[panicked, speaking fast]\n"
            "TEST-0002\tb.mp3\tSzia.\t\n")
        self.assertEqual(report["errors"], [])

    def test_wrong_header_fails(self):
        self.corpus.write_text("id\tpath\thungarian\n", encoding="utf-8")
        report = verify_corpus(self.corpus, self.ids)
        self.assertTrue(report["errors"])
        self.assertIn("header", report["errors"][0])

    def test_reordered_ids_fail(self):
        report = self.write(
            "TEST-0002\tb.mp3\tSzia.\t\n"
            "TEST-0001\ta.mp3\tSzia.\t\n")
        # Each swapped row reports both its id and its path, so a swap of two
        # rows is four errors rather than one.
        self.assertEqual(len(report["errors"]), 4)
        self.assertIn("out of package order", report["errors"][0])
        self.assertIn("path", report["errors"][1])

    def test_missing_row_fails(self):
        report = self.write("TEST-0001\ta.mp3\tSzia.\t\n")
        self.assertTrue(any("rows but the package has" in error
                            for error in report["errors"]))

    def test_duplicate_id_fails(self):
        report = self.write(
            "TEST-0001\ta.mp3\tSzia.\t\n"
            "TEST-0001\ta.mp3\tSzia.\t\n")
        self.assertTrue(any("duplicate id" in error for error in report["errors"]))

    def test_wrong_path_fails(self):
        report = self.write(
            "TEST-0001\twrong.mp3\tSzia.\t\n"
            "TEST-0002\tb.mp3\tSzia.\t\n")
        self.assertTrue(any("path" in error for error in report["errors"]))

    def test_bracket_and_ellipsis_in_hungarian_fail(self):
        report = self.write(
            "TEST-0001\ta.mp3\tSzia [mocking].\t\n"
            "TEST-0002\tb.mp3\tSzia...\t\n")
        self.assertTrue(any("square bracket" in error for error in report["errors"]))
        self.assertTrue(any("ellipsis" in error for error in report["errors"]))

    def test_unclosed_scoped_tag_fails(self):
        report = self.write(
            "TEST-0001\ta.mp3\tEz <slow>lassú.\t\n"
            "TEST-0002\tb.mp3\tSzia.\t\n")
        self.assertTrue(any("unclosed word-scoped tag" in error
                            for error in report["errors"]))

    def test_scoped_tag_in_tag_column_fails(self):
        report = self.write(
            "TEST-0001\ta.mp3\tSzia.\t<whisper>\n"
            "TEST-0002\tb.mp3\tSzia.\t\n")
        self.assertTrue(any("tag column" in error for error in report["errors"]))

    def test_empty_hungarian_fails(self):
        report = self.write(
            "TEST-0001\ta.mp3\t   \t\n"
            "TEST-0002\tb.mp3\tSzia.\t\n")
        self.assertTrue(any("empty Hungarian" in error for error in report["errors"]))


class RealCorpusTests(unittest.TestCase):
    """The corpora are the gate every speaker edit must pass."""

    def test_every_corpus_is_structurally_sound(self):
        # Applying the tag review removes [panicked] speaker by speaker, so this
        # may only shrink.  Any other error is a real structural break.
        reports = build_report()
        self.assertEqual(len(reports), 18)
        errors = [(report["speaker"], error)
                  for report in reports for error in report["errors"]]
        for speaker, error in errors:
            self.assertIn("undocumented tag [panicked]", error, speaker)
        self.assertLessEqual(len(errors), 56)
        self.assertEqual(sum(report["rows"] for report in reports), 12006)

    def test_no_corpus_exceeds_its_recorded_syllable_baseline(self):
        baseline = {
            "administrator": 0, "blutarch": 3, "bombinomicon": 0,
            "bot_worker": 2, "demoman": 26, "engineer": 101,
            "heavy": 36, "mann_brothers": 0, "medic": 9,
            "merasmus": 68, "pauling": 1, "pyro": 0, "redmond": 1,
            "scout": 177, "sniper": 432, "soldier": 0, "spy": 0,
            "wheatley": 0,
        }
        reports = {report["speaker"]: report for report in build_report()}
        for speaker, report in reports.items():
            with self.subTest(speaker=speaker):
                self.assertLessEqual(len(report["warnings"]), baseline[speaker])


if __name__ == "__main__":
    unittest.main()
