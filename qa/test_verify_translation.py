import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from qa.verify_translation import build_report, main, tag_groups, verify_corpus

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

    def test_bracket_in_hungarian_fails_and_ellipsis_is_allowed(self):
        report = self.write(
            "TEST-0001\ta.mp3\tSzia [mocking].\t\n"
            "TEST-0002\tb.mp3\tSzia... még.\t\n")
        self.assertTrue(any("square bracket" in error for error in report["errors"]))
        self.assertFalse(any("ellipsis" in error for error in report["errors"]))

    def test_extended_header_with_documented_derived_columns_passes(self):
        extended = ("id\tpath\thungarian\ttags\toriginal_duration_sec\t"
                    "estimated_hu_syllables\trequired_syllables_per_second\t"
                    "timing_risk\ttts_text\tsuggested_shorter_hungarian\t"
                    "suggested_syllables_per_second\n")
        self.corpus.write_text(
            extended
            + "TEST-0001\ta.mp3\tSzia.\t[mocking]\t1.5\t3\t2.0\tLOW\t[mocking] Szia.\t\t\n"
            + "TEST-0002\tb.mp3\tSzia.\t\t0.9\t2\t2.2\tLOW\tSzia.\t\t\n",
            encoding="utf-8")
        report = verify_corpus(self.corpus, self.ids)
        self.assertEqual(report["errors"], [])
        self.assertEqual(report["rows"], 2)

    def test_unknown_trailing_column_fails(self):
        self.corpus.write_text(
            "id\tpath\thungarian\ttags\tmystery_column\n"
            "TEST-0001\ta.mp3\tSzia.\t[mocking]\tx\n"
            "TEST-0002\tb.mp3\tSzia.\t\ty\n",
            encoding="utf-8")
        report = verify_corpus(self.corpus, self.ids)
        self.assertTrue(any("unknown trailing column" in error
                            for error in report["errors"]))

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
        # The corpus is frozen: T6.11 applied both reviews speaker by speaker,
        # so any error now is a real regression, not work in progress.
        reports = build_report()
        self.assertEqual(len(reports), 18)
        errors = [(report["speaker"], error)
                  for report in reports for error in report["errors"]]
        self.assertEqual(errors, [])
        self.assertEqual(sum(report["rows"] for report in reports), 12006)

    def test_no_corpus_exceeds_its_recorded_syllable_baseline(self):
        baseline = {
            "administrator": 0, "blutarch": 3, "bombinomicon": 0,
            "bot_worker": 2, "demoman": 26, "engineer": 101,
            "heavy": 39, "mann_brothers": 8, "medic": 9,
            "merasmus": 68, "pauling": 1, "pyro": 0, "redmond": 1,
            "scout": 177, "sniper": 432, "soldier": 0, "spy": 19,
            "wheatley": 0,
        }
        reports = {report["speaker"]: report for report in build_report()}
        for speaker, report in reports.items():
            with self.subTest(speaker=speaker):
                self.assertLessEqual(len(report["warnings"]), baseline[speaker])


