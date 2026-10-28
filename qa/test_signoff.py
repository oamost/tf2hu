"""Durable audition judgments are append-only and bound to page evidence."""
from collections import Counter
import csv
import hashlib
import io
import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from qa import signoff
from qa.diagnostic_selection import OWNER_REVIEW, OWNER_REVIEW_SHA256


ROOT = Path(__file__).resolve().parents[1]
MODEL = "a" * 64


class SignoffTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(dir=ROOT / "thirdparty/tmp")
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.page = self.root / "listen.html"
        self.page.write_bytes(b"<html>audition</html>\n")
        self.evidence = self.root / "audition.tsv"
        self.evidence.write_text(
            "speaker\tline_id\tmodel_sha256\n"
            f"pyro\tP1\t{MODEL}\npyro\tP2\t{MODEL}\n"
            f"bot_worker\tB1\t{MODEL}\nscout\tS1\t{MODEL}\n",
            encoding="utf-8")
        self.selection = self.root / "selection.json"
        self.selection.write_text('{"seed":42}\n', encoding="utf-8")
        self.bind_page()
        self.path = self.root / "signoff.tsv"
        self.store = signoff.SignoffStore(self.root, self.path)

    def bind_page(self, payload=None):
        metadata = payload if payload is not None else {
            "schema": 1,
            "audition_sha256": hashlib.sha256(self.evidence.read_bytes()).hexdigest(),
            "selection_sha256": hashlib.sha256(self.selection.read_bytes()).hexdigest(),
        }
        self.page.write_text("<html>audition</html>\n<!-- tf2hu-audition-binding: "
                             + json.dumps(metadata) + " -->\n", encoding="utf-8")

    def append(self, **changes):
        values = dict(date="2026-10-27", speaker="pyro", verdict="accept",
                      basis="owner-ear", seed=42, note="Owner approved in chat.")
        values.update(changes)
        return self.store.append(**values)

    def test_pyro_acceptance_remains_an_ear_judgment_not_a_gate(self):
        row = self.append()
        self.assertEqual(row["verdict"], "accept")
        self.assertEqual(row["basis"], "owner-ear")
        result = self.store.verdict_for("pyro")
        self.assertEqual(result["verdict"], "accept")
        self.assertFalse(result["stale"])
        self.assertNotIn("PASS", json.dumps(result))
        self.assertNotIn("passed", result)

    def test_owner_ear_accessor_requires_current_hash_latest_accept_and_explicit_basis(self):
        self.assertIsNone(self.store.owner_ear_acceptance_for("pyro", MODEL))
        self.append()
        self.assertEqual(self.store.owner_ear_acceptance_for("pyro", MODEL),
                         {"basis": "owner-ear", "date": "2026-10-27"})
        self.assertIsNone(self.store.owner_ear_acceptance_for("pyro", "b" * 64))
        self.append(date="2026-10-28", verdict="reject")
        self.assertIsNone(self.store.owner_ear_acceptance_for("pyro", MODEL))
        self.append(speaker="scout", basis="gate")
        self.assertIsNone(self.store.owner_ear_acceptance_for("scout", MODEL))

    def test_pyro_cannot_be_written_with_gate_basis(self):
        for verdict in ("accept", "reject", "PASS"):
            with self.subTest(verdict=verdict), self.assertRaises(ValueError):
                self.append(verdict=verdict, basis="gate")
        self.assertFalse(self.path.exists())

    def test_reader_rejects_a_hand_edited_pyro_gate_acceptance(self):
        self.append()
        self.path.write_text(self.path.read_text().replace("owner-ear", "gate"))
        with self.assertRaises(ValueError):
            self.store.verdict_for("pyro")

    def test_donor_veto_is_recorded_and_readable(self):
        self.append(speaker="bot_worker", verdict="reject",
                    basis="owner-ear-veto-donor", note="Scout donor rejected by ear.")
        result = self.store.verdict_for("bot_worker")
        self.assertEqual(result["verdict"], "reject")
        self.assertEqual(result["basis"], "owner-ear-veto-donor")
        self.assertFalse(result["stale"])

    def test_appending_preserves_all_prior_bytes_and_exact_columns(self):
        self.append()
        before = self.path.read_bytes()
        self.append(date="2026-10-28", verdict="reject", note="Later review")
        self.assertTrue(self.path.read_bytes().startswith(before))
        with self.path.open(newline="") as handle:
            reader = csv.DictReader(handle, delimiter="\t")
            self.assertEqual(reader.fieldnames, list(signoff.COLUMNS))
            self.assertEqual(len(list(reader)), 2)

    def test_identical_append_refused_without_changing_bytes(self):
        self.append()
        before = self.path.read_bytes()
        with self.assertRaisesRegex(ValueError, "duplicate"):
            self.append()
        self.assertEqual(self.path.read_bytes(), before)

    def test_same_day_rejection_supersedes_acceptance_without_erasing_history(self):
        self.append()
        before = self.path.read_bytes()
        self.append(verdict="reject", note="Changed my mind")
        self.assertTrue(self.path.read_bytes().startswith(before))
        self.assertEqual(len(self.store.rows()), 2)
        self.assertEqual(self.store.verdict_for("pyro")["verdict"], "reject")
        self.assertIsNone(self.store.owner_ear_acceptance_for("pyro", MODEL))

    def test_latest_matching_donor_verdict_only_vetoes_its_model_bytes(self):
        self.append(speaker="bot_worker", verdict="reject", basis="owner-ear-veto-donor")
        self.assertTrue(self.store.donor_veto_for("bot_worker", MODEL))
        self.assertFalse(self.store.donor_veto_for("bot_worker", "b" * 64))
        self.append(speaker="bot_worker", verdict="accept", basis="owner-ear",
                    note="Later same-day review")
        self.assertFalse(self.store.donor_veto_for("bot_worker", MODEL))

    def test_lookup_uses_latest_date_not_append_order(self):
        self.append(date="2026-10-28", verdict="reject")
        self.append(date="2026-10-27", verdict="accept")
        self.assertEqual(self.store.verdict_for("pyro")["verdict"], "reject")
        self.assertIsNone(self.store.verdict_for("missing"))

    def test_hashes_come_from_evidence_and_actual_page_bytes(self):
        row = self.append()
        self.assertEqual(row["model_sha256"], MODEL)
        self.assertEqual(row["page_sha256"], hashlib.sha256(self.page.read_bytes()).hexdigest())
        with self.assertRaises(TypeError):
            self.store.append(date="2026-10-28", speaker="pyro", verdict="accept",
                              basis="owner-ear", seed=42, note="", model_sha256="b" * 64)

    def test_gate_model_map_is_an_alternative_evidence_source(self):
        self.evidence.unlink()
        (self.root / "gate-verdicts.json").write_text(json.dumps({
            "model_sha256": {"pyro": MODEL}, "seed": 42}))
        with self.assertRaisesRegex(ValueError, "rebuild"):
            self.append()
        self.assertFalse(self.path.exists())

    def test_gate_map_cannot_sign_a_speaker_absent_from_bound_sidecar(self):
        self.evidence.write_text("speaker\tline_id\tmodel_sha256\nscout\tS1\t" + MODEL + "\n")
        self.bind_page()
        (self.root / "gate-verdicts.json").write_text(json.dumps({
            "model_sha256": {"pyro": MODEL}}))
        with self.assertRaisesRegex(ValueError, "no audition model hash|sidecar"):
            self.append()
        self.assertFalse(self.path.exists())

    def test_old_page_new_sidecar_refuses_append_without_creating_history(self):
        self.evidence.write_bytes(self.evidence.read_bytes() + b"scout\tS2\t" + MODEL.encode() + b"\n")
        with self.assertRaisesRegex(ValueError, "rebuild"):
            self.append()
        self.assertFalse(self.path.exists())

    def test_new_page_old_sidecar_refuses_append(self):
        self.bind_page({"schema": 1, "audition_sha256": "b" * 64,
                        "selection_sha256": hashlib.sha256(self.selection.read_bytes()).hexdigest()})
        with self.assertRaisesRegex(ValueError, "rebuild"):
            self.append()
        self.assertFalse(self.path.exists())

    def test_changed_selection_refuses_append(self):
        self.selection.write_text('{"seed":43}\n', encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "rebuild"):
            self.append()
        self.assertFalse(self.path.exists())

    def test_absent_duplicate_malformed_or_incomplete_binding_refuses_append(self):
        good = self.page.read_text()
        marker = good[good.index("<!-- tf2hu-audition-binding:"):]
        for page in ("<html>audition</html>\n", good + marker,
                     good.replace('"schema": 1', '"schema": "broken"'),
                     good.replace('"selection_sha256": ', '"not_selection": '),
                     good.replace('"schema": 1, ', '"schema": 1, "schema": 1, '),
                     good.replace('"audition_sha256":', '"extra": 1, "audition_sha256":')):
            with self.subTest(page=page):
                self.page.write_text(page, encoding="utf-8")
                with self.assertRaisesRegex(ValueError, "rebuild"):
                    self.append()
                self.assertFalse(self.path.exists())

    def test_conflicting_model_evidence_is_refused(self):
        (self.root / "gate-verdicts.json").write_text(json.dumps({
            "model_sha256": {"pyro": "b" * 64}}))
        with self.assertRaisesRegex(ValueError, "conflicting"):
            self.append()
        self.assertFalse(self.path.exists())

    def test_missing_or_malformed_model_hash_is_refused(self):
        for value in ("", "hand-typed-model", "a" * 63):
            with self.subTest(value=value):
                self.evidence.write_text(f"speaker\tmodel_sha256\npyro\t{value}\n")
                with self.assertRaises(ValueError):
                    self.append()
        self.evidence.unlink()
        with self.assertRaises(ValueError):
            self.append()

    def test_changed_page_is_stale_even_for_an_existing_store(self):
        self.append()
        self.assertFalse(self.store.verdict_for("pyro")["stale"])
        self.page.write_bytes(b"<html>re-rendered</html>")
        self.assertTrue(self.store.verdict_for("pyro")["stale"])
        self.assertTrue(signoff.SignoffStore(self.root, self.path).verdict_for("pyro")["stale"])

    def test_historical_rows_still_read_when_page_binding_is_missing(self):
        self.append()
        before = self.path.read_bytes()
        self.page.write_text("<html>legacy page</html>", encoding="utf-8")
        self.assertEqual(self.store.rows()[0]["model_sha256"], MODEL)
        self.assertTrue(self.store.verdict_for("pyro")["stale"])
        with self.assertRaisesRegex(ValueError, "rebuild"):
            self.append(date="2026-10-28")
        self.assertEqual(self.path.read_bytes(), before)

    def test_missing_page_is_stale_on_read_and_refused_on_write(self):
        self.append()
        self.page.unlink()
        self.assertTrue(self.store.verdict_for("pyro")["stale"])
        with self.assertRaises(FileNotFoundError):
            self.append(date="2026-10-28")

    def test_unknown_basis_or_verdict_raises_on_write(self):
        for changes in ({"basis": "ear"}, {"verdict": "PASS"},
                        {"verdict": "Accept"}, {"basis": ""}):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                self.append(**changes)
        self.assertFalse(self.path.exists())

    def test_unknown_basis_or_verdict_raises_on_read(self):
        self.append()
        original = self.path.read_text()
        for old, new in (("owner-ear", "unknown"), ("accept", "PASS")):
            with self.subTest(new=new):
                self.path.write_text(original.replace(old, new))
                with self.assertRaises(ValueError):
                    self.store.verdict_for("pyro")

    def test_veto_basis_requires_bot_worker_rejection(self):
        for changes in ({"speaker": "pyro", "verdict": "reject"},
                        {"speaker": "bot_worker", "verdict": "accept"}):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                self.append(basis="owner-ear-veto-donor", **changes)

    def test_other_speakers_can_use_gate_basis_without_emitting_pass(self):
        self.append(speaker="scout", basis="gate")
        result = self.store.verdict_for("scout")
        self.assertEqual(result["basis"], "gate")
        self.assertEqual(result["verdict"], "accept")

    def test_invalid_existing_header_prevents_any_append(self):
        self.path.write_text("speaker\tverdict\n")
        before = self.path.read_bytes()
        with self.assertRaises(ValueError):
            self.append()
        self.assertEqual(self.path.read_bytes(), before)

    def test_cli_records_one_owner_verdict_without_model_hash_argument(self):
        with mock.patch("sys.stdout", new_callable=io.StringIO) as output:
            code = signoff.main([
                "--audition-dir", str(self.root), "--record", str(self.path),
                "--date", "2026-10-27", "--speaker", "pyro", "--verdict", "accept",
                "--basis", "owner-ear", "--seed", "42", "--note", "Approved in chat"])
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(output.getvalue())["model_sha256"], MODEL)


