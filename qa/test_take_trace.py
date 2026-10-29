"""Contract tests for durable take lineage in the shared SQLite database.

The point of the adapter is that a *typed* record survives the round trip and
that a database can never be talked into claiming a measurement it does not
have.  So these tests open a real SQLite file, apply the real committed schema,
and insert through the real adapter - no mocked connection, no mocked row.
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
import tempfile
import unittest
from pathlib import Path

from pipeline import take_lineage as lineage
from run import catalog_db, take_trace

ROOT = Path(__file__).resolve().parents[1]
STAGING = ROOT / "bin/staging"


def schema_without_lineage() -> str:
    text = (ROOT / "run/schema.sql").read_text(encoding="utf-8")
    head, marker, _tail = text.partition(take_trace.LINEAGE_MARKER)
    assert marker, "the committed schema must contain the lineage section marker"
    return head


def stage(**overrides) -> lineage.StageRecord:
    values = dict(stage="raw", component="component", component_version="1",
                  status="complete", options={"b": 2, "a": 1}, seed=7,
                  input_sha256="a" * 64, output_sha256="b" * 64,
                  output_bytes=12, artifact="/owned/out.wav",
                  request_sha256="c" * 64, detail={"ordered": [1, 2]})
    values.update(overrides)
    return lineage.stage_record(**values)


def request(text="Szia.", copies=2) -> lineage.RequestEvidence:
    references = tuple(
        lineage.reference_evidence(index, f"ref {index}",
                                   b"audio-" + bytes([index]))
        for index in range(copies))
    return lineage.request_evidence(task="clon", text=text,
                                    options={"seed": 42, "top_k": 30},
                                    references=references, serialized={"text": text})


def attempt(**overrides) -> lineage.AttemptRecord:
    values = dict(component="component", component_version="1", stage="raw",
                  status="complete", outcome="generated", attempt=0, seed=9,
                  part=1, part_count=1, request=request(),
                  output_sha256="d" * 64, output_bytes=34,
                  artifact="/owned/attempt.wav", selected=True, detail={"note": "x"})
    values.update(overrides)
    return lineage.attempt_record(**values)


class LineageDatabaseTests(unittest.TestCase):
    def setUp(self) -> None:
        STAGING.mkdir(parents=True, exist_ok=True)
        self.temp = tempfile.TemporaryDirectory(dir=STAGING)
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / "lineage.db"
        conn = sqlite3.connect(self.path)
        conn.row_factory = sqlite3.Row
        conn.executescript(catalog_db.SCHEMA_PATH.read_text(encoding="utf-8"))
        conn.execute("PRAGMA foreign_keys = ON;")
        self.conn = conn
        self.addCleanup(conn.close)
        self._prerequisites()

    def _prerequisites(self) -> None:
        self.conn.execute("INSERT INTO \"class\" (slug, name) VALUES ('demoman', 'Demoman')")
        self.conn.execute("INSERT INTO speaker (slug, name, class_slug) "
                          "VALUES ('demoman', 'Demoman', 'demoman')")
        self.conn.execute(
            "INSERT INTO line (id, speaker_slug, verdict, source_crc32, source_bytes) "
            "VALUES ('vo/line01', 'demoman', 'translate', 'deadbeef', 10)")
        self.conn.execute(
            "INSERT INTO \"run\" (run_id, game_root, game_index_hash, graph_hash, status) "
            "VALUES ('run-1', '/game', 'idx', 'graph', 'running')")
        self.conn.execute(
            "INSERT INTO take (take_id, line_id, run_id, audio_hash, output_path) "
            "VALUES ('take-1', 'vo/line01', 'run-1', 'e'*64, 'sound/vo/line01.wav')")
        self.conn.commit()

    # -- migration ---------------------------------------------------------
    def test_additive_migration_keeps_existing_rows_and_runs_twice(self) -> None:
        old_path = Path(self.temp.name) / "old.db"
        old = sqlite3.connect(old_path)
        old.executescript(schema_without_lineage())
        old.execute("INSERT INTO \"class\" (slug, name) VALUES ('soldier', 'Soldier')")
        old.commit()
        self.assertNotIn("lineage_batch", {row[0] for row in old.execute(
            "SELECT name FROM sqlite_master WHERE type='table'")})
        take_trace.ensure_schema(old)
        take_trace.ensure_schema(old)
        tables = {row[0] for row in old.execute(
            "SELECT name FROM sqlite_master WHERE type='table'")}
        self.assertLessEqual({"lineage_batch", "lineage_stage", "lineage_attempt",
                              "lineage_attempt_reference"}, tables)
        self.assertEqual([row[0] for row in old.execute("SELECT slug FROM \"class\"")],
                         ["soldier"])
        old.close()

    # -- round trips -------------------------------------------------------
    def test_batch_parentage_round_trips_and_splits_a_failed_parent(self) -> None:
        take_trace.save_batch(self.conn, lineage.batch_record(
            batch_id="batch-1", take_id="take-1", status="failed", detail={"reason": "exit 1"}))
        for part in (1, 2):
            take_trace.save_batch(self.conn, lineage.batch_record(
                batch_id=f"batch-1.p{part}", take_id="take-1", status="complete",
                part=part, part_count=2, parent_batch_id="batch-1"))
        tree = take_trace.take_tree(self.conn, "take-1")
        self.assertEqual(len(tree["batches"]), 1)
        parent = tree["batches"][0]
        self.assertEqual(parent["batch"].batch_id, "batch-1")
        self.assertEqual([child["batch"].batch_id for child in parent["children"]],
                         ["batch-1.p1", "batch-1.p2"])
        self.assertEqual(take_trace.load_batch(self.conn, "batch-1.p2"),
                         lineage.batch_record(batch_id="batch-1.p2", take_id="take-1",
                                              status="complete", part=2, part_count=2,
                                              parent_batch_id="batch-1"),)

    def test_stage_and_attempt_keep_typed_identity_options_and_references(self) -> None:
        original_stage = stage()
        take_trace.save_stage(self.conn, "stage-1", "take-1", original_stage)
        take_trace.save_batch(self.conn, lineage.batch_record(
            batch_id="batch-1", take_id="take-1", status="complete"))
        original_attempt = attempt()
        take_trace.save_attempt(self.conn, "attempt-1", "batch-1", original_attempt)
        self.conn.commit()
        self.assertEqual(take_trace.load_stage(self.conn, "stage-1"), original_stage)
        self.assertEqual(take_trace.load_attempt(self.conn, "attempt-1"), original_attempt)

    def test_selected_and_retry_attempts_are_both_retained(self) -> None:
        take_trace.save_batch(self.conn, lineage.batch_record(
            batch_id="batch-1", take_id="take-1", status="complete"))
        take_trace.save_attempt(self.conn, "attempt-0", "batch-1", attempt(
            attempt=0, status="failed", outcome="timeout", selected=False,
            output_sha256=None, output_bytes=None, artifact=None,
            failure="adapter exceeded step budget"))
        take_trace.save_attempt(self.conn, "attempt-1", "batch-1", attempt(attempt=1))
        tree = take_trace.take_tree(self.conn, "take-1")
        attempts = tree["batches"][0]["attempts"]
        self.assertEqual([item.attempt for item in attempts], [0, 1])
        self.assertEqual([item.selected for item in attempts], [False, True])
        self.assertEqual(attempts[0].failure, "adapter exceeded step budget")
        self.assertEqual(attempts[0].status, "failed")

    def test_tree_is_deterministic_and_stable_across_reopen(self) -> None:
        take_trace.save_batch(self.conn, lineage.batch_record(
            batch_id="batch-1", take_id="take-1", status="complete"))
        take_trace.save_batch(self.conn, lineage.batch_record(
            batch_id="batch-2", take_id="take-1", status="failed",
            parent_batch_id="batch-1", part=1, part_count=1))
        take_trace.save_stage(self.conn, "stage-z", "take-1", stage(stage="master"))
        take_trace.save_stage(self.conn, "stage-a", "take-1", stage(stage="raw"))
        take_trace.save_attempt(self.conn, "attempt-1", "batch-1", attempt())
        self.conn.commit()
        first = take_trace.take_tree(self.conn, "take-1")
        reopened = sqlite3.connect(self.path)
        reopened.row_factory = sqlite3.Row
        self.addCleanup(reopened.close)
        second = take_trace.take_tree(reopened, "take-1")
        self.assertEqual(json.dumps(first, default=lambda item: item.__dict__, sort_keys=True),
                         json.dumps(second, default=lambda item: item.__dict__, sort_keys=True))
        self.assertEqual([record.stage for record in first["stages"]], ["master", "raw"])

    # -- unknown history ---------------------------------------------------
    def test_unknown_history_is_explicit_and_invents_nothing(self) -> None:
        record = take_trace.record_unknown_stage(
            self.conn, "legacy-stage", "take-1", stage="rvc", component="legacy",
            component_version="0", reason="artifact pruned before lineage existed")
        self.assertEqual(record.status, "unknown")
        loaded = take_trace.load_stage(self.conn, "legacy-stage")
        self.assertEqual(loaded, record)
        self.assertIsNone(loaded.seed)
        self.assertIsNone(loaded.options)
        self.assertIsNone(loaded.output_sha256)
        self.assertIsNone(loaded.output_bytes)
        self.assertEqual(loaded.detail["reason"],
                         "artifact pruned before lineage existed")

    # -- fail closed -------------------------------------------------------
    def test_database_rejects_rows_that_claim_unmeasured_values(self) -> None:
        cases = [
            ("unknown stage with bytes",
             "INSERT INTO lineage_stage (stage_id, take_id, stage, component, "
             "component_version, status, output_sha256, output_bytes, artifact) "
             "VALUES ('s', 'take-1', 'raw', 'c', '1', 'unknown', 'b', 5, '/x')"),
            ("complete stage without artifact",
             "INSERT INTO lineage_stage (stage_id, take_id, stage, component, "
             "component_version, status, input_sha256, output_sha256, output_bytes) "
             "VALUES ('s', 'take-1', 'raw', 'c', '1', 'complete', 'a', 'b', 5)"),
            ("unknown batch with request identity",
             "INSERT INTO lineage_batch (batch_id, take_id, status, request_sha256) "
             "VALUES ('b', 'take-1', 'unknown', 'a')"),
            ("batch part beyond count",
             "INSERT INTO lineage_batch (batch_id, take_id, status, part, part_count) "
             "VALUES ('b', 'take-1', 'complete', 3, 2)"),
            ("batch that parents itself",
             "INSERT INTO lineage_batch (batch_id, take_id, status, parent_batch_id) "
             "VALUES ('b', 'take-1', 'complete', 'b')"),
        ]
        for label, statement in cases:
            with self.subTest(label=label), self.assertRaises(sqlite3.IntegrityError):
                self.conn.execute(statement)
                self.conn.rollback()

    def test_adapter_refuses_invalid_records_and_duplicate_history(self) -> None:
        with self.assertRaises(ValueError):
            take_trace.save_batch(self.conn, lineage.BatchRecord(
                batch_id="batch-1", take_id="take-1", status="not-a-status"))
        take_trace.save_batch(self.conn, lineage.batch_record(
            batch_id="batch-1", take_id="take-1", status="complete"))
        with self.assertRaises(sqlite3.IntegrityError):
            take_trace.save_batch(self.conn, lineage.batch_record(
                batch_id="batch-1", take_id="take-1", status="failed"))
        self.conn.rollback()

    def test_attempt_requires_an_existing_batch(self) -> None:
        with self.assertRaises(sqlite3.IntegrityError):
            take_trace.save_attempt(self.conn, "attempt-1", "missing-batch", attempt())
        self.conn.rollback()

    def test_rows_never_store_audio_bytes(self) -> None:
        take_trace.save_batch(self.conn, lineage.batch_record(
            batch_id="batch-1", take_id="take-1", status="complete"))
        take_trace.save_attempt(self.conn, "attempt-1", "batch-1", attempt())
        take_trace.save_stage(self.conn, "stage-1", "take-1", stage())
        for table in ("lineage_batch", "lineage_stage", "lineage_attempt",
                      "lineage_attempt_reference"):
            columns = [row[1] for row in self.conn.execute(f"PRAGMA table_info({table})")]
            self.assertFalse([name for name in columns
                              if name in {"audio", "pcm", "samples", "weights", "log"}],
                             f"{table} must not store audio/weights/logs")
        payload = json.dumps([dict(row) for row in self.conn.execute(
            "SELECT * FROM lineage_attempt")])
        self.assertNotIn("audio-", payload)

    def test_cycle_and_unreachable_batches_are_refused(self) -> None:
        take_trace.save_batch(self.conn, lineage.batch_record(
            batch_id="cycle-a", take_id="take-1", status="failed"))
        take_trace.save_batch(self.conn, lineage.batch_record(
            batch_id="cycle-b", take_id="take-1", status="failed", parent_batch_id="cycle-a"))
        self.conn.execute("UPDATE lineage_batch SET parent_batch_id = 'cycle-b' "
                          "WHERE batch_id = 'cycle-a'")
        with self.assertRaisesRegex(ValueError, "cycle"):
            take_trace.take_tree(self.conn, "take-1")
        self.conn.rollback()
        self.conn.execute("DELETE FROM lineage_batch")
        take_trace.save_batch(self.conn, lineage.batch_record(
            batch_id="root", take_id="take-1", status="complete"))
        self.conn.execute(
            "INSERT INTO take (take_id, line_id, run_id, audio_hash, output_path) "
            "VALUES ('take-2', 'vo/line01', 'run-1', 'f'*64, 'sound/vo/line02.wav')")
        take_trace.save_batch(self.conn, lineage.batch_record(
            batch_id="other-take-child", take_id="take-2", status="complete",
            parent_batch_id="root"))
        with self.assertRaisesRegex(ValueError, "without a reachable root"):
            take_trace.take_tree(self.conn, "take-2")

    def test_referenced_history_cannot_be_deleted(self) -> None:
        take_trace.save_batch(self.conn, lineage.batch_record(
            batch_id="batch-1", take_id="take-1", status="complete"))
        take_trace.save_stage(self.conn, "stage-1", "take-1", stage())
        take_trace.save_attempt(self.conn, "attempt-1", "batch-1", attempt())
        with self.assertRaises(sqlite3.IntegrityError):
            self.conn.execute("DELETE FROM take WHERE take_id = 'take-1'")
        self.conn.rollback()
        with self.assertRaises(sqlite3.IntegrityError):
            self.conn.execute("DELETE FROM lineage_batch WHERE batch_id = 'batch-1'")

    def test_lineage_section_is_defined_exactly_once(self) -> None:
        section = take_trace.lineage_schema_section()
        self.assertIn("lineage_attempt", section)
        self.assertEqual((ROOT / "run/schema.sql").read_text(encoding="utf-8").count(
            take_trace.LINEAGE_MARKER), 1)
        with tempfile.TemporaryDirectory(dir=STAGING) as directory:
            path = Path(directory) / "broken.sql"
            path.write_text("-- TAKE_LINEAGE_BEGIN\nCREATE TABLE IF NOT EXISTS x (y);\n"
                            "-- TAKE_LINEAGE_BEGIN\n", encoding="utf-8")
            with self.assertRaises(ValueError):
                take_trace.lineage_schema_section(path)


if __name__ == "__main__":
    unittest.main()
