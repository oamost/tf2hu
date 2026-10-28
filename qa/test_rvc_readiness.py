"""Production readiness reports use real model bytes and provenance, not GPU inference."""

import contextlib
import hashlib
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest import mock

from run.rvc_readiness import main, readiness


TMP = Path(__file__).resolve().parents[1] / "thirdparty/tmp"


def bundle(root, name, *, data=b"voice", gate="PASS", validated=None):
    directory = root / name
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "model.pth").write_bytes(data)
    digest = hashlib.sha256(data).hexdigest()
    (directory / "provenance.txt").write_text(json.dumps({
        "model_hash": digest,
        "training_identity": "test-training",
        "dataset_hash": "test-dataset",
        "training_parameters": {"epochs": 1},
        "validation": {
            "passed": gate == "PASS", "model_hash": validated or digest,
            "gate": {"status": gate, "criteria_version": "textless-v2",
                     "train_idx0_mean": 0.91,
                     "holdout_idx0_mean": 0.81},
            "clips": [{"envelope": 0.75}, {"envelope": 0.61}],
        },
    }), encoding="utf-8")
    return digest


class ReadinessTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(dir=TMP)
        self.addCleanup(self.temp.cleanup)
        self.store = Path(self.temp.name)
        # Keep the planner's real resolution and hashing; omit unrelated line and
        # reference catalogue loading from these model-only tests.
        self.refs = mock.patch("mapping.reference_set.references_for", return_value=())
        self.lines = mock.patch("run.generate_dub.load_speaker_lines", return_value=[])
        self.refs.start()
        self.lines.start()
        self.addCleanup(self.refs.stop)
        self.addCleanup(self.lines.stop)

    def test_own_donor_stale_and_missing_are_sorted_and_explained(self):
        scout_hash = bundle(self.store, "scout", data=b"accepted scout")
        bundle(self.store, "heavy", data=b"old heavy")
        (self.store / "heavy/model.pth").write_bytes(b"replacement heavy")
        rows = readiness(self.store, speakers=["scout", "medic", "heavy", "bot_worker"])
        self.assertEqual([row["speaker"] for row in rows],
                         ["bot_worker", "heavy", "medic", "scout"])
        donor, stale, missing, own = rows
        self.assertTrue(donor["ready"])
        self.assertEqual((donor["identity_source"], donor["model_hash"]),
                         ("scout", scout_hash))
        self.assertEqual((donor["gate_status"], donor["train_idx0_mean"],
                          donor["holdout_idx0_mean"], donor["min_envelope"]),
                         ("PASS", 0.91, 0.81, 0.61))
        self.assertFalse(stale["ready"])
        self.assertIn("model hash", stale["blocked_reason"])
        self.assertEqual(stale["gate_status"], "PASS")
        self.assertFalse(missing["ready"])
        self.assertIn("missing", missing["blocked_reason"])
        self.assertEqual(missing["identity_source"], "own")
        self.assertTrue(own["ready"])
        self.assertIsNone(own["blocked_reason"])

    def test_donor_validation_hash_is_bound_to_current_model(self):
        bundle(self.store, "scout", validated="0" * 64)
        donor, scout = readiness(self.store, speakers=["scout", "bot_worker"])
        self.assertFalse(donor["ready"])
        self.assertEqual(donor["identity_source"], "scout")
        self.assertIn("validation model hash", donor["blocked_reason"])
        self.assertFalse(scout["ready"])

    def test_accepted_own_bot_worker_bundle_precedes_donor(self):
        bundle(self.store, "scout", data=b"donor")
        own_hash = bundle(self.store, "bot_worker", data=b"accepted own")
        (bot,) = readiness(self.store, speakers=["bot_worker"])
        self.assertTrue(bot["ready"])
        self.assertEqual(bot["identity_source"], "own")
        self.assertEqual(bot["model_hash"], own_hash)

    def test_superseded_pass_is_not_a_current_verdict(self):
        old_hash = bundle(self.store, "scout", data=b"original")
        current_hash = hashlib.sha256(b"new weights").hexdigest()
        (self.store / "scout/model.pth").write_bytes(b"new weights")
        provenance = self.store / "scout/provenance.txt"
        record = json.loads(provenance.read_text(encoding="utf-8"))
        record["model_hash"] = current_hash
        provenance.write_text(json.dumps(record), encoding="utf-8")
        (scout,) = readiness(self.store, speakers=["scout"])
        self.assertFalse(scout["ready"])
        self.assertEqual(scout["model_hash"], current_hash)
        self.assertEqual(scout["gate_status"], "PASS")
        self.assertIn("validation model hash", scout["blocked_reason"])
        self.assertNotEqual(old_hash, scout["model_hash"])

    def test_missing_verdict_is_not_described_as_a_hash_mismatch(self):
        bundle(self.store, "spy")
        provenance = self.store / "spy/provenance.txt"
        record = json.loads(provenance.read_text(encoding="utf-8"))
        del record["validation"]
        provenance.write_text(json.dumps(record), encoding="utf-8")
        (spy,) = readiness(self.store, speakers=["spy"])
        self.assertFalse(spy["ready"])
        self.assertIn("missing validation", spy["blocked_reason"])
        self.assertNotIn("hash", spy["blocked_reason"])

    def test_pass_from_superseded_gate_is_not_current_readiness(self):
        bundle(self.store, "spy")
        provenance = self.store / "spy/provenance.txt"
        record = json.loads(provenance.read_text(encoding="utf-8"))
        del record["validation"]["gate"]["criteria_version"]
        provenance.write_text(json.dumps(record), encoding="utf-8")
        (spy,) = readiness(self.store, speakers=["spy"])
        self.assertFalse(spy["ready"])
        self.assertEqual(spy["gate_status"], "PASS")
        self.assertIn("gate criteria", spy["blocked_reason"])

    def test_planner_and_inventory_reject_the_same_invalid_evidence(self):
        from run.generate_dub import plan_speaker

        for defect in ("old_criteria", "missing_gate", "failed_gate", "error", "wrong_hash", "nonfinite"):
            with self.subTest(defect=defect):
                bundle(self.store, "scout")
                path = self.store / "scout/provenance.txt"
                record = json.loads(path.read_text())
                validation = record["validation"]
                if defect == "old_criteria":
                    validation["gate"]["criteria_version"] = "obsolete"
                elif defect == "missing_gate":
                    del validation["gate"]
                elif defect == "failed_gate":
                    validation["gate"]["status"] = "FAIL"
                elif defect == "error":
                    validation["status"] = "ERROR"
                elif defect == "wrong_hash":
                    validation["model_hash"] = "0" * 64
                else:
                    validation["gate"]["train_idx0_mean"] = float("nan")
                path.write_text(json.dumps(record))
                for speaker in ("scout", "bot_worker"):
                    plan = plan_speaker(speaker, model_store=self.store, require_rvc=True)
                    inventory = readiness(self.store, speakers=[speaker])[0]
                    self.assertFalse(plan["rvc_ready"], (defect, speaker))
                    self.assertFalse(inventory["ready"], (defect, speaker))
                    self.assertIsNone(plan["rvc_model_hash"])

    def test_validation_execution_error_is_reported(self):
        bundle(self.store, "medic")
        provenance = self.store / "medic/provenance.txt"
        record = json.loads(provenance.read_text(encoding="utf-8"))
        record["validation"] = {"status": "ERROR", "error": "conversion failed",
                                "passed": False, "model_hash": record["model_hash"]}
        provenance.write_text(json.dumps(record), encoding="utf-8")
        (medic,) = readiness(self.store, speakers=["medic"])
        self.assertFalse(medic["ready"])
        self.assertIn("ERROR", medic["blocked_reason"])
        self.assertIn("conversion failed", medic["blocked_reason"])

    def test_missing_provenance_is_not_ready(self):
        bundle(self.store, "spy")
        (self.store / "spy/provenance.txt").unlink()
        (spy,) = readiness(self.store, speakers=["spy"])
        self.assertFalse(spy["ready"])
        self.assertIn("missing provenance", spy["blocked_reason"])

    def test_nonfinite_provenance_is_not_a_json_ready_verdict(self):
        bundle(self.store, "spy")
        provenance = self.store / "spy/provenance.txt"
        record = json.loads(provenance.read_text(encoding="utf-8"))
        record["validation"]["gate"]["train_idx0_mean"] = float("nan")
        provenance.write_text(json.dumps(record), encoding="utf-8")
        (spy,) = readiness(self.store, speakers=["spy"])
        self.assertFalse(spy["ready"])
        self.assertIn("unreadable provenance", spy["blocked_reason"])

    def test_unreadable_and_nonpass_provenance_fail_closed(self):
        bundle(self.store, "medic", gate="FAIL")
        bundle(self.store, "spy")
        (self.store / "spy/provenance.txt").write_text("{not json", encoding="utf-8")
        medic, spy = readiness(self.store, speakers=["spy", "medic"])
        self.assertFalse(medic["ready"])
        self.assertIn("FAIL", medic["blocked_reason"])
        self.assertFalse(spy["ready"])
        self.assertIn("unreadable provenance", spy["blocked_reason"])

    def test_validator_staleness_is_reported_without_calling_production_unready(self):
        bundle(self.store, "scout")
        provenance = self.store / "scout/provenance.txt"
        record = json.loads(provenance.read_text(encoding="utf-8"))
        record["validation"]["validation_identity"] = "old-validator"
        provenance.write_text(json.dumps(record), encoding="utf-8")
        (current,) = readiness(self.store, speakers=["scout"], current_identity="old-validator")
        (stale,) = readiness(self.store, speakers=["scout"], current_identity="new-validator")
        (unknown,) = readiness(self.store, speakers=["scout"])
        self.assertFalse(current["revalidation_due"])
        self.assertTrue(stale["revalidation_due"])
        # A stored verdict from older validator code is still what production
        # accepts; the retrain guard is the stricter view and is stated as such.
        self.assertTrue(stale["ready"])
        self.assertIsNone(unknown["revalidation_due"])

    def test_cli_counts_revalidation_due_speakers(self):
        bundle(self.store, "scout")
        (self.store / "scout/provenance.txt").write_text(
            json.dumps({**json.loads((self.store / "scout/provenance.txt").read_text()),
                        "validation": {**json.loads(
                            (self.store / "scout/provenance.txt").read_text())["validation"],
                            "validation_identity": "old-validator"}}), encoding="utf-8")
        with mock.patch("run.rvc_readiness.PRODUCTION_SPEAKERS", ("scout",)), \
                mock.patch("run.rvc_readiness._validator_identity", return_value="new-validator"):
            stream = io.StringIO()
            with contextlib.redirect_stdout(stream):
                self.assertEqual(main(["--model-store", str(self.store)]), 0)
        self.assertIn("1/1 ready; 0 ready under the current validator", stream.getvalue())
        self.assertIn("validator=STALE", stream.getvalue())

    def test_cli_text_json_and_require_all_exit_codes(self):
        bundle(self.store, "scout")
        with mock.patch("run.rvc_readiness.PRODUCTION_SPEAKERS", ("scout", "heavy")), \
                mock.patch("run.rvc_readiness._validator_identity", return_value="vid-1"):
            stream = io.StringIO()
            with contextlib.redirect_stdout(stream):
                self.assertEqual(main(["--model-store", str(self.store)]), 0)
            output = stream.getvalue()
            self.assertEqual(len(output.splitlines()), 3)
            self.assertIn("1/2 ready", output)
            stream = io.StringIO()
            with contextlib.redirect_stdout(stream):
                self.assertEqual(main(["--model-store", str(self.store), "--json",
                                       "--require-all"]), 1)
            document = json.loads(stream.getvalue())
            self.assertEqual(document["summary"], {"ready": 1, "total": 2,
                                                   "revalidation_due": 2,
                                                   "revalidation_unknown": 0})
            self.assertEqual([row["speaker"] for row in document["rows"]],
                             ["heavy", "scout"])
            self.assertEqual(stream.getvalue(),
                             json.dumps(document, sort_keys=True, indent=2) + "\n")


