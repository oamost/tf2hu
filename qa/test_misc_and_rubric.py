import tempfile
import unittest
from pathlib import Path

from qa.misc_audio_audit import audit_misc_vpk
from qa.subjective_rubric import (
    INGAME_CHECKLIST,
    SubjectiveVerdict,
    build_spot_check_sample,
    load_signoff_tsv,
    summarize_signoffs,
    write_signoff_tsv,
)


ROOT = Path(__file__).resolve().parent.parent


class MiscAudioAuditTests(unittest.TestCase):
    def test_real_misc_vpk_is_completely_classified(self):
        summary = audit_misc_vpk(report_out=None)
        self.assertEqual(summary["total_audio_entries"], 3229)
        self.assertEqual(summary["commentary_mp3_count"], 49)
        self.assertEqual(len(summary["coach_wavs"]), 5)
        self.assertEqual(summary["unaccounted_count"], 0)
        self.assertEqual(sum(summary["by_category"].values()), 3229)


class SubjectiveRubricTests(unittest.TestCase):
    def test_verdict_threshold_requires_mean_and_no_dimension_below_three(self):
        passed = SubjectiveVerdict("id", "speaker", "reviewer", 4, 4, 4, 4, 4)
        low_mean = SubjectiveVerdict("id", "speaker", "reviewer", 3, 3, 3, 3, 3)
        low_dimension = SubjectiveVerdict("id", "speaker", "reviewer", 5, 5, 5, 5, 2)
        self.assertTrue(passed.passed())
        self.assertFalse(low_mean.passed())
        self.assertGreaterEqual(low_dimension.mean_score(), 4.0)
        self.assertFalse(low_dimension.passed())
        self.assertEqual(low_dimension.problems(), [])

    def test_signoffs_round_trip_in_staging(self):
        verdicts = [SubjectiveVerdict("L-1", "scout", "owner", 5, 4, 4, 3, 5,
                                      "clear\tline\nnext")]
        with tempfile.TemporaryDirectory(dir=ROOT / "bin/staging") as temp:
            path = Path(temp) / "signoffs.tsv"
            text = write_signoff_tsv(verdicts, path)
            self.assertEqual(path.read_text(encoding="utf-8"), text)
            self.assertEqual(load_signoff_tsv(path), verdicts)
        summary = summarize_signoffs(verdicts)
        self.assertEqual(summary["total_reviewed"], 1)
        self.assertEqual(summary["pass_count"], 1)
        self.assertTrue(summary["ready"])

    def test_spot_check_sample_is_deterministic_and_covers_18_speakers(self):
        first = build_spot_check_sample(per_speaker=5)
        second = build_spot_check_sample(per_speaker=5)
        self.assertEqual(first, second)
        self.assertEqual(len(first), 90)
        self.assertEqual(len({item["speaker"] for item in first}), 18)

    def test_ingame_checklist_covers_all_translated_voice_owners(self):
        owners = {path.stem for path in (ROOT / "translation").glob("*.tsv")}
        covered = {speaker for step in INGAME_CHECKLIST
                   for speaker in step.get("speakers", ())}
        self.assertEqual(len(owners), 18)
        self.assertEqual(len(covered), 20)
        self.assertTrue(owners <= covered, sorted(owners - covered))


if __name__ == "__main__":
    unittest.main()
