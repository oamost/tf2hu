"""Audition clipboard flags must not silently become owner approvals."""
import csv
import hashlib
import io
import json
import tempfile
import unittest
from pathlib import Path

from qa import audition_verdicts as verdicts


ROOT = Path(__file__).resolve().parents[1]
MODEL = "a" * 64
OLDER = "b" * 64


def take(speaker="scout", line_id="S1", model=MODEL, donor=""):
    return dict(speaker=speaker, line_id=line_id, model_sha256=model,
                voice_donor=donor)


def flag(line_id="S1", speaker="scout", verdict="ok", model=MODEL, note=""):
    return dict(id=f"{speaker}:{line_id}", speaker=speaker,
                kind="identity-base", verdict=verdict, preference="", note=note,
                model_sha256=model)


class SummaryTests(unittest.TestCase):
    def test_all_ok_is_recommended_and_mechanical(self):
        summary = verdicts.summarise_flags([flag(), flag("S2")],
                                           [take(), take(line_id="S2")])
        self.assertEqual(summary["scout"], {
            "speaker": "scout", "total": 2, "judged": 2, "unjudged": 0,
            "ok": 2, "bad": 0, "bad_lines": [], "model_sha256": MODEL,
            "voice_donor": "", "recommendation": "accept"})
        result = verdicts.signoff_commands(summary, date="2026-10-27", seed=42)
        self.assertEqual(result["refusals"], {})
        self.assertEqual(result["commands"]["scout"], {
            "date": "2026-10-27", "speaker": "scout", "verdict": "accept",
            "basis": "owner-ear", "seed": 42, "note": "2/2 lines judged ok"})

    def test_bad_refuses_and_names_line_and_note(self):
        summary = verdicts.summarise_flags([flag(verdict="bad", note="wrong voice")], [take()])
        self.assertEqual(summary["scout"]["bad_lines"], [{"line_id": "S1", "note": "wrong voice"}])
        result = verdicts.signoff_commands(summary, date="2026-10-27", seed=42)
        self.assertNotIn("scout", result["commands"])
        self.assertIn("S1", result["refusals"]["scout"])

    def test_unjudged_and_note_only_are_not_approval(self):
        summary = verdicts.summarise_flags([flag(note="listen again", verdict="")],
                                           [take(), take(line_id="S2")])
        self.assertEqual((summary["scout"]["judged"], summary["scout"]["unjudged"]), (0, 2))
        self.assertEqual(summary["scout"]["recommendation"], "pending")
        self.assertIn("2 unjudged", verdicts.signoff_commands(
            summary, date="2026-10-27", seed=42)["refusals"]["scout"])

    def test_zero_flags_still_reports_pending(self):
        summary = verdicts.summarise_flags([], [take()])
        self.assertEqual(summary["scout"]["unjudged"], 1)
        self.assertEqual(summary["scout"]["recommendation"], "pending")

    def test_invalid_flag_identifies_offending_row(self):
        cases = [(flag("missing"), "unknown"),
                 ({**flag(), "speaker": "heavy"}, "mismatch"),
                 (flag(verdict="maybe"), "verdict"),
                 (flag(model=OLDER), "model"),
                 (flag(model=""), "model")]
        for bad, message in cases:
            with self.subTest(bad=bad, message=message), self.assertRaisesRegex(
                    ValueError, r"row 2 .*" + message):
                verdicts.summarise_flags([bad], [take()])

    def test_duplicate_flag_and_sidecar_identify_rows(self):
        with self.assertRaisesRegex(ValueError, "row 3 .*duplicate"):
            verdicts.summarise_flags([flag(), flag()], [take()])
        with self.assertRaisesRegex(ValueError, "row 3 .*duplicate"):
            verdicts.summarise_flags([], [take(), take()])

    def test_deterministic_for_unsorted_inputs(self):
        flags = [flag("S2", verdict="bad", note="accent"), flag()]
        takes = [take(line_id="S2"), take(), take("heavy", "H1")]
        one = verdicts.summarise_flags(flags, takes)
        two = verdicts.summarise_flags(list(reversed(flags)), list(reversed(takes)))
        self.assertEqual(json.dumps(one), json.dumps(two))

    def test_explicit_override_requires_reason_and_verdict(self):
        summary = verdicts.summarise_flags([], [take()])
        self.assertNotIn("scout", verdicts.signoff_commands(
            summary, date="2026-10-27", seed=42, overrides={"scout": {"note": "reason"}})["commands"])
        result = verdicts.signoff_commands(summary, date="2026-10-27", seed=42,
            overrides={"scout": {"note": "Owner explicitly accepted", "verdict": "accept"}})
        self.assertEqual(result["commands"]["scout"]["verdict"], "accept")

    def test_donor_acceptance_is_owner_ear_and_names_the_borrowed_voice(self):
        summary = verdicts.summarise_flags([flag("B1", "bot_worker")],
                                           [take("bot_worker", "B1", donor="scout")])
        result = verdicts.signoff_commands(summary, date="2026-10-27", seed=42)
        self.assertNotIn("bot_worker", result["refusals"])
        command = result["commands"]["bot_worker"]
        self.assertEqual((command["verdict"], command["basis"]), ("accept", "owner-ear"))
        self.assertIn("borrowed scout model", command["note"])

    def test_donor_rejection_vetoes_the_donor(self):
        summary = verdicts.summarise_flags([flag("B1", "bot_worker", verdict="bad")],
                                           [take("bot_worker", "B1", donor="scout")])
        result = verdicts.signoff_commands(
            summary, date="2026-10-27", seed=42,
            overrides={"bot_worker": {"note": "donor voice rejected by ear", "verdict": "reject"}})
        self.assertEqual(result["commands"]["bot_worker"]["basis"], "owner-ear-veto-donor")


class CliTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(dir=ROOT / "thirdparty/tmp")
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        (self.root / "listen.html").write_text("audition", encoding="utf-8")
        (self.root / "selection.json").write_text(json.dumps({"seed": 42, "speakers": {
            "scout": [{"line_id": "S1"}], "heavy": [{"line_id": "H1"}]}}))
        with (self.root / "audition.tsv").open("w", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=("speaker", "line_id", "model_sha256", "voice_donor"), delimiter="\t")
            writer.writeheader()
            writer.writerows([take(), take("heavy", "H1")])
        self.bind_page()
        self.flags = self.root / "flags.tsv"
        self.flags.write_text("id\tspeaker\tkind\tverdict\tpreference\tnote\n"
                              "scout:S1\tscout\tidentity-base\tok\t\t\n", encoding="utf-8")

    def bind_page(self):
        metadata = {"schema": 1,
                    "audition_sha256": hashlib.sha256((self.root / "audition.tsv").read_bytes()).hexdigest(),
                    "selection_sha256": hashlib.sha256((self.root / "selection.json").read_bytes()).hexdigest()}
        (self.root / "listen.html").write_text(
            "<html>audition</html>\n<!-- tf2hu-audition-binding: "
            + json.dumps(metadata) + " -->\n", encoding="utf-8")

    def run_cli(self, *extra):
        out, err = io.StringIO(), io.StringIO()
        from contextlib import redirect_stdout, redirect_stderr
        with redirect_stdout(out), redirect_stderr(err):
            code = verdicts.main(["--audition-dir", str(self.root), "--flags", str(self.flags), *extra])
        return code, out.getvalue(), err.getvalue()

    def test_missing_model_provenance_rejects_export_by_row(self):
        code, _, error = self.run_cli()
        self.assertEqual(code, 1)
        self.assertIn("row 2", error)
        self.assertIn("model", error)

    def test_cli_json_and_table_preserve_pending_speaker(self):
        binding = ["--model-sha256", "scout=" + MODEL]
        code, text, _ = self.run_cli(*binding, "--json", "--date", "2026-10-27")
        self.assertEqual(code, 0)
        document = json.loads(text)
        self.assertEqual(document["summary"]["heavy"]["unjudged"], 1)
        self.assertEqual(document["commands"]["scout"]["basis"], "owner-ear")
        code, text, _ = self.run_cli(*binding, "--date", "2026-10-27")
        self.assertEqual(code, 0)
        self.assertIn("heavy", text)
        self.assertIn("unjudged", text)

    def test_write_signoffs_refuses_ambiguity_without_writing(self):
        code, _, error = self.run_cli("--model-sha256", "scout=" + MODEL,
                                      "--date", "2026-10-27", "--write-signoffs",
                                      "--record", str(self.root / "record.tsv"))
        self.assertEqual(code, 1)
        self.assertIn("heavy", error)
        self.assertFalse((self.root / "record.tsv").exists())

    def test_cli_catches_superseded_model_hash(self):
        code, _, error = self.run_cli("--model-sha256", "scout=" + OLDER)
        self.assertEqual(code, 1)
        self.assertIn("row 2", error)
        self.assertIn("model", error)

    def test_complete_flags_write_page_and_model_bound_rows(self):
        with self.flags.open("a", encoding="utf-8") as stream:
            stream.write("heavy:H1\theavy\tidentity-base\tok\t\t\n")
        record = self.root / "record.tsv"
        options = ("--model-sha256", "scout=" + MODEL, "--model-sha256", "heavy=" + MODEL,
                   "--date", "2026-10-27", "--write-signoffs", "--record", str(record))
        code, _, error = self.run_cli(*options)
        self.assertEqual(code, 0, error)
        with record.open(newline="") as handle:
            rows = list(csv.DictReader(handle, delimiter="\t"))
        self.assertEqual([row["speaker"] for row in rows], ["heavy", "scout"])
        self.assertTrue(all(row["basis"] == "owner-ear" and row["model_sha256"] == MODEL
                            for row in rows))
        before = record.read_bytes()
        code, _, error = self.run_cli(*options)
        self.assertEqual(code, 1)
        self.assertIn("duplicate", error)
        self.assertEqual(record.read_bytes(), before)

    def test_selection_mismatch_refuses_write_without_creating_record(self):
        (self.root / "selection.json").write_text(json.dumps({"seed": 42, "speakers": {
            "scout": [{"line_id": "different"}], "heavy": [{"line_id": "H1"}]}}))
        record = self.root / "record.tsv"
        code, _, error = self.run_cli("--model-sha256", "scout=" + MODEL,
                                      "--date", "2026-10-27", "--write-signoffs",
                                      "--record", str(record))
        self.assertEqual(code, 1)
        self.assertIn("selection.json", error)
        self.assertFalse(record.exists())