class TimingWarningClassificationTests(unittest.TestCase):
    def _warning(self, line_id, path, text, budget=1):
        with tempfile.TemporaryDirectory(dir="thirdparty/tmp") as directory:
            root = Path(directory)
            (root / "ids.tsv").write_text(f"id\tpath\n{line_id}\t{path}\n", encoding="utf-8")
            (root / "text.tsv").write_text(
                HEADER + f"{line_id}\t{path}\t{text}\t\n", encoding="utf-8")
            report = verify_corpus(root / "text.tsv", root / "ids.tsv",
                                   {line_id: (path, budget, 0.4)})
            self.assertEqual(report["errors"], [])
            return report["warnings"]

    def test_exact_stretched_text_is_explained_not_suppressed(self):
        warnings = self._warning("HEAVY-0118", "heavy_battlecry03.mp3", "Raaaaaaaaagh!", 6)
        self.assertEqual(len(warnings), 1)
        warning = warnings[0]
        self.assertIn("timing_class", warning)
        self.assertEqual(warning["timing_class"], "stretched_text_counter_artifact")
        self.assertEqual((warning["used"], warning["budget"]), (9, 6))
        self.assertEqual(warning["spoken_fit"], "unreviewed")

    def test_changed_text_or_path_cannot_inherit_a_counter_artifact_disposition(self):
        for path, text in (("heavy_battlecry03.mp3", "koordináta"),
                           ("different.mp3", "Raaaaaaaaagh!")):
            with self.subTest(path=path, text=text):
                warnings = self._warning("HEAVY-0118", path, text)
                self.assertEqual(len(warnings), 1)
                self.assertIn("timing_class", warnings[0])
                self.assertEqual(warnings[0]["timing_class"], "unclassified_timing_warning")

    def test_repeated_vowels_are_not_globally_collapsed_or_exempted(self):
        warnings = self._warning("TEST-0001", "test.mp3", "koordináta")
        self.assertEqual(warnings[0]["used"], 5)
        self.assertIn("timing_class", warnings[0])
        self.assertEqual(warnings[0]["timing_class"], "unclassified_timing_warning")

    def test_annotation_does_not_relax_the_strict_warning_threshold(self):
        self.assertEqual(self._warning("TEST-0001", "a.mp3", "a e i o u á", 5), [])
        warnings = self._warning("TEST-0001", "a.mp3", "a e i o u á é", 5)
        self.assertEqual(len(warnings), 1)
        self.assertEqual(warnings[0]["used"], 7)

    def test_current_corpus_retains_nine_artifacts_and_two_exact_source_slot_risks(self):
        reports = build_report()
        warnings = {w["id"]: w for report in reports for w in report["warnings"]}
        # 11 classified (9 artifacts + 2 source-slot risks) plus unclassified
        # warnings from the revised corpora (19 spy, 2 sniper, 1 scout,
        # 29 heavy, 7 engineer, 2 demoman, 8 mann_brothers). The pauling and
        # medic revisions shortened their former risk lines (PAULI-0197,
        # MEDIC-0146, MEDIC-0438), which no longer overrun their slots, so
        # those frozen dispositions are retired.
        self.assertEqual(len(warnings), 79)
        self.assertTrue(all("timing_class" in w for w in warnings.values()))
        artifacts = {"HEAVY-0118", "HEAVY-0120", "HEAVY-0282", "HEAVY-0621",
                     "HEAVY-0623", "HEAVY-0746", "HEAVY-0961", "HEAVY-0963",
                     "HEAVY-1086"}
        self.assertEqual({i for i, w in warnings.items()
                          if w["timing_class"] == "stretched_text_counter_artifact"}, artifacts)
        risks = {"HEAVY-1275": 0.399813, "MEDIC-0605": 0.321438}
        self.assertEqual({i for i, w in warnings.items()
                          if w["timing_class"] == "short_spoken_slot_risk"}, set(risks))
        for line_id, seconds in risks.items():
            self.assertEqual(warnings[line_id]["source_seconds"], seconds)
        self.assertTrue(all(w["spoken_fit"] == "unreviewed" for w in warnings.values()))

    def test_missing_duration_probe_does_not_fabricate_source_slot_or_spoken_fit(self):
        with mock.patch("subprocess.run", side_effect=FileNotFoundError("ffprobe")):
            reports = build_report()
        warnings = {w["id"]: w for report in reports for w in report["warnings"]}
        self.assertEqual(len(warnings), 79)
        for line_id in ("HEAVY-1275", "MEDIC-0605"):
            self.assertIsNone(warnings[line_id]["source_seconds"])
            self.assertEqual(warnings[line_id]["spoken_fit"], "unreviewed")

    def test_verbose_cli_exposes_precise_short_slot_measurement_and_pending_status(self):
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            status = main(["heavy", "--verbose"])
        self.assertEqual(status, 0)
        risk = next(line for line in output.getvalue().splitlines() if "HEAVY-1275" in line)
        self.assertIn("source=0.399813s", risk)
        self.assertIn("spoken-fit=unreviewed", risk)

    def test_verbose_cli_renders_missing_source_probe_as_unknown_not_zero(self):
        output = io.StringIO()
        with mock.patch("subprocess.run", side_effect=FileNotFoundError("ffprobe")), \
                contextlib.redirect_stdout(output):
            status = main(["heavy", "--verbose"])
        self.assertEqual(status, 0)
        risk = next(line for line in output.getvalue().splitlines() if "HEAVY-1275" in line)
        self.assertIn("source=unknown", risk)
        self.assertIn("spoken-fit=unreviewed", risk)

    def test_invalid_probe_duration_never_becomes_a_numeric_source_slot(self):
        for duration in (True, "NaN", "Infinity", "-0.5", "0", "invalid", None):
            with self.subTest(duration=duration):
                response = mock.Mock(stdout=json.dumps({"format": {"duration": duration}}))
                with mock.patch("subprocess.run", return_value=response):
                    reports = build_report(["heavy"])
                risk = next(w for w in reports[0]["warnings"] if w["id"] == "HEAVY-1275")
                self.assertIsNone(risk["source_seconds"])
                self.assertEqual(risk["spoken_fit"], "unreviewed")


if __name__ == "__main__":
    unittest.main()