SIDECAR_COLUMNS = ("speaker", "line_id", "line_hash", "recipe_hash",
                   "model_sha256", "voice_donor", "audio_sha256", "take",
                   "audition_only", "preview", "validation")
LINE_HASH = "1" * 64
RECIPE_HASH = "2" * 64
OTHER_HASH = "3" * 64


def _file_sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


class ProductionDecisionTests(unittest.TestCase):
    """Unit 1: exact historical takes, recipe/take decisions, no auto-signoff."""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(dir=ROOT / "thirdparty/tmp")
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.audition = self.root / "audition"
        (self.audition / "takes").mkdir(parents=True)
        self.take = self.audition / "takes" / "TEST-0001.wav"
        self.take.write_bytes(b"scout TEST-0001 production take\n")
        self.audio = _file_sha(self.take)
        self.model = "a" * 64
        self.rows = [self.sidecar_row()]
        self.write_sidecar()
        (self.audition / "selection.json").write_text('{"seed": 42}\n', encoding="utf-8")
        self.bind()
        self.path = self.root / "production.tsv"
        self.store = signoff.ProductionDecisionStore(self.path)

    def sidecar_row(self, **changes):
        row = dict(speaker="scout", line_id="TEST-0001", line_hash=LINE_HASH,
                   recipe_hash=RECIPE_HASH, model_sha256=self.model,
                   voice_donor="", audio_sha256=self.audio,
                   take="takes/TEST-0001.wav", audition_only="false",
                   preview="false", validation="validated")
        row.update(changes)
        return row

    def write_sidecar(self, rows=None):
        rows = self.rows if rows is None else rows
        with (self.audition / "audition.tsv").open("w", encoding="utf-8",
                                                    newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=SIDECAR_COLUMNS,
                                    delimiter="\t", lineterminator="\n")
            writer.writeheader()
            writer.writerows(rows)

    def bind(self):
        metadata = {
            "schema": 1,
            "audition_sha256": _file_sha(self.audition / "audition.tsv"),
            "selection_sha256": _file_sha(self.audition / "selection.json"),
        }
        (self.audition / "listen.html").write_text(
            "<html>audition</html>\n<!-- tf2hu-audition-binding: "
            + json.dumps(metadata) + " -->\n", encoding="utf-8")

    def append(self, **changes):
        values = dict(audition_dir=self.audition, speaker="scout",
                      line_id="TEST-0001", scope="take", date="2026-10-28",
                      verdict="accept", note="Owner accepted this exact take.")
        values.update(changes)
        return self.store.append(**values)

    def eligibility(self, **changes):
        values = dict(store=self.store, speaker="scout", line_id="TEST-0001",
                      line_hash=LINE_HASH, model_sha256=self.model,
                      voice_donor="", recipe_hash=RECIPE_HASH,
                      audio_sha256=self.audio, model_ready=True,
                      explicit_preview=False)
        values.update(changes)
        return signoff.evaluate_production_eligibility(**values)

    def write_production(self, rows, columns=None):
        columns = list(signoff.PRODUCTION_COLUMNS) if columns is None else list(columns)
        with self.path.open("w", encoding="utf-8", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=columns, delimiter="\t",
                                    lineterminator="\n", extrasaction="raise")
            writer.writeheader()
            writer.writerows(rows)

    def run_cli(self, *arguments):
        environment = os.environ.copy()
        environment["PYTHONDONTWRITEBYTECODE"] = "1"
        environment["TMPDIR"] = str(ROOT / "thirdparty/tmp")
        return subprocess.run(
            [str(ROOT / "thirdparty/venv/bin/python"), "-m", "qa.signoff",
             *map(str, arguments)], cwd=ROOT, env=environment,
            text=True, capture_output=True, check=False)

    def production_cli_args(self, scope, record, *extra, verdict="accept",
                            audition=None):
        return ("--scope", scope, "--audition-dir",
                self.audition if audition is None else audition,
                "--speaker", "scout", "--line-id", "TEST-0001",
                "--date", "2026-10-28", "--verdict", verdict,
                "--note", "Owner decision", "--record", record, *extra)

    def test_cli_recipe_accept_binds_validated_preview_without_take_approval(self):
        self.rows = [self.sidecar_row(preview="true")]
        self.write_sidecar()
        self.bind()
        result = self.run_cli(*self.production_cli_args(
            "recipe", self.path))
        self.assertEqual(result.returncode, 0, result.stderr)
        row = json.loads(result.stdout)
        self.assertEqual(row["scope"], "recipe")
        self.assertEqual(row["line_id"], "TEST-0001")
        self.assertEqual(row["recipe_hash"], RECIPE_HASH)
        self.assertEqual(row["audio_sha256"], "")
        stored = signoff.ProductionDecisionStore(self.path).rows()
        self.assertEqual([item["scope"] for item in stored], ["recipe"])
        self.assertNotIn("model", [item["scope"] for item in stored])
        self.assertEqual(
            result.stderr,
            "Production decision scope=recipe speaker=scout line_id=TEST-0001 "
            "verdict=accept: Recipe decision recorded; this does not accept a "
            "production take or model. Take approval is a separate decision.\n")
        self.assertNotIn("remains pending", result.stderr)
        self.assertNotIn("approved", result.stderr.lower())
        self.assertNotIn("take approval:", result.stderr.lower())

    def test_cli_take_accepts_only_a_validated_nonpreview_take(self):
        result = self.run_cli(*self.production_cli_args("take", self.path))
        self.assertEqual(result.returncode, 0, result.stderr)
        row = json.loads(result.stdout)
        self.assertEqual(row["scope"], "take")
        self.assertEqual(row["audio_sha256"], self.audio)
        self.assertEqual([item["scope"] for item in
                          signoff.ProductionDecisionStore(self.path).rows()],
                         ["take"])
        self.assertEqual(
            result.stderr,
            "Production decision scope=take speaker=scout line_id=TEST-0001 "
            "verdict=accept: Exact take decision recorded; this does not approve "
            "the model or any other take.\n")

    def test_cli_production_rejects_missing_line_id_invalid_scope_and_hash_inputs(self):
        base = self.production_cli_args("recipe", self.path)
        cases = (
            base[:base.index("--line-id")] + base[base.index("--line-id") + 2:],
            ("--scope", "model", *base[2:]),
            (*base, "--model-sha256", self.model),
            (*base, "--recipe-hash", RECIPE_HASH),
            (*base, "--audio-sha256", self.audio),
            (*base, "--basis", "owner-ear"),
        )
        for arguments in cases:
            with self.subTest(arguments=arguments):
                result = self.run_cli(*arguments)
                self.assertNotEqual(result.returncode, 0)
                self.assertNotIn("Traceback", result.stderr)
                self.assertFalse(self.path.exists())

    def test_cli_help_and_invalid_args_do_not_write_any_decision_record(self):
        help_result = self.run_cli("--help")
        self.assertEqual(help_result.returncode, 0)
        invalid = self.run_cli("--scope", "recipe", "--audition-dir",
                               self.audition)
        self.assertNotEqual(invalid.returncode, 0)
        self.assertNotIn("Traceback", invalid.stderr)
        self.assertFalse(self.path.exists())

    def test_cli_refuses_legacy_and_failed_or_forced_write_evidence_cleanly(self):
        legacy_columns = ("speaker", "line_id", "model_sha256")
        with (self.audition / "audition.tsv").open(
                "w", encoding="utf-8", newline="") as handle:
            writer = csv.writer(handle, delimiter="\t", lineterminator="\n")
            writer.writerow(legacy_columns)
            writer.writerow(("scout", "TEST-0001", self.model))
        self.bind()
        result = self.run_cli(*self.production_cli_args("recipe", self.path))
        self.assertNotEqual(result.returncode, 0)
        self.assertNotIn("Traceback", result.stderr)
        self.assertFalse(self.path.exists())

        for scope, changes in (("recipe", {"validation": "forced-write-failed"}),
                               ("take", {"preview": "true"})):
            with self.subTest(scope=scope, changes=changes):
                self.rows = [self.sidecar_row(**changes)]
                self.write_sidecar()
                self.bind()
                result = self.run_cli(*self.production_cli_args(scope, self.path))
                self.assertNotEqual(result.returncode, 0)
                self.assertNotIn("Traceback", result.stderr)
                self.assertFalse(self.path.exists())

    def test_cli_duplicate_append_refuses_without_rewriting_history(self):
        arguments = self.production_cli_args("recipe", self.path)
        first = self.run_cli(*arguments)
        self.assertEqual(first.returncode, 0, first.stderr)
        before = self.path.read_bytes()
        duplicate = self.run_cli(*arguments)
        self.assertNotEqual(duplicate.returncode, 0)
        self.assertNotIn("Traceback", duplicate.stderr)
        self.assertEqual(self.path.read_bytes(), before)

    def test_cli_malformed_decision_record_is_controlled_for_both_modes(self):
        legacy = ("--audition-dir", self.audition, "--record", self.path,
                  "--date", "2026-10-28", "--speaker", "scout",
                  "--verdict", "accept", "--basis", "owner-ear",
                  "--seed", "42", "--note", "legacy path")
        cases = (
            (signoff.PRODUCTION_COLUMNS,
             self.production_cli_args("recipe", self.path)),
            (signoff.COLUMNS, legacy),
        )
        for columns, arguments in cases:
            with self.subTest(arguments=arguments):
                self.path.write_text("\t".join(columns) + '\n"unterminated\n',
                                     encoding="utf-8")
                before = self.path.read_bytes()
                result = self.run_cli(*arguments)
                self.assertEqual(result.returncode, 2, result.stderr)
                self.assertIn("error:", result.stderr)
                self.assertNotIn("Traceback", result.stderr)
                self.assertEqual(self.path.read_bytes(), before)

    def test_cli_hash_bound_malformed_sidecar_is_controlled(self):
        sidecar = self.audition / "audition.tsv"
        with sidecar.open("w", encoding="utf-8", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=SIDECAR_COLUMNS,
                                    delimiter="\t", lineterminator="\n")
            writer.writeheader()
            writer.writerows(self.rows)
        with sidecar.open("a", encoding="utf-8", newline="") as handle:
            handle.write('"unterminated\n')
        self.bind()
        result = self.run_cli(*self.production_cli_args("recipe", self.path))
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertIn("error:", result.stderr)
        self.assertNotIn("Traceback", result.stderr)
        self.assertFalse(self.path.exists())

    def test_cli_path_and_encoding_failures_are_controlled(self):
        missing = self.root / "absent"
        cases = (
            ("missing-dir", self.production_cli_args(
                "recipe", self.path, audition=missing)),
            ("bad-encoding", self.production_cli_args("recipe", self.path)),
        )
        for label, arguments in cases:
            with self.subTest(label=label):
                if label == "bad-encoding":
                    (self.audition / "audition.tsv").write_bytes(
                        b"speaker\tline_id\tmodel_sha256\nscout\t\xff\n")
                    self.bind()
                with mock.patch("sys.stderr", new_callable=io.StringIO) as error:
                    with self.assertRaises(SystemExit) as raised:
                        signoff.main(tuple(map(str, arguments)))
                self.assertEqual(raised.exception.code, 2)
                self.assertIn("error:", error.getvalue())
                self.assertNotIn("Traceback", error.getvalue())
                self.assertFalse(self.path.exists())

    def test_cli_reject_records_both_scopes_without_rewriting_history(self):
        for scope in ("recipe", "take"):
            with self.subTest(scope=scope):
                record = self.root / f"reject-{scope}.tsv"
                accepted = self.run_cli(*self.production_cli_args(scope, record))
                self.assertEqual(accepted.returncode, 0, accepted.stderr)
                before = record.read_bytes()
                rejected = self.run_cli(*self.production_cli_args(
                    scope, record, verdict="reject"))
                self.assertEqual(rejected.returncode, 0, rejected.stderr)
                self.assertTrue(record.read_bytes().startswith(before))
                rows = signoff.ProductionDecisionStore(record).rows()
                self.assertEqual([row["scope"] for row in rows], [scope, scope])
                self.assertEqual([row["verdict"] for row in rows],
                                 ["accept", "reject"])
                self.assertIn(f"scope={scope}", rejected.stderr)
                self.assertIn("verdict=reject", rejected.stderr)
                self.assertNotIn("remains pending", rejected.stderr)

    def test_cli_defaults_production_record_without_touching_legacy_store(self):
        calls = []

        class RecordingStore:
            def __init__(self, path):
                calls.append(("init", Path(path)))

            def append(self, **values):
                calls.append(("append", values))
                return {"scope": values["scope"], "speaker": values["speaker"],
                        "line_id": values["line_id"]}

        with mock.patch.object(signoff, "ProductionDecisionStore", RecordingStore), \
                mock.patch.object(
                    signoff, "SignoffStore",
                    side_effect=AssertionError("legacy store constructed")) as legacy, \
                mock.patch.object(signoff, "DEFAULT_PRODUCTION_RECORD", self.path), \
                mock.patch("sys.stdout", new_callable=io.StringIO) as output, \
                mock.patch("sys.stderr", new_callable=io.StringIO) as error:
            signoff.main(tuple(map(
                str, self.production_cli_args("recipe", self.path)[:-2])))
        legacy.assert_not_called()
        self.assertEqual(calls[0], ("init", self.path))
        self.assertEqual(calls[1][1]["scope"], "recipe")
        self.assertEqual(json.loads(output.getvalue())["scope"], "recipe")
        self.assertIn("Take approval is a separate decision", error.getvalue())

    def test_cli_defaults_legacy_record_without_touching_production_store(self):
        calls = []

        class RecordingLegacyStore:
            def __init__(self, audition_dir, path):
                calls.append(("init", Path(audition_dir), Path(path)))

            def append(self, **values):
                calls.append(("append", values))
                return {"speaker": values["speaker"],
                        "verdict": values["verdict"]}

        with mock.patch.object(signoff, "SignoffStore", RecordingLegacyStore), \
                mock.patch.object(
                    signoff, "ProductionDecisionStore",
                    side_effect=AssertionError("production store constructed")) as production, \
                mock.patch("sys.stdout", new_callable=io.StringIO) as output, \
                mock.patch("sys.stderr", new_callable=io.StringIO) as error:
            code = signoff.main([
                "--audition-dir", str(self.audition), "--date", "2026-10-28",
                "--speaker", "scout", "--verdict", "accept",
                "--basis", "owner-ear", "--seed", "42", "--note", "legacy path"])
        production.assert_not_called()
        self.assertEqual(code, 0)
        self.assertEqual(calls[0],
                         ("init", self.audition, signoff.DEFAULT_RECORD))
        self.assertEqual(calls[1][1]["basis"], "owner-ear")
        self.assertEqual(json.loads(output.getvalue())["speaker"], "scout")
        self.assertEqual(error.getvalue(), "")

    def test_legacy_cli_still_requires_legacy_basis_seed_and_record(self):
        default = signoff.DEFAULT_PRODUCTION_RECORD
        before = default.read_bytes() if default.exists() else None
        args = ("--audition-dir", self.audition, "--record", self.path,
                "--date", "2026-10-28", "--speaker", "scout",
                "--verdict", "accept", "--basis", "owner-ear",
                "--seed", "42", "--note", "legacy path")
        result = self.run_cli(*args)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(self.path.exists())
        self.assertEqual(default.read_bytes() if default.exists() else None,
                         before)

    # -- historical adapter -------------------------------------------------

    def test_frozen_176_parse_without_writing_and_keep_ok_bad_counts(self):
        before = _file_sha(OWNER_REVIEW)
        adapter = signoff.HistoricalTakeEvidence()
        self.assertEqual(len(adapter.records), 176)
        self.assertEqual(Counter(row["verdict"] for row in adapter.records),
                         {"ok": 34, "bad": 142})
        self.assertEqual(len(adapter.unjudged), 2)
        self.assertEqual([conflict["id"] for conflict in adapter.conflicts],
                         ["spy:SPY-0571"])
        self.assertEqual(_file_sha(OWNER_REVIEW), before)
        self.assertEqual(before, OWNER_REVIEW_SHA256)

    def test_historical_records_capture_identity_but_never_a_recipe(self):
        adapter = signoff.HistoricalTakeEvidence()
        for record in adapter.records:
            self.assertTrue(record["captured"])
            self.assertIsNone(record["recipe_hash"])
            self.assertFalse(record["recipe_known"])
            self.assertIn(":", record["id"])

    def test_owner_spy_conflict_is_preserved_not_resolved(self):
        adapter = signoff.HistoricalTakeEvidence()
        captured = next(row for row in adapter.records
                        if row["id"] == "spy:SPY-0571")
        record = adapter.record_for("spy", "SPY-0571",
                                    captured["model_sha256"],
                                    captured["audio_sha256"])
        self.assertEqual(record["verdict"], "bad")
        self.assertEqual(record["note"].strip(), "perfect")
        result = self.eligibility(speaker="spy", line_id="SPY-0571",
                                  model_sha256=record["model_sha256"],
                                  audio_sha256=record["audio_sha256"])
        self.assertEqual(result.take_state, "rejected")

    def test_eight_bad_worker_takes_do_not_become_a_scout_model_veto(self):
        adapter = signoff.HistoricalTakeEvidence()
        worker = [row for row in adapter.records if row["speaker"] == "bot_worker"]
        self.assertEqual(len(worker), 8)
        self.assertEqual({row["verdict"] for row in worker}, {"bad"})
        self.assertEqual({row["model_sha256"] for row in worker},
                         {row["model_sha256"] for row in adapter.records
                          if row["speaker"] == "scout"})
        record = next(row for row in worker if row["line_id"] == "BW-0001")
        self.assertTrue(adapter.rejected_exact("bot_worker", "BW-0001",
                                               record["model_sha256"],
                                               record["audio_sha256"]))
        self.assertIsNone(adapter.record_for("scout", "BW-0001",
                                             record["model_sha256"],
                                             record["audio_sha256"]))
        # A brand-new Scout take on the shared model still reaches eligibility.
        self.rows[0]["model_sha256"] = record["model_sha256"]
        self.write_sidecar()
        self.bind()
        self.append(scope="recipe")
        self.append(scope="take")
        result = self.eligibility(model_sha256=record["model_sha256"])
        self.assertTrue(result.eligible)
        self.assertEqual(result.model_state, "ready")

    def test_historical_rejection_requires_exact_speaker_line_model_and_audio(self):
        adapter = signoff.HistoricalTakeEvidence()
        record = next(row for row in adapter.records if row["id"] == "bot_worker:BW-0001")
        args = ("bot_worker", "BW-0001", record["model_sha256"],
                record["audio_sha256"])
        self.assertTrue(adapter.rejected_exact(*args))
        self.assertIsNone(adapter.take_verdict_for("bot_worker", "BW-0002", *args[2:]))
        self.assertIsNone(adapter.take_verdict_for("scout", "BW-0001", *args[2:]))
        self.assertIsNone(adapter.take_verdict_for("bot_worker", "BW-0001",
                                                   "b" * 64, args[3]))
        self.assertIsNone(adapter.take_verdict_for("bot_worker", "BW-0001",
                                                   args[2], "b" * 64))

    def test_bad_historical_audio_does_not_veto_new_bytes_or_future_recipes(self):
        adapter = signoff.HistoricalTakeEvidence()
        record = next(row for row in adapter.records if row["id"] == "bot_worker:BW-0001")
        self.rows = [self.sidecar_row(speaker="bot_worker", line_id="BW-0001",
                                      model_sha256=record["model_sha256"])]
        self.write_sidecar()
        self.bind()
        self.append(scope="recipe", speaker="bot_worker", line_id="BW-0001")
        new_bytes = self.eligibility(speaker="bot_worker", line_id="BW-0001",
                                     model_sha256=record["model_sha256"])
        self.assertEqual(new_bytes.recipe_state, "accepted")
        self.assertEqual(new_bytes.take_state, "pending")
        captured = self.eligibility(speaker="bot_worker", line_id="BW-0001",
                                    model_sha256=record["model_sha256"],
                                    audio_sha256=record["audio_sha256"])
        self.assertEqual(captured.take_state, "rejected")
        self.assertEqual(captured.take_source, "historical")
        other_recipe = self.eligibility(speaker="bot_worker", line_id="BW-0001",
                                        model_sha256=record["model_sha256"],
                                        recipe_hash=OTHER_HASH)
        self.assertEqual(other_recipe.recipe_state, "pending")

    # -- recipe / take decisions -------------------------------------------

    def test_no_record_leaves_recipe_and_take_pending(self):
        result = self.eligibility()
        self.assertEqual(result.model_state, "ready")
        self.assertEqual(result.recipe_state, "pending")
        self.assertEqual(result.take_state, "pending")
        self.assertFalse(result.eligible)

    def test_recipe_acceptance_binds_line_hash_model_donor_and_recipe(self):
        self.append(scope="recipe")
        accepted = self.eligibility()
        self.assertEqual(accepted.recipe_state, "accepted")
        self.assertFalse(accepted.eligible)  # no take decision yet
        for changes in ({"line_hash": OTHER_HASH}, {"model_sha256": OTHER_HASH},
                        {"voice_donor": "soldier"}, {"recipe_hash": OTHER_HASH},
                        {"line_id": "TEST-0002"}):
            with self.subTest(changes=changes):
                self.assertEqual(self.eligibility(**changes).recipe_state, "pending")

    def test_donor_recipe_is_separate_from_the_owner_recipe(self):
        donor_take = self.audition / "takes" / "TEST-0002.wav"
        donor_take.write_bytes(b"soldier donor recipe take\n")
        self.rows.append(self.sidecar_row(line_id="TEST-0002", voice_donor="soldier",
                                          audio_sha256=_file_sha(donor_take),
                                          take="takes/TEST-0002.wav"))
        self.write_sidecar()
        self.bind()
        self.append(scope="recipe", line_id="TEST-0002")
        self.assertEqual(self.eligibility(line_id="TEST-0002",
                                          voice_donor="soldier",
                                          audio_sha256=_file_sha(donor_take)).recipe_state,
                         "accepted")
        self.assertEqual(self.eligibility(line_id="TEST-0002",
                                          voice_donor="").recipe_state, "pending")

    def test_recipe_uses_latest_date_then_append_order(self):
        self.append(scope="recipe", date="2026-10-27", verdict="reject")
        self.append(scope="recipe", date="2026-10-29", verdict="accept")
        self.append(scope="recipe", date="2026-10-28", verdict="reject")
        self.assertEqual(self.eligibility().recipe_state, "accepted")
        self.append(scope="recipe", date="2026-10-29", verdict="reject",
                    note="Same-day later decision")
        self.assertEqual(self.eligibility().recipe_state, "rejected")

    def test_exact_take_rejection_never_resumes_through_recipe_acceptance(self):
        self.append(scope="recipe")
        self.append(scope="take", verdict="reject")
        rejected = self.eligibility()
        self.assertEqual(rejected.recipe_state, "accepted")
        self.assertEqual(rejected.take_state, "rejected")
        self.assertFalse(rejected.eligible)
        self.append(scope="recipe", date="2026-10-30", verdict="accept",
                    note="Recipe re-accepted later")
        self.assertEqual(self.eligibility().take_state, "rejected")
        self.assertEqual(self.eligibility(audio_sha256=OTHER_HASH).take_state, "pending")

    def test_take_acceptance_alone_does_not_approve_recipe_or_model(self):
        self.append(scope="take")
        alone = self.eligibility()
        self.assertEqual(alone.take_state, "accepted")
        self.assertEqual(alone.recipe_state, "pending")
        self.assertFalse(alone.generation_permitted)
        self.assertFalse(alone.eligible)
        self.append(scope="recipe")
        self.assertTrue(self.eligibility().generation_permitted)
        self.assertTrue(self.eligibility().eligible)
        not_ready = self.eligibility(model_ready=False)
        self.assertEqual(not_ready.model_state, "not-ready")
        self.assertFalse(not_ready.generation_permitted)
        self.assertFalse(not_ready.eligible)
        preview = self.eligibility(explicit_preview=True)
        self.assertEqual(preview.take_state, "accepted")
        self.assertEqual(preview.recipe_state, "accepted")
        self.assertFalse(preview.generation_permitted)
        self.assertFalse(preview.eligible)
        self.assertIn("preview", preview.reason)

    def test_generation_permission_is_separate_from_final_take_acceptance(self):
        pending = self.eligibility(audio_sha256=None)
        self.assertEqual(pending.recipe_state, "pending")
        self.assertFalse(pending.generation_permitted)
        self.assertFalse(pending.eligible)
        self.append(scope="recipe", verdict="reject")
        rejected = self.eligibility(audio_sha256=None)
        self.assertEqual(rejected.recipe_state, "rejected")
        self.assertFalse(rejected.generation_permitted)
        self.assertFalse(rejected.eligible)
        self.append(scope="recipe", date="2026-10-29", verdict="accept")
        accepted = self.eligibility(audio_sha256=None)
        self.assertEqual(accepted.recipe_state, "accepted")
        self.assertTrue(accepted.generation_permitted)
        self.assertFalse(accepted.eligible)  # no exact take acceptance yet
        self.assertEqual(accepted.take_state, "pending")
        not_ready_pending = self.eligibility(audio_sha256=None,
                                             model_ready=False)
        self.assertFalse(not_ready_pending.generation_permitted)
        self.assertFalse(not_ready_pending.eligible)
        self.assertIn("model is not ready", not_ready_pending.reason)
        self.assertNotIn("generation permitted", not_ready_pending.reason)
        self.assertFalse(self.eligibility(audio_sha256=None,
                                          explicit_preview=True).generation_permitted)
        self.append(scope="take")
        self.assertTrue(self.eligibility().eligible)
        # A rejected take blocks only those bytes; new bytes may be generated.
        self.append(scope="take", date="2026-10-30", verdict="reject")
        rejected_take = self.eligibility()
        self.assertTrue(rejected_take.generation_permitted)
        self.assertFalse(rejected_take.eligible)
        fresh_bytes = self.eligibility(audio_sha256=OTHER_HASH)
        self.assertTrue(fresh_bytes.generation_permitted)
        self.assertFalse(fresh_bytes.eligible)

    # -- writer evidence gates ---------------------------------------------

    def test_legacy_sidecar_without_production_evidence_cannot_approve(self):
        legacy_columns = ("speaker", "line_id", "variant", "seconds", "rel_path",
                          "hungarian", "english", "take", "model_sha256",
                          "voice_donor", "gate_similarity",
                          "gate_passed_in_production", "short_line",
                          "measurement_status", "measurement_scope", "audio_sha256")
        with (self.audition / "audition.tsv").open("w", encoding="utf-8",
                                                    newline="") as handle:
            writer = csv.writer(handle, delimiter="\t", lineterminator="\n")
            writer.writerow(legacy_columns)
            writer.writerow(["scout", "TEST-0001", "base", "1.0", "x.vsnd",
                             "szia", "hi", "takes/TEST-0001.wav", self.model, "",
                             "", "False", "False", "measured",
                             "finished-audition-audio", self.audio])
        self.bind()
        for verdict in ("accept", "reject"):
            with self.subTest(verdict=verdict), self.assertRaisesRegex(
                    ValueError, "production evidence"):
                self.append(verdict=verdict)
        self.assertFalse(self.path.exists())

    def test_each_missing_sidecar_evidence_field_refuses_append(self):
        for column in SIDECAR_COLUMNS:
            with self.subTest(column=column):
                columns = [name for name in SIDECAR_COLUMNS if name != column]
                with (self.audition / "audition.tsv").open("w", encoding="utf-8",
                                                            newline="") as handle:
                    writer = csv.DictWriter(handle, fieldnames=columns,
                                            delimiter="\t", lineterminator="\n")
                    writer.writeheader()
                    writer.writerows([{key: row[key] for key in columns}
                                      for row in self.rows])
                self.bind()
                with self.assertRaises(ValueError):
                    self.append()
                self.assertFalse(self.path.exists())

    def test_take_bytes_and_bound_page_must_match_at_append(self):
        self.take.write_bytes(b"tampered take bytes\n")
        with self.assertRaisesRegex(ValueError, "differ"):
            self.append()
        self.take.write_bytes(b"scout TEST-0001 production take\n")
        self.rows[0]["audio_sha256"] = OTHER_HASH
        self.write_sidecar()
        self.bind()
        with self.assertRaisesRegex(ValueError, "differ"):
            self.append()

    def test_changed_page_after_binding_refuses_append(self):
        (self.audition / "listen.html").write_text("<html>rerendered</html>",
                                                   encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "rebuild"):
            self.append()
        self.assertFalse(self.path.exists())

    def test_evidence_changed_between_read_and_append_refuses(self):
        real = signoff._production_evidence
        calls = []

        def changing(*args, **kwargs):
            evidence = real(*args, **kwargs)
            if not calls:
                self.take.write_bytes(b"changed during append\n")
            calls.append(evidence)
            return evidence

        with mock.patch.object(signoff, "_production_evidence", side_effect=changing):
            with self.assertRaises(ValueError):
                self.append()
        self.assertEqual(self.store.rows(), [])

    def test_accept_refuses_diagnostic_unvalidated_and_forced_write_failed_samples(self):
        for changes in ({"audition_only": "true"},
                        {"validation": "unvalidated"},
                        {"validation": "forced-write-failed"},
                        {"validation": "unknown"}):
            for scope in ("recipe", "take"):
                with self.subTest(changes=changes, scope=scope):
                    self.rows = [self.sidecar_row(**changes)]
                    self.write_sidecar()
                    self.bind()
                    with self.assertRaises(ValueError):
                        self.append(scope=scope)
                    row = self.append(scope=scope, verdict="reject",
                                     note="Rejected captured context.")
                    self.assertEqual(row["verdict"], "reject")

    def test_recipe_accept_may_use_validated_preview_but_take_accept_may_not(self):
        self.rows = [self.sidecar_row(preview="true")]
        self.write_sidecar()
        self.bind()
        self.assertEqual(self.store.rows(), [])
        with self.assertRaisesRegex(ValueError, "preview"):
            self.append(scope="take")
        recipe = self.append(scope="recipe")
        self.assertEqual(recipe["verdict"], "accept")
        permitted = self.eligibility(audio_sha256=None)
        self.assertEqual(permitted.recipe_state, "accepted")
        self.assertTrue(permitted.generation_permitted)
        self.assertFalse(permitted.eligible)
        self.assertEqual(len(self.store.rows()), 1)
        self.assertEqual(self.store.rows()[0]["scope"], "recipe")
        preview_generation = self.eligibility(audio_sha256=None,
                                              explicit_preview=True)
        self.assertFalse(preview_generation.generation_permitted)
        self.assertFalse(self.eligibility(audio_sha256=None,
                                          model_ready=False).generation_permitted)

    def test_unknown_status_values_refuse_even_a_rejection(self):
        for changes in ({"audition_only": "yes"}, {"preview": ""},
                        {"validation": "probably"}):
            with self.subTest(changes=changes):
                self.rows = [self.sidecar_row(**changes)]
                self.write_sidecar()
                self.bind()
                with self.assertRaises(ValueError):
                    self.append(verdict="reject")
                self.assertFalse(self.path.exists())

    def test_take_accept_for_captured_historical_bad_bytes_is_refused(self):
        adapter = signoff.HistoricalTakeEvidence()
        captured = next(row for row in adapter.records
                        if row["id"] == "spy:SPY-0571")
        self.append(scope="recipe")
        before = self.path.read_bytes()
        frozen_before = _file_sha(OWNER_REVIEW)
        evidence = {
            "line_id": "SPY-0571", "line_hash": LINE_HASH,
            "recipe_hash": RECIPE_HASH, "model_sha256": captured["model_sha256"],
            "voice_donor": "", "audio_sha256": captured["audio_sha256"],
            "take": "takes/TEST-0001.wav", "audition_only": False,
            "preview": False, "validation": "validated",
        }
        with mock.patch.object(signoff, "_production_evidence",
                               return_value=evidence):
            with self.assertRaisesRegex(ValueError,
                                        "historical judgment revision"):
                self.append(scope="take", speaker="spy", line_id="SPY-0571")
        self.assertEqual(self.path.read_bytes(), before)
        self.assertEqual(_file_sha(OWNER_REVIEW), frozen_before)
        record = adapter.record_for("spy", "SPY-0571",
                                    captured["model_sha256"],
                                    captured["audio_sha256"])
        self.assertEqual(record["verdict"], "bad")
        self.assertEqual(record["note"].strip(), "perfect")

    def test_latest_uses_explicit_snapshot_refresh_and_returns_copies(self):
        self.append(scope="recipe", date="2026-10-27", verdict="reject")
        external = signoff.ProductionDecisionStore(self.path)
        external.append(audition_dir=self.audition, speaker="scout",
                        line_id="TEST-0001", scope="recipe", date="2026-10-28",
                        verdict="accept", note="External owner update.")
        self.assertEqual(len(self.store.rows()), 1)
        self.assertEqual(self.eligibility(audio_sha256=None).recipe_state,
                         "rejected")
        self.assertEqual(self.store.refresh(), 2)
        self.assertEqual(self.eligibility(audio_sha256=None).recipe_state,
                         "accepted")
        self.store.append(audition_dir=self.audition, speaker="scout",
                          line_id="TEST-0001", scope="recipe",
                          date="2026-10-28", verdict="reject",
                          note="Same-day later decision")
        self.assertEqual(self.eligibility(audio_sha256=None).recipe_state,
                         "rejected")
        rows = self.store.rows()
        rows[0]["verdict"] = "accept"
        self.assertEqual(self.store.rows()[0]["verdict"], "reject")
        result = self.eligibility(audio_sha256=None)
        self.assertEqual(result.recipe_state, "rejected")

    def test_latest_does_not_reparse_the_record_per_query(self):
        self.append(scope="recipe")
        real = signoff._read_production
        with mock.patch.object(signoff, "_read_production",
                               wraps=real) as parse:
            for _ in range(20):
                self.store.latest("recipe", speaker="scout",
                                  line_id="TEST-0001", line_hash=LINE_HASH,
                                  model_sha256=self.model,
                                  voice_donor="", recipe_hash=RECIPE_HASH)
            self.assertEqual(parse.call_count, 0)
            self.store.refresh()
            self.assertEqual(parse.call_count, 1)

    def test_take_path_refuses_symlinked_file_and_directory(self):
        real = self.audition / "takes" / "real.wav"
        real.write_bytes(b"symlink target take bytes\n")
        link = self.audition / "takes" / "link.wav"
        link.symlink_to(real.name)
        self.rows = [self.sidecar_row(take="takes/link.wav",
                                      audio_sha256=_file_sha(real))]
        self.write_sidecar()
        self.bind()
        with self.assertRaisesRegex(ValueError, "symlink"):
            self.append()
        directory = self.audition / "linked"
        directory.symlink_to(self.audition / "takes", target_is_directory=True)
        self.rows = [self.sidecar_row(take="linked/TEST-0001.wav")]
        self.write_sidecar()
        self.bind()
        with self.assertRaisesRegex(ValueError, "symlink"):
            self.append()
        self.assertFalse(self.path.exists())

    def test_sidecar_duplicate_columns_or_extra_cells_are_refused(self):
        sidecar = self.audition / "audition.tsv"
        with sidecar.open("w", encoding="utf-8", newline="") as handle:
            writer = csv.writer(handle, delimiter="\t", lineterminator="\n")
            writer.writerow(list(SIDECAR_COLUMNS) + ["line_id"])
            writer.writerow([self.rows[0][column]
                             for column in SIDECAR_COLUMNS] + ["TEST-0001"])
        self.bind()
        with self.assertRaisesRegex(ValueError, "duplicate"):
            self.append()
        self.assertFalse(self.path.exists())
        with sidecar.open("w", encoding="utf-8", newline="") as handle:
            writer = csv.writer(handle, delimiter="\t", lineterminator="\n")
            writer.writerow(SIDECAR_COLUMNS)
            writer.writerow([self.rows[0][column]
                             for column in SIDECAR_COLUMNS] + ["extra cell"])
        self.bind()
        with self.assertRaises(ValueError):
            self.append()
        self.assertFalse(self.path.exists())

    # -- record integrity ---------------------------------------------------

    def test_tracked_production_record_is_header_only_and_versioned(self):
        data = signoff.DEFAULT_PRODUCTION_RECORD.read_bytes()
        self.assertEqual(data.decode("utf-8"),
                         "\t".join(signoff.PRODUCTION_COLUMNS) + "\n")
        self.assertNotEqual(signoff.DEFAULT_PRODUCTION_RECORD,
                            signoff.DEFAULT_RECORD)
        self.assertEqual(signoff.PRODUCTION_VERSION, "1")

    def test_existing_model_ledger_header_is_never_migrated(self):
        self.path.write_text("\t".join(signoff.COLUMNS) + "\n", encoding="utf-8")
        before = self.path.read_bytes()
        with self.assertRaises(ValueError):
            self.store.refresh()
        with self.assertRaises(ValueError):
            self.append(scope="recipe")
        self.assertEqual(self.path.read_bytes(), before)

    def test_malformed_records_are_refused_without_overwriting_history(self):
        self.append(scope="recipe")
        base = self.store.rows()[0]
        for field, value in (("version", "2"), ("scope", "model"),
                             ("speaker", "Scout"), ("voice_donor", "Scout"),
                             ("line_hash", "short"), ("audio_sha256", self.audio),
                             ("date", "2026-13-01"), ("verdict", "PASS"),
                             ("note", "two\tcells")):
            with self.subTest(field=field):
                row = dict(base)
                row[field] = value
                self.write_production([row])
                before = self.path.read_bytes()
                with self.assertRaises(ValueError):
                    self.store.refresh()
                with self.assertRaises(ValueError):
                    self.append(scope="recipe")
                self.assertEqual(self.path.read_bytes(), before)

    def test_extra_or_missing_record_columns_are_refused(self):
        self.append(scope="recipe")
        base = self.store.rows()[0]
        with self.path.open("w", encoding="utf-8", newline="") as handle:
            writer = csv.writer(handle, delimiter="\t", lineterminator="\n")
            writer.writerow(list(signoff.PRODUCTION_COLUMNS) + ["extra"])
            writer.writerow([base[column] for column in signoff.PRODUCTION_COLUMNS]
                            + ["x"])
        with self.assertRaises(ValueError):
            self.store.refresh()
        with self.path.open("w", encoding="utf-8", newline="") as handle:
            writer = csv.writer(handle, delimiter="\t", lineterminator="\n")
            writer.writerow(list(signoff.PRODUCTION_COLUMNS)[:-1])
            writer.writerow([base[column]
                             for column in signoff.PRODUCTION_COLUMNS[:-1]])
        with self.assertRaises(ValueError):
            self.store.refresh()

    def test_append_only_preserves_bytes_and_refuses_exact_duplicates(self):
        self.append(scope="recipe")
        first = self.path.read_bytes()
        self.append(scope="take")
        self.assertTrue(self.path.read_bytes().startswith(first))
        with self.assertRaisesRegex(ValueError, "duplicate"):
            self.append(scope="recipe")
        self.assertEqual(len(self.store.rows()), 2)

    def test_historical_evidence_is_parsed_once_per_store(self):
        from qa import diagnostic_selection
        real = diagnostic_selection.frozen_selection
        calls = []

        def counted(*args, **kwargs):
            calls.append(1)
            return real(*args, **kwargs)

        with mock.patch.object(diagnostic_selection, "frozen_selection",
                               side_effect=counted):
            store = signoff.ProductionDecisionStore(self.path)
            store.rows()
            store.historical.records
            store.historical.record_for("scout", "SCOUT-0046",
                                        "07e62cb2f2ada97c29c7c9ddda14eae003fc9a84ca555d890218423fa5b58230",
                                        "0707c0ff4c1c" + "0" * 52)
        self.assertEqual(len(calls), 1)


if __name__ == "__main__":
    unittest.main()
