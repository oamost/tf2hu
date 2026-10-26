"""Tests for the deterministic catalog and content-addressed workflow ledger."""

from __future__ import annotations

import json
import shutil
import sqlite3
import subprocess
import tempfile
import unittest
from pathlib import Path

from run import catalog_db

ROOT = Path(__file__).resolve().parents[1]
STAGING = ROOT / "bin/staging"
TABLES = catalog_db.EXPECTED_TABLES


class CatalogDatabaseTests(unittest.TestCase):
    def setUp(self) -> None:
        STAGING.mkdir(parents=True, exist_ok=True)
        self.temp = tempfile.TemporaryDirectory(dir=STAGING)
        self.directory = Path(self.temp.name)
        self.db_path = self.directory / "catalog.db"

    def tearDown(self) -> None:
        self.temp.cleanup()

    def test_schema_initialization_enables_foreign_keys_and_wal(self) -> None:
        catalog_db.rebuild_catalog(catalog_db.DEFAULT_DB_PATH)
        persistent = catalog_db.connect(catalog_db.DEFAULT_DB_PATH)
        try:
            persisted_tables = {row[0] for row in persistent.execute(
                "SELECT name FROM sqlite_master WHERE type='table'")}
            self.assertTrue(set(TABLES) <= persisted_tables)
            self.assertEqual(persistent.execute("PRAGMA foreign_keys").fetchone()[0], 1)
            self.assertEqual(persistent.execute("PRAGMA journal_mode").fetchone()[0], "wal")
        finally:
            persistent.close()
        conn = catalog_db.connect(self.db_path)
        try:
            catalog_db.init_schema(conn)
            tables = {row[0] for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table'")}
            self.assertTrue(set(TABLES) <= tables)
            self.assertEqual(conn.execute("PRAGMA foreign_keys").fetchone()[0], 1)
            self.assertEqual(conn.execute("PRAGMA journal_mode").fetchone()[0], "wal")
        finally:
            conn.close()

    def test_rebuild_has_expected_catalog_counts_and_is_sqldiff_stable(self) -> None:
        first, second = self.directory / "first.db", self.directory / "second.db"
        counts = catalog_db.rebuild_catalog(first)
        catalog_db.rebuild_catalog(second)
        self.assertEqual({key: counts[key] for key in
                          ("class", "speaker", "voice_profile", "line", "translation", "glossary")},
                         {"class": 9, "speaker": 21, "voice_profile": 21,
                          "line": 12728, "translation": 12006, "glossary": 73})
        sqldiff = shutil.which("sqldiff")
        if not sqldiff:
            self.skipTest("sqldiff executable is unavailable")
        result = subprocess.run([sqldiff, str(first), str(second)], check=False,
                                capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, "")

    def test_pronunciation_rows_cover_owner_confirmed_and_in_game_terms(self) -> None:
        counts = catalog_db.rebuild_catalog(self.db_path)
        conn = catalog_db.connect(self.db_path)
        try:
            entries = dict(conn.execute("SELECT term, rendering FROM pronunciation"))
        finally:
            conn.close()
        self.assertEqual(counts["pronunciation"], 20)
        self.assertEqual({term: entries.get(term) for term in (
            "adjatok", "cimbora", "davay", "konnichiwa", "Bonk!", "Crit-a-Cola")},
            {"adjatok": "ad-ja-tok", "cimbora": "cim-bo-ra", "davay": "dáváj",
             "konnichiwa": "kon-ni-csi-vá", "Bonk!": "bonk",
             "Crit-a-Cola": "krit-a-kóla"})

    def test_empty_ledger_forces_required_steps_with_explicit_reason(self) -> None:
        conn = catalog_db.connect(self.db_path)
        try:
            catalog_db.init_schema(conn)
            plan = catalog_db.derive_workflow_plan(conn)
            for entry in plan:
                if not entry["optional"]:
                    self.assertEqual(entry["status"], "FORCED", entry["step"])
                    self.assertEqual(entry["reason"], "stale: no matching step_run in ledger")
        finally:
            conn.close()

    def test_step_fingerprints_and_upstream_staleness_cascade(self) -> None:
        conn = catalog_db.connect(self.db_path)
        try:
            catalog_db.init_schema(conn)
            fingerprints = {step.name: ("i", "p", "c")
                            for step in catalog_db.WORKFLOW_STEPS}
            conn.execute('INSERT INTO "run" VALUES (?, ?, ?, ?, ?)',
                         ("run-1", "game", "game-hash", "graph-hash", "passed"))
            for step in catalog_db.WORKFLOW_STEPS:
                i, p, c = fingerprints[step.name]
                conn.execute("INSERT INTO step_run VALUES (?, ?, ?, ?, ?, ?, ?)",
                             ("run-1", step.name, i, p, c, "out", "passed"))
            conn.commit()
            plan = catalog_db.derive_workflow_plan(conn, step_fingerprints=fingerprints)
            self.assertEqual(plan[0]["status"], "OFF")
            self.assertIn("up to date", plan[0]["reason"])
            for field in range(3):
                changed = dict(fingerprints)
                changed["bootstrap"] = tuple("changed" if idx == field else value
                                              for idx, value in enumerate(fingerprints["bootstrap"]))
                plan = catalog_db.derive_workflow_plan(conn, step_fingerprints=changed)
                self.assertEqual(plan[0]["status"], "FORCED")
                self.assertEqual(plan[1]["status"], "FORCED")
        finally:
            conn.close()

    def test_toggle_only_optional_unblocked_steps_and_forced_rejection(self) -> None:
        conn = catalog_db.connect(self.db_path)
        try:
            catalog_db.init_schema(conn)
            plan = catalog_db.derive_workflow_plan(conn)
            with self.assertRaisesRegex(ValueError, "cannot disable a FORCED step"):
                catalog_db.toggle_step(plan, "bootstrap", False)
            blocked = {"install_overlay": "blocked: QA has not passed"}
            plan = catalog_db.derive_workflow_plan(conn, enabled_optional={"install_overlay"})
            self.assertEqual(plan[-1]["status"], "ON")
            self.assertTrue(plan[-1]["togglable"])
            plan = catalog_db.derive_workflow_plan(conn, enabled_optional=set(), blockers=blocked)
            self.assertEqual(plan[-1]["status"], "BLOCKED")
            self.assertFalse(plan[-1]["togglable"])
        finally:
            conn.close()

    def test_force_rebuild_requires_double_confirmation_and_invalidates_downstream(self) -> None:
        conn = catalog_db.connect(self.db_path)
        try:
            catalog_db.init_schema(conn)
            conn.execute('INSERT INTO "run" VALUES (?, ?, ?, ?, ?)',
                         ("run-1", "game", "game-hash", "graph-hash", "passed"))
            for step in catalog_db.WORKFLOW_STEPS:
                conn.execute("INSERT INTO step_run VALUES (?, ?, ?, ?, ?, ?, ?)",
                             ("run-1", step.name, "i", "p", "c", "out", "passed"))
            for step in catalog_db.WORKFLOW_STEPS:
                for dep in step.depends_on:
                    conn.execute("INSERT INTO dependency VALUES (?, ?, ?)",
                                 ("run-1", step.name, dep))
            conn.commit()
            with self.assertRaisesRegex(PermissionError, "double confirmation"):
                catalog_db.force_rebuild(conn, "train_rvc", confirm_first=True)
            invalidated = catalog_db.force_rebuild(
                conn, "train_rvc", confirm_first=True, confirm_second=True)
            self.assertEqual(invalidated, ["train_rvc", "synthesize_dub", "qa_gate", "install_overlay"])
            remaining = {row[0] for row in conn.execute("SELECT step_name FROM step_run")}
            self.assertNotIn("train_rvc", remaining)
            self.assertNotIn("synthesize_dub", remaining)
        finally:
            conn.close()


if __name__ == "__main__":
    unittest.main()
