"""Tests for the deterministic catalog and content-addressed workflow ledger."""

from __future__ import annotations

import json
import shutil
import sqlite3
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from run import catalog_db
from run.rvc_train import dataset_hash

ROOT = Path(__file__).resolve().parents[1]
STAGING = ROOT / "bin/staging"
TABLES = catalog_db.EXPECTED_TABLES


class CatalogDatabaseTests(unittest.TestCase):
    def setUp(self) -> None:
        STAGING.mkdir(parents=True, exist_ok=True)
        self.temp = tempfile.TemporaryDirectory(dir=STAGING)
        self.directory = Path(self.temp.name)
        self.db_path = self.directory / "catalog.db"
        self.production_fixture = patch.object(
            catalog_db, "_production_evidence",
            return_value=(("production-fixture", "parameters", "code"), None), create=True)
        self.production_fixture.start()
        self.addCleanup(self.production_fixture.stop)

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

    def test_translation_table_carries_the_full_11_column_scheme(self) -> None:
        db = self.directory / "scheme.db"
        catalog_db.rebuild_catalog(db)
        conn = catalog_db.connect(db)
        try:
            columns = {row[1]: row[2] for row in conn.execute(
                "PRAGMA table_info(translation)")}
            for column, expected in (
                    ("tts_text", "TEXT"), ("estimated_hu_syllables", "INTEGER"),
                    ("required_syllables_per_second", "REAL"), ("timing_risk", "TEXT"),
                    ("suggested_shorter_hungarian", "TEXT"),
                    ("suggested_syllables_per_second", "REAL")):
                self.assertEqual(columns[column], expected)
            row = conn.execute(
                "SELECT tts_text, estimated_hu_syllables, timing_risk "
                "FROM translation WHERE line_id='compmode/cm_heavy_gamewon_01.mp3'"
            ).fetchone()
            self.assertEqual(row, ("[laughing] Ha ha ha!", 3, "UNMEASURABLE"))
            self.assertEqual(conn.execute(
                "SELECT count(*) FROM translation WHERE tts_text != ''"
            ).fetchone()[0], 11998)
            # Only the not-yet-migrated bot_worker rows stay empty (8 lines).
            empty = conn.execute(
                "SELECT l.speaker_slug, count(*) FROM translation t "
                "JOIN line l ON l.id = t.line_id WHERE t.tts_text = '' "
                "GROUP BY 1").fetchall()
            self.assertEqual(empty, [("bot_worker", 8)])
        finally:
            conn.close()

    def test_init_schema_migrates_pre_scheme_translation_table(self) -> None:
        db = self.directory / "legacy.db"
        conn = catalog_db.connect(db)
        try:
            catalog_db.init_schema(conn)
            # Simulate a pre-scheme catalog: drop the scheme columns.
            for column in ("tts_text", "estimated_hu_syllables",
                           "required_syllables_per_second", "timing_risk",
                           "suggested_shorter_hungarian",
                           "suggested_syllables_per_second"):
                conn.execute(f"ALTER TABLE translation DROP COLUMN {column}")
            conn.execute("PRAGMA foreign_keys=OFF")
            conn.execute("INSERT INTO translation VALUES "
                         "('p1', 'text', 'tags', 'hash')")
            conn.execute("PRAGMA foreign_keys=ON")
            catalog_db.init_schema(conn)
            columns = {row[1] for row in conn.execute(
                "PRAGMA table_info(translation)")}
            self.assertTrue({"tts_text", "estimated_hu_syllables",
                             "required_syllables_per_second", "timing_risk",
                             "suggested_shorter_hungarian",
                             "suggested_syllables_per_second"} <= columns)
            legacy = conn.execute(
                "SELECT tts_text, estimated_hu_syllables, timing_risk "
                "FROM translation WHERE line_id='p1'").fetchone()
            self.assertEqual(legacy, ("", 0, ""))
        finally:
            conn.close()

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
                if not entry["optional"] and entry["step"] not in (
                        "rvc_identity_retrain", "owner_identity_audition", "synthesize_dub", "qa_gate"):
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
            self.assertEqual(plan[-1]["status"], "BLOCKED")
            self.assertFalse(plan[-1]["togglable"])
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
            self.assertEqual(invalidated, ["train_rvc", "rvc_identity_retrain", "owner_identity_audition",
                                           "synthesize_dub", "qa_gate", "install_overlay"])
            remaining = {row[0] for row in conn.execute("SELECT step_name FROM step_run")}
            self.assertNotIn("train_rvc", remaining)
            self.assertNotIn("synthesize_dub", remaining)
        finally:
            conn.close()

    def test_identity_steps_are_declared_and_missing_dataset_blocks_them(self) -> None:
        conn = catalog_db.connect(self.db_path)
        try:
            catalog_db.init_schema(conn)
            with patch.object(catalog_db.reference_set, "PRODUCTION_SPEAKERS", ("scout",)):
                plan = catalog_db.derive_workflow_plan(
                    conn, dataset_root=self.directory / "missing", model_store=self.directory / "models",
                    audition_root=self.directory / "audition", signoff_path=self.directory / "signoffs.tsv")
            steps = {row["step"]: row for row in plan}
            self.assertLess(steps["rvc_identity_retrain"]["number"], steps["owner_identity_audition"]["number"])
            self.assertLess(steps["owner_identity_audition"]["number"], steps["synthesize_dub"]["number"])
            self.assertEqual(steps["rvc_identity_retrain"]["status"], "BLOCKED")
            self.assertIn("dataset", steps["rvc_identity_retrain"]["reason"])
            self.assertEqual(steps["owner_identity_audition"]["status"], "BLOCKED")
            self.assertFalse(steps["rvc_identity_retrain"]["togglable"])
            self.assertTrue(all(step.title and step.inputs for step in catalog_db.WORKFLOW_STEPS))
        finally:
            conn.close()

    def test_retrain_fingerprint_changes_with_dataset_and_promoted_identity(self) -> None:
        conn = catalog_db.connect(self.db_path)
        dataset = self.directory / "datasets/scout"
        dataset.mkdir(parents=True)
        (dataset / "clip.wav").write_bytes(b"one")
        model = self.directory / "models/scout"
        model.mkdir(parents=True)
        (model / "model.pth").write_bytes(b"model")
        model_hash = catalog_db.hashlib.sha256(b"model").hexdigest()
        record = {"dataset_hash": dataset_hash(dataset),
                  "training_identity": "a" * 64, "model_hash": model_hash,
                  "validation": {"passed": True, "model_hash": model_hash}}
        (model / "provenance.txt").write_text(json.dumps(record))
        try:
            catalog_db.init_schema(conn)
            def plan():
                with patch.object(catalog_db.reference_set, "PRODUCTION_SPEAKERS", ("scout",)):
                    return {row["step"]: row for row in catalog_db.derive_workflow_plan(
                        conn, dataset_root=dataset.parent, model_store=model.parent,
                        audition_root=self.directory / "audition", signoff_path=self.directory / "signoffs.tsv")}
            first = plan()
            self.assertEqual(first["rvc_identity_retrain"]["status"], "FORCED")
            self.assertEqual(first["owner_identity_audition"]["status"], "FORCED")
            (dataset / "clip.wav").write_bytes(b"two")
            second = plan()
            self.assertNotEqual(first["rvc_identity_retrain"]["input_hash"],
                                second["rvc_identity_retrain"]["input_hash"])
            self.assertIn("dataset", second["rvc_identity_retrain"]["reason"])
            (dataset / "clip.wav").write_bytes(b"one")
            record["training_identity"] = "b" * 64
            (model / "provenance.txt").write_text(json.dumps(record))
            third = plan()
            self.assertNotEqual(first["rvc_identity_retrain"]["input_hash"],
                                third["rvc_identity_retrain"]["input_hash"])
            (model / "model.pth").write_bytes(b"tampered")
            fourth = plan()
            # Readable evidence that is wrong makes the step mandatory, not
            # unevaluable: the mismatch is known, so FORCED (run it) is honest,
            # while BLOCKED is reserved for evidence that cannot be read at all.
            self.assertEqual(fourth["rvc_identity_retrain"]["status"], "FORCED")
            self.assertIn("bytes differ", fourth["rvc_identity_retrain"]["reason"])
        finally:
            conn.close()

    def test_audition_hashes_and_owner_signoff_bind_to_promoted_model(self) -> None:
        import csv
        import hashlib
        from qa.signoff import COLUMNS

        dataset = self.directory / "datasets/scout"
        dataset.mkdir(parents=True)
        (dataset / "clip.wav").write_bytes(b"one")
        model = self.directory / "models/scout"
        model.mkdir(parents=True)
        (model / "model.pth").write_bytes(b"model")
        digest = hashlib.sha256(b"model").hexdigest()
        (model / "provenance.txt").write_text(json.dumps({
            "dataset_hash": dataset_hash(dataset), "training_identity": "a" * 64,
            "model_hash": digest, "validation": {"passed": True, "model_hash": digest}}))
        audition = self.directory / "audition"
        audition.mkdir()
        (audition / "selection.json").write_text(json.dumps({"seed": 42, "speakers": {"scout": [{"line_id": "L1"}]}}))
        (audition / "gate-verdicts.json").write_text(json.dumps({"seed": 42, "model_sha256": {"scout": digest}}))
        (audition / "listen.html").write_text("<html>page</html>")
        with (audition / "audition.tsv").open("w", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=("speaker", "line_id", "model_sha256"), delimiter="\t")
            writer.writeheader()
            writer.writerow({"speaker": "scout", "line_id": "L1", "model_sha256": digest})
        signoffs = self.directory / "signoffs.tsv"
        conn = catalog_db.connect(self.db_path)
        try:
            catalog_db.init_schema(conn)
            def audition_status():
                with patch.object(catalog_db.reference_set, "PRODUCTION_SPEAKERS", ("scout",)):
                    return {row["step"]: row for row in catalog_db.derive_workflow_plan(
                        conn, dataset_root=dataset.parent, model_store=model.parent,
                        audition_root=audition, signoff_path=signoffs)}["owner_identity_audition"]
            self.assertEqual(audition_status()["status"], "ON")
            with signoffs.open("w", newline="") as stream:
                writer = csv.DictWriter(stream, fieldnames=COLUMNS, delimiter="\t")
                writer.writeheader()
                writer.writerow(dict(date="2026-10-27", speaker="scout", verdict="accept",
                                     basis="owner-ear", model_sha256=digest,
                                     page_sha256=hashlib.sha256((audition / "listen.html").read_bytes()).hexdigest(),
                                     seed="42", note=""))
            self.assertEqual(audition_status()["status"], "FORCED")
            conn.execute('INSERT INTO "run" VALUES (?, ?, ?, ?, ?)',
                         ("run-1", "game", "game-hash", "graph-hash", "passed"))
            with patch.object(catalog_db.reference_set, "PRODUCTION_SPEAKERS", ("scout",)):
                fresh = catalog_db.derive_workflow_plan(
                    conn, dataset_root=dataset.parent, model_store=model.parent,
                    audition_root=audition, signoff_path=signoffs)
            for row in fresh:
                if row["number"] <= next(item["number"] for item in fresh
                                         if item["step"] == "owner_identity_audition"):
                    conn.execute("INSERT INTO step_run VALUES (?, ?, ?, ?, ?, ?, ?)",
                                 ("run-1", row["step"], row["input_hash"],
                                  row["parameters_hash"], row["code_hash"], "out", "passed"))
            conn.commit()
            self.assertEqual(audition_status()["status"], "OFF")
            (audition / "gate-verdicts.json").write_text(json.dumps({"model_sha256": {"scout": "f" * 64}}))
            self.assertEqual(audition_status()["status"], "BLOCKED")
            (audition / "gate-verdicts.json").write_text("bad json")
            self.assertEqual(audition_status()["status"], "BLOCKED")
        finally:
            conn.close()

    def test_donor_speaker_uses_validated_donor_model_not_rejected_own_weights(self) -> None:
        dataset_root = self.directory / "datasets"
        for speaker in ("bot_worker", "scout"):
            dataset = dataset_root / speaker
            dataset.mkdir(parents=True)
            (dataset / "clip.wav").write_bytes(speaker.encode())
        model_root = self.directory / "models"
        scout = model_root / "scout"
        scout.mkdir(parents=True)
        (scout / "model.pth").write_bytes(b"scout")
        model_hash = catalog_db.hashlib.sha256(b"scout").hexdigest()
        (scout / "provenance.txt").write_text(json.dumps({
            "dataset_hash": dataset_hash(dataset_root / "scout"),
            "training_identity": "a" * 64, "model_hash": model_hash,
            "validation": {"passed": True, "model_hash": model_hash}}))
        conn = catalog_db.connect(self.db_path)
        try:
            catalog_db.init_schema(conn)
            with patch.object(catalog_db.reference_set, "PRODUCTION_SPEAKERS", ("bot_worker", "scout")):
                plan = {row["step"]: row for row in catalog_db.derive_workflow_plan(
                    conn, dataset_root=dataset_root, model_store=model_root,
                    audition_root=self.directory / "audition", signoff_path=self.directory / "signoffs.tsv")}
            self.assertEqual(plan["rvc_identity_retrain"]["status"], "FORCED")
            self.assertEqual(plan["owner_identity_audition"]["status"], "FORCED")
        finally:
            conn.close()

    def test_current_recipe_pending_blocks_synthesis_but_not_identity_review(self) -> None:
        self.production_fixture.stop()
        planner = patch("run.generate_dub.plan_speaker", return_value={
            "speaker": "scout", "rvc_ready": True, "production_ready": False,
            "production_blocked_reason": "SCOUT-0001: production recipe is pending",
            "pending_lines": [{"line_id": "SCOUT-0001", "line_hash": "a" * 64,
                               "recipe_hash": "b" * 64,
                               "production": {"recipe_state": "pending", "take_state": "unknown",
                                              "generation_permitted": False}}],
            "pending_review_lines": [],
        })
        conn = catalog_db.connect(self.db_path)
        try:
            catalog_db.init_schema(conn)
            with patch.object(catalog_db.reference_set, "PRODUCTION_SPEAKERS", ("scout",)), \
                    patch.object(catalog_db, "_identity_evidence", return_value=(
                        ("identity", "parameters", "code"), None, {"scout": "d" * 64}, {}, ("scout",))), \
                    patch.object(catalog_db, "_audition_evidence", return_value=("ON", "identity review pending")), planner as planner_mock:
                plan = {row["step"]: row for row in catalog_db.derive_workflow_plan(
                    conn, dataset_root=self.directory / "missing", model_store=self.directory / "models",
                    audition_root=self.directory / "audition", signoff_path=self.directory / "audition.tsv")}
            self.assertEqual(plan["owner_identity_audition"]["status"], "ON")
            self.assertEqual(plan["synthesize_dub"]["status"], "BLOCKED")
            self.assertIn("recipe is pending", plan["synthesize_dub"]["reason"])
            self.assertEqual(plan["qa_gate"]["status"], "BLOCKED")
            self.assertEqual(plan["install_overlay"]["status"], "BLOCKED")
        finally:
            conn.close()

    def test_current_recipe_rejection_overrides_matching_passed_ledger(self) -> None:
        self.production_fixture.stop()
        planner = patch("run.generate_dub.plan_speaker", return_value={
            "speaker": "scout", "rvc_ready": True, "production_ready": False,
            "production_blocked_reason": "SCOUT-0001: production recipe rejected",
            "pending_lines": [{"line_id": "SCOUT-0001", "line_hash": "a" * 64,
                               "recipe_hash": "b" * 64,
                               "production": {"recipe_state": "rejected", "take_state": "unknown",
                                              "generation_permitted": False}}],
            "pending_review_lines": [],
        })
        conn = catalog_db.connect(self.db_path)
        try:
            catalog_db.init_schema(conn)
            fingerprints = {step.name: ("i", "p", "c") for step in catalog_db.WORKFLOW_STEPS}
            conn.execute('INSERT INTO "run" VALUES (?, ?, ?, ?, ?)',
                         ("run-1", "game", "game-hash", "graph-hash", "passed"))
            for step in catalog_db.WORKFLOW_STEPS:
                conn.execute("INSERT INTO step_run VALUES (?, ?, ?, ?, ?, ?, ?)",
                             ("run-1", step.name, *fingerprints[step.name], "out", "passed"))
            conn.commit()
            with patch.object(catalog_db.reference_set, "PRODUCTION_SPEAKERS", ("scout",)), \
                    patch.object(catalog_db, "_identity_evidence", return_value=(
                        ("identity", "parameters", "code"), None, {"scout": "d" * 64}, {}, ("scout",))), \
                    patch.object(catalog_db, "_audition_evidence", return_value=("ON", "identity review pending")), planner as planner_mock:
                plan = {row["step"]: row for row in catalog_db.derive_workflow_plan(
                    conn, step_fingerprints=fingerprints, dataset_root=self.directory / "missing",
                    model_store=self.directory / "models", audition_root=self.directory / "audition",
                    signoff_path=self.directory / "audition.tsv")}
            self.assertEqual(plan["synthesize_dub"]["status"], "BLOCKED")
            self.assertIn("rejected", plan["synthesize_dub"]["reason"])
        finally:
            conn.close()

    def test_accepted_recipe_allows_hash_planning_and_recipe_changes_stale_it(self) -> None:
        self.production_fixture.stop()
        first_plan = {"speaker": "scout", "rvc_ready": True, "production_ready": True,
                      "production_blocked_reason": None,
                      "pending_lines": [{"line_id": "SCOUT-0001", "line_hash": "a" * 64,
                                         "recipe_hash": "b" * 64,
                                         "production": {"recipe_state": "accepted", "take_state": "pending",
                                                        "generation_permitted": True}}],
                      "pending_review_lines": []}
        changed_plan = {"speaker": "scout", "rvc_ready": True, "production_ready": True,
                        "production_blocked_reason": None,
                        "pending_lines": [{"line_id": "SCOUT-0001", "line_hash": "c" * 64,
                                           "recipe_hash": "c" * 64,
                                           "production": {"recipe_state": "accepted", "take_state": "pending",
                                                          "generation_permitted": True}}],
                        "pending_review_lines": []}
        with patch("run.generate_dub.plan_speaker", side_effect=[first_plan, changed_plan]), \
                patch.object(catalog_db.reference_set, "PRODUCTION_SPEAKERS", ("scout",)):
            first_fp, first_problem = catalog_db._production_evidence(
                self.directory / "models", signoff_record=self.directory / "signoff.tsv")
            changed_fp, changed_problem = catalog_db._production_evidence(
                self.directory / "models", signoff_record=self.directory / "signoff.tsv")
        self.assertIsNone(first_problem)
        self.assertIsNone(changed_problem)
        self.assertNotEqual(first_fp[0], changed_fp[0])

        planner = patch("run.generate_dub.plan_speaker", side_effect=[first_plan, changed_plan])
        conn = catalog_db.connect(self.db_path)
        try:
            catalog_db.init_schema(conn)
            fingerprints = {step.name: ("i", "p", "c") for step in catalog_db.WORKFLOW_STEPS}
            with patch.object(catalog_db.reference_set, "PRODUCTION_SPEAKERS", ("scout",)), \
                    patch.object(catalog_db, "_identity_evidence", return_value=(
                        ("identity", "parameters", "code"), None, {"scout": "d" * 64}, {}, ("scout",))), \
                    patch.object(catalog_db, "_audition_evidence", return_value=("ON", "identity review pending")), planner:
                first = {row["step"]: row for row in catalog_db.derive_workflow_plan(
                    conn, step_fingerprints=fingerprints, dataset_root=self.directory / "missing",
                    model_store=self.directory / "models", audition_root=self.directory / "audition",
                    signoff_path=self.directory / "audition.tsv")}
                self.assertEqual(first["synthesize_dub"]["status"], "FORCED")
                changed = {row["step"]: row for row in catalog_db.derive_workflow_plan(
                    conn, step_fingerprints=fingerprints, dataset_root=self.directory / "missing",
                    model_store=self.directory / "models", audition_root=self.directory / "audition",
                    signoff_path=self.directory / "audition.tsv")}
                self.assertNotEqual(first["synthesize_dub"]["input_hash"], "i")
                self.assertNotEqual(first["synthesize_dub"]["input_hash"],
                                    changed["synthesize_dub"]["input_hash"])
                self.assertEqual(changed["synthesize_dub"]["status"], "FORCED")
        finally:
            conn.close()

    def test_unready_model_and_diagnostic_preview_cannot_open_synthesis(self) -> None:
        self.production_fixture.stop()
        planner = patch("run.generate_dub.plan_speaker", return_value={
            "speaker": "scout", "rvc_ready": False, "production_ready": False,
            "blocked_reason": "missing current model validation", "production_blocked_reason": None,
            "pending_lines": [], "pending_review_lines": [],
        })
        conn = catalog_db.connect(self.db_path)
        try:
            catalog_db.init_schema(conn)
            with patch.object(catalog_db.reference_set, "PRODUCTION_SPEAKERS", ("scout",)), \
                    patch.object(catalog_db, "_identity_evidence", return_value=(
                        ("identity", "parameters", "code"), None, {"scout": "d" * 64}, {}, ("scout",))), \
                    patch.object(catalog_db, "_audition_evidence", return_value=("OFF", "owner accepted current page")), \
                    planner as planner_mock:
                plan = {row["step"]: row for row in catalog_db.derive_workflow_plan(
                    conn, dataset_root=self.directory / "missing", model_store=self.directory / "models",
                    audition_root=self.directory / "audition", signoff_path=self.directory / "audition.tsv")}
            self.assertEqual(plan["owner_identity_audition"]["status"], "FORCED")
            self.assertEqual(plan["synthesize_dub"]["status"], "BLOCKED")
            self.assertIn("missing current model validation", plan["synthesize_dub"]["reason"])
            self.assertFalse(planner_mock.call_args.kwargs["explicit_preview"])
            self.assertTrue(planner_mock.call_args.kwargs["require_rvc"])
        finally:
            conn.close()

    def test_pending_existing_take_blocks_without_relabeling_as_generation_permission(self) -> None:
        self.production_fixture.stop()
        planner = patch("run.generate_dub.plan_speaker", return_value={
            "speaker": "scout", "rvc_ready": True, "production_ready": False,
            "production_blocked_reason": "existing take is pending production acceptance",
            "pending_lines": [],
            "pending_review_lines": [{"line_id": "SCOUT-0001", "line_hash": "a" * 64,
                                      "recipe_hash": "b" * 64,
                                      "production": {"recipe_state": "accepted", "take_state": "pending",
                                                     "generation_permitted": True}}],
        })
        conn = catalog_db.connect(self.db_path)
        try:
            catalog_db.init_schema(conn)
            with patch.object(catalog_db.reference_set, "PRODUCTION_SPEAKERS", ("scout",)), planner:
                plan = {row["step"]: row for row in catalog_db.derive_workflow_plan(
                    conn, dataset_root=self.directory / "missing", model_store=self.directory / "models",
                    audition_root=self.directory / "audition", signoff_path=self.directory / "audition.tsv")}
            self.assertEqual(plan["synthesize_dub"]["status"], "BLOCKED")
            self.assertIn("pending production acceptance", plan["synthesize_dub"]["reason"])
        finally:
            conn.close()

    def test_production_record_and_injected_store_refresh_once_and_reach_planner(self) -> None:
        self.production_fixture.stop()

        class Store:
            instances = []

            def __init__(self, path):
                self.path = path
                self.refreshes = 0
                self.instances.append(self)
                self.refresh()

            def refresh(self):
                self.refreshes += 1

        store = Store(self.directory / "injected.tsv")
        record_path = self.directory / "production.tsv"
        seen = []
        result = {"speaker": "scout", "rvc_ready": True, "production_ready": True,
                  "pending_lines": [], "pending_review_lines": []}

        def plan_speaker(speaker, **kwargs):
            seen.append(kwargs)
            return result

        conn = catalog_db.connect(self.db_path)
        try:
            catalog_db.init_schema(conn)
            with patch.object(catalog_db.reference_set, "PRODUCTION_SPEAKERS", ("scout",)), \
                    patch("qa.signoff.ProductionDecisionStore", Store), \
                    patch("run.generate_dub.plan_speaker", side_effect=plan_speaker):
                catalog_db.derive_workflow_plan(
                    conn, dataset_root=self.directory / "missing", model_store=self.directory / "models",
                    audition_root=self.directory / "audition", signoff_path=self.directory / "audition.tsv",
                    production_record=record_path)
                created = Store.instances[-1]
                self.assertEqual(created.path, record_path)
                self.assertEqual(created.refreshes, 1)
                self.assertIs(seen[0]["production_store"], created)

                seen.clear()
                injected = Store(self.directory / "separate.tsv")
                injected.refreshes = 0
                catalog_db.derive_workflow_plan(
                    conn, dataset_root=self.directory / "missing", model_store=self.directory / "models",
                    audition_root=self.directory / "audition", signoff_path=self.directory / "audition.tsv",
                    production_store=injected)
                self.assertEqual(injected.refreshes, 1)
                self.assertIs(seen[0]["production_store"], injected)
        finally:
            conn.close()


if __name__ == "__main__":
    unittest.main()
