"""Durable audition judgments are append-only and bound to page evidence."""
import csv
import hashlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from qa import signoff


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


if __name__ == "__main__":
    unittest.main()