class OwnerEarReadinessTests(unittest.TestCase):
    """An ear-accepted own voice is production-ready and must not be called blocked.

    Production already enforces this (``run/generate_dub.py`` accepts a hash-bound
    owner-ear acceptance for the owner of the bytes), so readiness reporting a
    different answer would make the inventory lie about what a run would do.
    """

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(dir=TMP)
        self.addCleanup(self.temp.cleanup)
        self.store = Path(self.temp.name)
        self.record = Path(self.temp.name) / "signoff.tsv"
        self.refs = mock.patch("mapping.reference_set.references_for", return_value=())
        self.lines = mock.patch("run.generate_dub.load_speaker_lines", return_value=[])
        self.refs.start()
        self.lines.start()
        self.addCleanup(self.refs.stop)
        self.addCleanup(self.lines.stop)

    def signoff(self, speaker, model_sha256, *, verdict="accept",
                basis="owner-ear", date="2026-10-27"):
        from qa.signoff import COLUMNS
        header = "\t".join(COLUMNS)
        row = "\t".join([date, speaker, verdict, basis, model_sha256, "0" * 64, "42", ""])
        text = self.record.read_text(encoding="utf-8") if self.record.exists() else header + "\n"
        self.record.write_text(text + row + "\n", encoding="utf-8")

    def test_ear_accepted_model_is_ready_but_never_reported_as_a_gate_pass(self):
        digest = bundle(self.store, "pyro", data=b"ear accepted pyro", gate="FAIL")
        self.signoff("pyro", digest)
        (row,) = readiness(self.store, speakers=["pyro"], signoff_record=self.record)
        self.assertTrue(row["ready"], row["blocked_reason"])
        self.assertIsNone(row["blocked_reason"])
        self.assertEqual(row["acceptance_basis"], "owner-ear")
        # The measurement is still shown: ear acceptance is not a PASS.
        self.assertEqual(row["gate_status"], "FAIL")

    def test_ear_acceptance_bound_to_other_bytes_does_not_ready_a_model(self):
        bundle(self.store, "pyro", data=b"current pyro", gate="FAIL")
        self.signoff("pyro", "a" * 64)
        (row,) = readiness(self.store, speakers=["pyro"], signoff_record=self.record)
        self.assertFalse(row["ready"])
        self.assertIn("not PASS", row["blocked_reason"])
        self.assertIsNone(row["acceptance_basis"])

    def test_a_rejected_verdict_does_not_ready_the_model(self):
        digest = bundle(self.store, "pyro", data=b"rejected pyro", gate="FAIL")
        self.signoff("pyro", digest, verdict="reject")
        (row,) = readiness(self.store, speakers=["pyro"], signoff_record=self.record)
        self.assertFalse(row["ready"])
        self.assertIsNone(row["acceptance_basis"])

    def test_donor_voices_still_need_their_own_measured_pass(self):
        scout = bundle(self.store, "scout", data=b"donor scout", gate="FAIL")
        self.signoff("bot_worker", scout)
        donor, own = readiness(self.store, speakers=["bot_worker", "scout"],
                               signoff_record=self.record)
        self.assertFalse(donor["ready"])
        self.assertIn("not PASS", donor["blocked_reason"])
        self.assertIsNone(donor["acceptance_basis"])
        # The ear verdict belongs to the owner of the bytes, not to a borrower.
        self.assertFalse(own["ready"])

    def test_unreadable_signoff_record_fails_closed_with_the_real_gate_reason(self):
        bundle(self.store, "pyro", data=b"pyro with broken record", gate="FAIL")
        self.record.write_text("garbage without columns\n", encoding="utf-8")
        (row,) = readiness(self.store, speakers=["pyro"], signoff_record=self.record)
        self.assertFalse(row["ready"])
        self.assertIn("not PASS", row["blocked_reason"])

    def test_cli_states_the_acceptance_basis(self):
        digest = bundle(self.store, "pyro", data=b"pyro cli", gate="FAIL")
        self.signoff("pyro", digest)
        with mock.patch("run.rvc_readiness.PRODUCTION_SPEAKERS", ("pyro",)), \
                mock.patch("run.rvc_readiness._validator_identity", return_value="vid-1"):
            stream = io.StringIO()
            with contextlib.redirect_stdout(stream):
                main(["--model-store", str(self.store),
                      "--signoff-record", str(self.record)])
        self.assertIn("1/1 ready", stream.getvalue())
        self.assertIn("basis=owner-ear", stream.getvalue())


