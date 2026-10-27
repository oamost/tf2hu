"""Tests for the owner-facing identity audition renderer."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from run.audition import DEFAULT_ROOT, ROOT, _forced_accept, _take_path, main


def plan_for(lines, *, model_hash="0" * 64):
    return {"blocked_reason": None, "rvc_model_hash": model_hash,
            "pending_lines": lines}


def line(line_id, rel_path="compmode/example_01.mp3", seconds=2.0,
         hungarian="Szia barátom", english="Hi friend"):
    return {"line_id": line_id, "rel_path": rel_path, "variant": "base",
            "seconds": seconds, "hungarian": hungarian, "english": english}


class ForcedAcceptTests(unittest.TestCase):
    def test_measurement_is_kept_while_the_line_is_still_written(self):
        gate = mock.Mock(return_value={"reports": [{"passed": False, "similarity": 0.21}]})
        wrapped = _forced_accept(gate)
        result = wrapped([{"id": "L1"}], language="hu")
        report = result["reports"][0]
        self.assertTrue(report["passed"])
        self.assertFalse(report["audition_passed"])
        self.assertEqual(report["similarity"], 0.21)
        gate.assert_called_once_with([{"id": "L1"}], language="hu")

    def test_a_gate_that_returns_no_reports_is_passed_through_unchanged(self):
        wrapped = _forced_accept(lambda items, **kwargs: None)
        self.assertIsNone(wrapped([]))

    def test_every_report_is_forced_and_not_only_the_first(self):
        wrapped = _forced_accept(lambda items, **kwargs: {
            "reports": [{"passed": False}, {"passed": True}]})
        reports = wrapped([])["reports"]
        self.assertEqual([report["passed"] for report in reports], [True, True])
        self.assertEqual([report["audition_passed"] for report in reports],
                         [False, True])


class TakePathTests(unittest.TestCase):
    def test_take_lands_under_sound_vo_mirroring_the_game_path(self):
        path = _take_path(Path("/stage/output"), "compmode/a_01.mp3")
        self.assertEqual(path, Path("/stage/output/sound/vo/compmode/a_01.mp3"))

    def test_default_root_is_inside_staging_not_output(self):
        self.assertEqual(DEFAULT_ROOT, ROOT / "bin/staging/audition")
        self.assertNotEqual(DEFAULT_ROOT, ROOT / "output")


class MainTests(unittest.TestCase):
    def test_missing_take_fails_closed_and_names_the_line(self):
        with tempfile.TemporaryDirectory(dir=ROOT / "bin/staging") as directory:
            with mock.patch("run.generate_dub.plan_speaker",
                            return_value=plan_for([line("L1")])):
                with self.assertRaises(RuntimeError) as raised:
                    main(["--speakers", "unit", "--count", "1", "--skip-render",
                          "--root", directory])
        self.assertIn("unit:L1", str(raised.exception))

    def test_blocked_speaker_stops_before_any_render(self):
        blocked = {"blocked_reason": "rvc model missing", "rvc_model_hash": None,
                   "pending_lines": []}
        with tempfile.TemporaryDirectory(dir=ROOT / "bin/staging") as directory:
            with mock.patch("run.generate_dub.plan_speaker", return_value=blocked), \
                    mock.patch("run.generate_dub.run_dub") as run:
                with self.assertRaises(RuntimeError) as raised:
                    main(["--speakers", "unit", "--root", directory])
        self.assertIn("rvc model missing", str(raised.exception))
        run.assert_not_called()

    def test_page_and_sidecar_record_the_model_that_produced_each_take(self):
        model_hash = "a" * 64
        plan = plan_for([line("L1")], model_hash=model_hash)
        with tempfile.TemporaryDirectory(dir=ROOT / "bin/staging") as directory:
            take = Path(directory) / "output/sound/vo/compmode/example_01.mp3"
            take.parent.mkdir(parents=True)
            take.write_bytes(b"fake-take")
            with mock.patch("run.generate_dub.plan_speaker", return_value=plan), \
                    mock.patch("qa.listening_page.write_page",
                               return_value=Path(directory) / "listen.html") as page:
                main(["--speakers", "unit", "--count", "1", "--skip-render",
                      "--root", directory])
            items = page.call_args.args[0]
            self.assertEqual(len(items), 1)
            self.assertEqual(items[0]["id"], "unit:L1")
            self.assertTrue(items[0]["english_audio"].endswith("sound/vo/compmode/example_01.mp3"))
            self.assertTrue(items[0]["hungarian_audio"].endswith("example_01.mp3"))
            rows = (Path(directory) / "audition.tsv").read_text().splitlines()
            self.assertEqual(rows[0].split("\t")[0], "speaker")
            self.assertEqual(rows[1].split("\t")[0], "unit")
            self.assertEqual(rows[1].split("\t")[-1], model_hash)
            selection = json.loads((Path(directory) / "selection.json").read_text())
            self.assertEqual(selection["speakers"]["unit"][0]["line_id"], "L1")

    def test_shortfall_is_reported_instead_of_failing_the_page(self):
        with tempfile.TemporaryDirectory(dir=ROOT / "bin/staging") as directory:
            take = Path(directory) / "output/sound/vo/compmode/example_01.mp3"
            take.parent.mkdir(parents=True)
            take.write_bytes(b"fake-take")
            with mock.patch("run.generate_dub.plan_speaker",
                            return_value=plan_for([line("L1")])), \
                    mock.patch("qa.listening_page.write_page",
                               return_value=Path(directory) / "listen.html"):
                code = main(["--speakers", "unit", "--count", "10", "--skip-render",
                             "--root", directory])
        self.assertEqual(code, 0)


if __name__ == "__main__":
    unittest.main()
