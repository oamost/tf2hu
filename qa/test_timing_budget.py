import json
import subprocess
import sys
import unittest

from qa.timing_budget import is_warning, build_report


class TimingBudgetTests(unittest.TestCase):
    def test_threshold_is_strictly_greater_than_one_point_two(self):
        self.assertFalse(is_warning(12, 10))
        self.assertTrue(is_warning(13, 10))

    def test_no_corpus_exceeds_its_recorded_warning_baseline(self):
        # The baseline is the measurement T6.9 was opened with, before any
        # review-driven edit landed.  Applying the reviews may only lower it:
        # a speaker that gains a warning has regressed, and this catches that
        # without pinning the exact count, which would fail on every honest fix.
        baseline = {
            "administrator": 0, "blutarch": 3, "bombinomicon": 0,
            "bot_worker": 2, "demoman": 26, "engineer": 101,
            "heavy": 36, "mann_brothers": 0, "medic": 9,
            "merasmus": 68, "pauling": 1, "pyro": 0, "redmond": 1,
            "scout": 177, "sniper": 432, "soldier": 0, "spy": 0,
            "wheatley": 0,
        }
        report = build_report()
        counts = {speaker["speaker"]: speaker["warning_count"]
                  for speaker in report["speakers"]}
        self.assertEqual(set(counts), set(baseline))
        for speaker, count in counts.items():
            with self.subTest(speaker=speaker):
                self.assertLessEqual(count, baseline[speaker])
        self.assertLessEqual(sum(counts.values()), sum(baseline.values()))

    def test_json_cli_is_stable_and_has_expected_keys(self):
        command = [sys.executable, "-m", "qa.timing_budget", "--json"]
        first = subprocess.check_output(command, text=True)
        second = subprocess.check_output(command, text=True)
        self.assertEqual(first, second)
        report = json.loads(first)
        self.assertEqual(set(report), {"speakers", "warnings"})
        self.assertTrue({"speaker", "rows", "warning_count", "worst_overrun"}
                        <= set(report["speakers"][0]))
        self.assertTrue({"id", "speaker", "path", "seconds", "budget",
                         "allowed_syllables", "used_syllables",
                         "overrun_ratio", "hungarian"}
                        <= set(report["warnings"][0]))


if __name__ == "__main__":
    unittest.main()