def _production_decision(path, *, speaker, line_id, line_hash, model_sha256,
                         recipe_hash, voice_donor="", verdict="accept",
                         date="2026-10-28"):
    import csv
    from qa.signoff import PRODUCTION_COLUMNS
    row = {"version": "1", "date": date, "scope": "recipe", "speaker": speaker,
           "line_id": line_id, "line_hash": line_hash,
           "model_sha256": model_sha256, "voice_donor": voice_donor,
           "recipe_hash": recipe_hash, "audio_sha256": "",
           "page_sha256": "a" * 64, "verdict": verdict, "note": "readiness fixture"}
    text = path.read_text(encoding="utf-8") if path.exists() else ""
    with path.open("a", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=PRODUCTION_COLUMNS,
                                delimiter="\t", lineterminator="\n")
        if not text:
            writer.writeheader()
        writer.writerow(row)
    return row


class ProductionApprovalReadinessTests(unittest.TestCase):
    """Readiness separates model authority from the current recipe decision."""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(dir=TMP)
        self.addCleanup(self.temp.cleanup)
        self.store = Path(self.temp.name)
        self.record = self.store / "production.tsv"
        self.signoffs = self.store / "signoffs.tsv"
        self.planned_lines = []
        self.refs = mock.patch("mapping.reference_set.references_for", return_value=())
        self.refs.start()
        self.addCleanup(self.refs.stop)

    def line(self, speaker, line_id="L1", line_hash=None, owner=None):
        return {"line_id": line_id, "rel_path": f"{line_id}.wav",
                "hungarian": "Ez itt rendben van", "tags": "", "style": "",
                "seconds": 1.0, "voice_speaker": owner or speaker,
                "line_hash": line_hash or hashlib.sha256(line_id.encode()).hexdigest()}

    def lines(self, speaker, line_id="L1", line_hash=None, owner=None):
        self.planned_lines = [self.line(speaker, line_id, line_hash, owner)]
        return self.planned_lines

    def planned(self, lines, speaker, **kwargs):
        from run.generate_dub import plan_speaker
        with mock.patch("run.generate_dub.load_speaker_lines", return_value=lines):
            return plan_speaker(speaker, model_store=self.store, require_rvc=True,
                                production_record=self.record,
                                signoff_record=self.signoffs, **kwargs)

    def readiness(self, speaker, *, production_record=True, **kwargs):
        kwargs.setdefault("signoff_record", self.signoffs)
        # An injected store is refreshed by readiness itself; never pass the
        # record path as well.
        record = (None if "production_store" in kwargs
                  else self.record if production_record else None)
        # Readiness must plan exactly the fixture lines the approval was written
        # for; otherwise it would judge unrelated catalogue lines instead.
        with mock.patch("run.generate_dub.load_speaker_lines",
                        return_value=self.planned_lines):
            return readiness(self.store, speakers=[speaker],
                             production_record=record, **kwargs)[0]

    def approve(self, plan_row, verdict="accept"):
        return _production_decision(
            self.record, speaker=plan_row["voice_speaker"],
            line_id=plan_row["line_id"], line_hash=plan_row["line_hash"],
            model_sha256=plan_row["rvc_model_hash"],
            voice_donor=plan_row["voice_donor"] or "",
            recipe_hash=plan_row["recipe_hash"], verdict=verdict)

    def test_pending_recipe_is_not_ready_even_when_the_model_is(self):
        bundle(self.store, "scout")
        lines = self.lines("scout")
        row = self.readiness("scout")
        self.assertTrue(row["model_ready"])
        self.assertFalse(row["ready"])
        self.assertFalse(row["production_ready"])
        self.assertEqual((row["gate_status"], row["acceptance_basis"]),
                         ("PASS", "gate"))
        # No take bytes were evaluated yet, so the take state stays pending.
        self.assertEqual((row["recipe_state"], row["take_state"]), ("pending", "pending"))
        self.assertIn("no production decision", row["blocked_reason"])

    def test_accepted_recipe_makes_readiness_agree_with_the_planner(self):
        bundle(self.store, "scout")
        lines = self.lines("scout")
        proposed = self.planned(lines, "scout")["pending_lines"][0]
        self.approve(proposed)
        row = self.readiness("scout")
        self.assertTrue(row["ready"], row["blocked_reason"])
        self.assertTrue(row["model_ready"])
        self.assertEqual(row["recipe_state"], "accepted")
        self.assertIsNone(row["blocked_reason"])
        self.assertEqual(row["acceptance_basis"], "gate")

    def test_ready_scout_donor_does_not_make_bot_worker_production_ready(self):
        donor_hash = bundle(self.store, "scout")
        lines = self.lines("bot_worker", owner="bot_worker")
        row = self.readiness("bot_worker")
        self.assertEqual(row["identity_source"], "scout")
        self.assertTrue(row["model_ready"])
        self.assertFalse(row["ready"])
        self.assertIn("no production decision", row["blocked_reason"])
        self.assertNotIn("not PASS", row["blocked_reason"])
        self.assertEqual(row["model_hash"], donor_hash)
        proposed = self.planned(lines, "bot_worker")["pending_lines"][0]
        self.assertEqual((proposed["voice_donor"], proposed["rvc_model_hash"]),
                         ("scout", donor_hash))
        self.approve(proposed)
        row = self.readiness("bot_worker")
        self.assertTrue(row["ready"], row["blocked_reason"])
        self.assertEqual(row["identity_source"], "scout")

    def test_pyro_owner_ear_stays_separate_from_production_recipe_approval(self):
        from qa.signoff import COLUMNS
        digest = bundle(self.store, "pyro", data=b"pyro ear model", gate="FAIL")
        row = "\t".join(["2026-10-27", "pyro", "accept", "owner-ear", digest,
                         "0" * 64, "42", ""])
        self.signoffs.write_text("\t".join(COLUMNS) + "\n" + row + "\n",
                                 encoding="utf-8")
        lines = self.lines("pyro")
        pending = self.readiness("pyro")
        self.assertTrue(pending["model_ready"])
        self.assertFalse(pending["ready"])
        self.assertEqual((pending["acceptance_basis"], pending["gate_status"]),
                         ("owner-ear", "FAIL"))
        self.assertIn("no production decision", pending["blocked_reason"])
        proposed = self.planned(lines, "pyro")["pending_lines"][0]
        self.approve(proposed)
        approved = self.readiness("pyro")
        self.assertTrue(approved["ready"], approved["blocked_reason"])
        self.assertEqual((approved["acceptance_basis"], approved["gate_status"]),
                         ("owner-ear", "FAIL"))
        self.assertNotEqual(approved["acceptance_basis"], "gate")

    def test_revocation_is_seen_on_the_next_readiness_refresh(self):
        bundle(self.store, "scout")
        lines = self.lines("scout")
        proposed = self.planned(lines, "scout")["pending_lines"][0]
        self.approve(proposed)
        self.assertTrue(self.readiness("scout")["ready"])
        _production_decision(
            self.record, speaker="scout", line_id="L1",
            line_hash=proposed["line_hash"],
            model_sha256=proposed["rvc_model_hash"],
            recipe_hash=proposed["recipe_hash"], verdict="reject",
            date="2026-10-29")
        revoked = self.readiness("scout")
        self.assertFalse(revoked["ready"])
        self.assertEqual(revoked["recipe_state"], "rejected")
        self.assertIn("recipe was explicitly rejected", revoked["blocked_reason"])

    def test_injected_store_is_refreshed_on_every_readiness_pass(self):
        from qa.signoff import ProductionDecisionStore
        bundle(self.store, "scout")
        lines = self.lines("scout")
        proposed = self.planned(lines, "scout")["pending_lines"][0]
        self.approve(proposed)
        injected = ProductionDecisionStore(self.record)
        self.assertTrue(self.readiness("scout", production_store=injected)["ready"])
        # External owner append: readiness itself must reread the source, with no
        # separate caller refresh, so the injected snapshot cannot go stale.
        _production_decision(
            self.record, speaker="scout", line_id="L1",
            line_hash=proposed["line_hash"],
            model_sha256=proposed["rvc_model_hash"],
            recipe_hash=proposed["recipe_hash"], verdict="reject",
            date="2026-10-29")
        revoked = self.readiness("scout", production_store=injected)
        self.assertFalse(revoked["ready"])
        self.assertEqual(revoked["recipe_state"], "rejected")

    def test_aggregate_state_uses_deterministic_severity(self):
        from run.rvc_readiness import _aggregate_state
        self.assertEqual(_aggregate_state(["pending", "rejected"]), "rejected")
        self.assertEqual(_aggregate_state(["rejected", "pending"]), "rejected")
        self.assertEqual(_aggregate_state(["accepted", "pending"]), "pending")
        self.assertEqual(_aggregate_state(["accepted", "unknown"]), "unknown")
        self.assertEqual(_aggregate_state(["accepted", "accepted"]), "accepted")
        self.assertIsNone(_aggregate_state([]))
        self.assertIsNone(_aggregate_state([None, None]))

    def test_readiness_aggregate_cannot_hide_a_later_rejected_recipe(self):
        bundle(self.store, "scout")
        first, second = self.line("scout", "L1"), self.line("scout", "L2")
        planned = self.planned([first, second], "scout")["pending_lines"]
        self.approve({row["line_id"]: row for row in planned}["L2"], verdict="reject")
        for order in ([first, second], [second, first]):
            with self.subTest(order=[row["line_id"] for row in order]):
                self.planned_lines = order
                row = self.readiness("scout")
                self.assertEqual(row["recipe_state"], "rejected")

    def test_stale_and_failed_gate_agree_with_the_planner(self):
        digest = bundle(self.store, "scout")
        provenance = self.store / "scout/provenance.txt"
        record = json.loads(provenance.read_text(encoding="utf-8"))
        record["validation"]["gate"]["criteria_version"] = "obsolete"
        provenance.write_text(json.dumps(record), encoding="utf-8")
        row = self.readiness("scout")
        self.assertFalse(row["ready"])
        self.assertFalse(row["model_ready"])
        self.assertIn("gate criteria", row["blocked_reason"])
        record["validation"]["gate"]["status"] = "FAIL"
        record["validation"]["passed"] = False
        record["validation"]["model_hash"] = digest
        provenance.write_text(json.dumps(record), encoding="utf-8")
        failed = self.readiness("scout")
        self.assertFalse(failed["ready"])
        self.assertFalse(failed["model_ready"])
        self.assertIn("not PASS", failed["blocked_reason"])


if __name__ == "__main__":
    unittest.main()
