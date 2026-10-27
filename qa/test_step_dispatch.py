"""Execution tests using real graph evidence and a fake subprocess boundary."""

import csv
import hashlib
import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from qa.signoff import COLUMNS
from run import catalog_db
from run.rvc_train import dataset_hash
from run import step_dispatch


class DispatchTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(dir=catalog_db.ROOT / "thirdparty/tmp")
        self.root = Path(self.temp.name)
        self.dataset = self.root / "dataset"
        (self.dataset / "scout").mkdir(parents=True)
        (self.dataset / "scout/clip.wav").write_bytes(b"clip")
        self.models = self.root / "models"
        (self.models / "scout").mkdir(parents=True)
        (self.models / "scout/model.pth").write_bytes(b"model")
        self.model_hash = hashlib.sha256(b"model").hexdigest()
        self.record = {"dataset_hash": dataset_hash(self.dataset / "scout"),
                       "training_identity": "a" * 64, "model_hash": self.model_hash,
                       "validation": {"passed": True, "model_hash": self.model_hash}}
        self.write_record()
        self.audition = self.root / "audition"
        self.signoffs = self.root / "signoffs.tsv"
        self.db = self.root / "catalog.db"
        self.conn = catalog_db.connect(self.db)
        catalog_db.init_schema(self.conn)
        self.speakers = patch.object(catalog_db.reference_set, "PRODUCTION_SPEAKERS", ("scout",))
        self.speakers.start()
        self.options = dict(dataset_root=self.dataset, model_store=self.models,
                            audition_root=self.audition, signoff_path=self.signoffs)

    def tearDown(self):
        self.speakers.stop()
        self.conn.close()
        self.temp.cleanup()

    def write_record(self):
        (self.models / "scout/provenance.txt").write_text(json.dumps(self.record))

    def accepted_audition(self):
        self.audition.mkdir(exist_ok=True)
        (self.audition / "selection.json").write_text(json.dumps({"speakers": {"scout": []}}))
        (self.audition / "gate-verdicts.json").write_text(json.dumps({"model_sha256": {"scout": self.model_hash}}))
        (self.audition / "listen.html").write_text("<html>page</html>")
        with (self.audition / "audition.tsv").open("w") as stream:
            stream.write("speaker\tline_id\tmodel_sha256\nscout\tL1\t" + self.model_hash + "\n")
        with self.signoffs.open("w", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=COLUMNS, delimiter="\t")
            writer.writeheader()
            writer.writerow(dict(date="2026-10-27", speaker="scout", verdict="accept",
                                 basis="owner-ear", model_sha256=self.model_hash,
                                 page_sha256=hashlib.sha256((self.audition / "listen.html").read_bytes()).hexdigest(),
                                 seed="42", note=""))

    def plan(self):
        return catalog_db.derive_workflow_plan(self.conn, **self.options)

    def seed_upstream(self):
        rows = self.plan()
        with self.conn:
            self.conn.execute('INSERT INTO "run" VALUES (?, ?, ?, ?, ?)',
                              ("seed", "game", "index", "graph", "passed"))
            for row in rows[:4]:
                self.conn.execute("INSERT INTO step_run VALUES (?, ?, ?, ?, ?, ?, ?)",
                                  ("seed", row["step"], row["input_hash"], row["parameters_hash"],
                                   row["code_hash"], "out", "passed"))

    def test_stale_identity_and_audition_execute_in_graph_order(self):
        self.record["validation"]["passed"] = False
        self.write_record()
        self.seed_upstream()
        calls = []

        def run(command):
            calls.append(command)
            if command[2] == "run.rvc_retrain":
                self.record["validation"]["passed"] = True
                self.write_record()
            elif command[2] == "run.audition" and "--skip-render" in command:
                self.accepted_audition()
            return 0

        result = step_dispatch.dispatch(self.conn, **self.options, execute=True,
                                        command_runner=run)
        self.assertNotEqual(result, 0)  # synthesize_dub has no binding yet.
        self.assertEqual([command[2] for command in calls[:1]], ["run.rvc_retrain"])
        self.assertIn("scout", calls[0])
        self.assertEqual([command[2] for command in calls[1:]],
                         ["run.audition", "qa.audition_identity", "run.audition"])
        self.assertEqual({row[0] for row in self.conn.execute(
            "SELECT step_name FROM step_run WHERE status='passed'")},
            {"bootstrap", "extract_input", "verify_translation", "train_rvc",
             "rvc_identity_retrain", "owner_identity_audition"})
        self.assertEqual([row["status"] for row in self.plan()[4:6]], ["OFF", "OFF"])

    def test_current_models_rebuild_missing_ledger_without_retraining(self):
        self.accepted_audition()
        self.seed_upstream()
        row = self.plan()[4]
        self.assertIsNone(step_dispatch._commands(
            row, dataset_root=self.dataset, model_store=self.models,
            audition_root=self.audition))
        calls = []
        step_dispatch.dispatch(self.conn, **self.options, execute=True,
                               command_runner=lambda command: calls.append(command) or 0)
        self.assertNotIn("run.rvc_retrain", [command[2] for command in calls])
        self.assertEqual(self.conn.execute(
            "SELECT count(*) FROM step_run WHERE step_name='rvc_identity_retrain' AND status='passed'"
        ).fetchone()[0], 1)

    def test_current_owner_judgment_rebuilds_missing_ledger_without_rerender(self):
        self.accepted_audition()
        self.seed_upstream()
        before = (self.audition / "listen.html").read_bytes()
        calls = []
        step_dispatch.dispatch(self.conn, **self.options, execute=True,
                               command_runner=lambda command: calls.append(command) or 0)
        self.assertEqual(calls, [])
        self.assertEqual((self.audition / "listen.html").read_bytes(), before)
        self.assertEqual(self.conn.execute(
            "SELECT count(*) FROM step_run WHERE step_name='owner_identity_audition' AND status='passed'"
        ).fetchone()[0], 1)

    def test_up_to_date_steps_do_not_dispatch(self):
        self.accepted_audition()
        self.seed_upstream()
        self.assertNotEqual(step_dispatch.dispatch(self.conn, **self.options, execute=True,
                                                   command_runner=lambda _: 0), 0)
        before = self.db.read_bytes()
        self.assertNotEqual(step_dispatch.dispatch(self.conn, **self.options, execute=True,
                                                   command_runner=lambda _: self.fail("ran command")), 0)
        self.assertEqual(self.db.read_bytes(), before)

    def test_unbound_forced_step_refuses_without_running(self):
        self.assertNotEqual(step_dispatch.dispatch(self.conn, **self.options, execute=True,
                                                   command_runner=lambda _: self.fail("ran command")), 0)
        self.assertEqual(self.conn.execute("SELECT count(*) FROM step_run").fetchone()[0], 0)

    def test_failed_command_never_passes_and_stops(self):
        self.accepted_audition()
        self.record["validation"]["passed"] = False
        self.write_record()
        self.seed_upstream()
        calls = []
        self.assertNotEqual(step_dispatch.dispatch(
            self.conn, **self.options, execute=True,
            command_runner=lambda command: calls.append(command) or 23), 0)
        self.assertEqual(len(calls), 1)
        self.assertEqual(self.conn.execute("SELECT count(*) FROM step_run WHERE step_name='rvc_identity_retrain'").fetchone()[0], 0)

    def test_dry_run_does_not_modify_ledger(self):
        self.accepted_audition()
        self.seed_upstream()
        self.conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        before = self.db.read_bytes()
        self.assertEqual(step_dispatch.dispatch(self.conn, **self.options, execute=False,
                                                command_runner=lambda _: self.fail("ran command")), 0)
        self.assertEqual(self.db.read_bytes(), before)
        self.assertEqual(self.conn.execute("SELECT count(*) FROM step_run").fetchone()[0], 4)

    def test_retrain_speaker_evidence_is_structured(self):
        self.record["dataset_hash"] = "0" * 64
        self.record["validation"]["passed"] = False
        self.write_record()
        row = self.plan()[4]
        self.assertEqual(row["speaker_evidence"]["scout"], ["stale_by_dataset", "unvalidated"])

    def test_unvalidated_current_model_uses_adoption_not_retraining(self):
        self.record["validation"]["passed"] = False
        self.write_record()
        self.seed_upstream()
        output = []
        from contextlib import redirect_stdout
        from io import StringIO
        with redirect_stdout(StringIO()) as stream:
            step_dispatch.dispatch(self.conn, **self.options, execute=False)
        output = stream.getvalue()
        self.assertIn("--adopt scout=", output)
        self.assertIn(str(self.models / "scout"), output)

    def test_pending_owner_review_does_not_record_a_false_pass(self):
        self.seed_upstream()
        self.assertNotEqual(step_dispatch.dispatch(self.conn, **self.options, execute=True,
                                                   command_runner=lambda _: 0), 0)
        self.assertEqual(self.conn.execute("SELECT count(*) FROM step_run WHERE step_name='owner_identity_audition' AND status='passed'").fetchone()[0], 0)

    def test_audition_incomplete_selection_cannot_receive_a_pass(self):
        self.accepted_audition()
        (self.audition / "selection.json").write_text(json.dumps({"speakers": {"other": []}}))
        self.seed_upstream()
        self.assertNotEqual(step_dispatch.dispatch(self.conn, **self.options, execute=True,
                                                   command_runner=lambda _: 0), 0)
        self.assertEqual(self.conn.execute("SELECT count(*) FROM step_run WHERE step_name='owner_identity_audition' AND status='passed'").fetchone()[0], 0)

    def test_shell_entrypoint_plans_without_writing(self):
        self.accepted_audition()
        self.seed_upstream()
        self.conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        before = self.db.read_bytes()
        command = ["bash", "run/run.sh", "--plan-steps", "--db", str(self.db),
                   "--dataset-root", str(self.dataset), "--model-store", str(self.models),
                   "--audition-root", str(self.audition), "--signoff-path", str(self.signoffs)]
        with patch.dict("os.environ", {"PYTHONPATH": str(catalog_db.ROOT)}):
            result = subprocess.run(command, cwd=catalog_db.ROOT, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("rvc_identity_retrain: BLOCKED:", result.stdout)
        self.assertEqual(self.db.read_bytes(), before)


if __name__ == "__main__":
    unittest.main()
