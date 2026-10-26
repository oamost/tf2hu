import json
from pathlib import Path
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from run import pipeline_report


ROOT = Path(__file__).resolve().parents[1]


class PipelineReportTests(unittest.TestCase):
    def test_trackers_count_rows_and_keep_empty_tiers(self):
        with tempfile.TemporaryDirectory(dir=ROOT / "bin/staging") as directory:
            work = Path(directory) / "WORK.md"
            done = Path(directory) / "DONE.md"
            work.write_text(
                "## Tier 0 — Foundation\n\n| # | What | Why |\n|---|---|---|\n"
                "\n## Tier 1 — Empty tier\n\n| # | What | Why |\n|---|---|---|\n"
                "\n## Tier 2 — Production\n\n| # | What | Why |\n|---|---|---|\n"
                "| T2.3 | open work | reason |\n", encoding="utf-8")
            done.write_text(
                "## Tier 0 — Foundation\n\n| # | What | Why | Proof |\n"
                "|---|---|---|---|\n| T0.1 | done work | reason | proof |\n"
                "\n## Tier 1 — Empty tier\n\n| # | What | Why | Proof |\n"
                "|---|---|---|---|\n"
                "\n## Tier 2 — Production\n\n| # | What | Why | Proof |\n"
                "|---|---|---|---|\n| T2.1 | done work | reason | proof |\n",
                encoding="utf-8")
            result = pipeline_report.parse_trackers(work, done)
            self.assertEqual(result["tiers"][0]["done"], ["T0.1"])
            self.assertEqual(result["tiers"][1], {
                "title": "Empty tier", "done": [], "open": []})
            self.assertEqual(result["tiers"][2]["done"], ["T2.1"])
            self.assertEqual(result["tiers"][2]["open"], ["T2.3"])
            self.assertEqual(result["done_total"], 2)
            self.assertEqual(result["open_total"], 1)
            self.assertEqual(result["by_tier"][2], {
                "done": 1, "open": 1, "percent": 50.0})

    def test_production_rate_and_empty_log_eta(self):
        with tempfile.TemporaryDirectory(dir=ROOT / "bin/staging") as directory:
            log = Path(directory) / "synthetic.log"
            log.write_text(
                "[2026-01-01T00:00:00+00:00] [dub] [DUB] [INFO] batch-complete "
                "speaker=scout completed=10 offset=0\n"
                "[2026-01-01T00:20:00+00:00] [dub] [DUB] [INFO] batch-complete "
                "speaker=soldier completed=20 offset=10\n", encoding="utf-8")
            with patch.object(pipeline_report, "corpus_state", return_value={
                    "synthesize": 11933, "ledger_lines": 30}):
                result = pipeline_report.production_rate(log)
            self.assertEqual(result["samples"], 2)
            self.assertEqual(result["lines_done"], 30)
            self.assertEqual(result["wall_seconds"], 1200.0)
            self.assertEqual(result["lines_per_hour"], 90.0)
            self.assertEqual(round(result["eta_hours"], 2), 132.26)
            self.assertEqual(result["scope"], "current_run")
            self.assertEqual(result["segments"], 1)
            empty = Path(directory) / "empty.log"
            empty.touch()
            with patch.object(pipeline_report, "corpus_state", return_value={
                    "synthesize": 11933, "ledger_lines": 0}):
                unknown = pipeline_report.production_rate(empty)
            self.assertIsNone(unknown["lines_per_hour"])
            self.assertIsNone(unknown["eta_hours"])

    def test_production_rate_measures_only_the_latest_contiguous_run(self):
        with tempfile.TemporaryDirectory(dir=ROOT / "bin/staging") as directory:
            log = Path(directory) / "synthetic.log"
            log.write_text(
                "[2026-01-01T00:00:00+00:00] [dub] [DUB] [INFO] batch-complete "
                "speaker=scout completed=5 offset=0\n"
                "[2026-01-01T05:00:00+00:00] [dub] [DUB] [INFO] batch-complete "
                "speaker=spy completed=50 offset=0\n"
                "[2026-01-01T05:10:00+00:00] [dub] [DUB] [INFO] batch-complete "
                "speaker=spy completed=50 offset=50\n"
                "[2026-01-01T05:20:00+00:00] [dub] [DUB] [INFO] batch-complete "
                "speaker=unit completed=99999 offset=0\n", encoding="utf-8")
            with patch.object(pipeline_report, "corpus_state", return_value={
                    "synthesize": 11933, "ledger_lines": 100}):
                result = pipeline_report.production_rate(log)
            self.assertEqual(result["segments"], 2)
            self.assertEqual(result["samples"], 2)
            self.assertEqual(result["lines_done"], 100)
            self.assertEqual(result["wall_seconds"], 600.0)
            self.assertEqual(result["lines_per_hour"], 600.0)

    def test_renders_stages_tiers_and_unknown_eta(self):
        trackers = {"tiers": {0: {"title": "Foundation", "done": ["T0.1"], "open": []},
                              1: {"title": "Production", "done": [], "open": ["T1.1"]}},
                    "done_total": 1, "open_total": 1,
                    "by_tier": {0: {"done": 1, "open": 0, "percent": 100.0},
                                1: {"done": 0, "open": 1, "percent": 0.0}}}
        corpus = {"total": 3, "carried": 0, "dropped": 1, "synthesize": 2,
                  "ledger_lines": 2, "outputs_on_disk": 2,
                  "by_speaker": {"scout": 2}}
        rate = {"samples": 0, "lines_done": 0, "wall_seconds": 0.0,
                "lines_per_hour": None, "eta_hours": None}
        diagram = pipeline_report.render_diagram(trackers, corpus, rate)
        readiness = pipeline_report.render_readiness(trackers, corpus, rate)
        for text in (diagram, readiness):
            for stage in ("game VPK", "input/", "translation/", "mapping/",
                          "pipeline/", "synthesis", "RVC", "mastering", "output/",
                          "qa/", "run/install_dub.py"):
                self.assertIn(stage, text)
            self.assertIn("Tier 0", text)
            self.assertIn("Tier 1", text)
        self.assertIn("unknown", readiness.lower())
        self.assertNotIn("ETA: 0", readiness)

    def test_corpus_counts_derive_verdict_and_actual_files(self):
        with tempfile.TemporaryDirectory(dir=ROOT / "bin/staging") as directory:
            root = Path(directory)
            output1, output2 = root / "one.mp3", root / "two.mp3"
            output1.touch()
            output3 = root / "three.mp3"
            entries = [SimpleNamespace(verdict="drop", speaker="hhh", output_path=output1),
                       SimpleNamespace(verdict="translate", speaker="scout", output_path=output2),
                       SimpleNamespace(verdict="translate", speaker="scout", output_path=output3)]
            ledger = root / "ledger.json"
            ledger.write_text(json.dumps({"scout": {"L1": {}, "L2": {}}, "hhh": {"L3": {}}}),
                              encoding="utf-8")
            result = pipeline_report.corpus_state(entries, ledger)
            self.assertEqual(result["extracted"], 3)
            self.assertEqual(result["total"], 2)
            self.assertEqual(result["carried"], 0)
            self.assertEqual(result["dropped"], 1)
            self.assertEqual(result["synthesize"], 2)
            self.assertEqual(result["ledger_lines"], 3)
            self.assertEqual(result["outputs_on_disk"], 0)
            self.assertEqual(result["by_speaker"], {"scout": 2, "hhh": 1})

    def test_reporting_does_not_create_repository_files(self):
        with tempfile.TemporaryDirectory(dir=ROOT / "bin/staging") as directory:
            path = Path(directory) / "empty.log"
            path.touch()
            before = set(Path(directory).iterdir())
            pipeline_report.production_rate(path)
            self.assertEqual(set(Path(directory).iterdir()), before)


if __name__ == "__main__":
    unittest.main()
