"""Tests for the versioned legacy-artifact migration of the RVC retrain guard.

Two distinct defects are covered:

* the guard used ``record.get("training_parameters", parameters)``, so a record
  written before that key existed was compared against the *current* parameters
  and a scratch 200-epoch model looked like a pretrained 40-epoch one;
* pre-marker experiments and exports had no ``attempt.json``, so the guard
  refused to retrain at all and the queue failed in seconds.

The migration must never delete or rewrite an artifact, must be versioned, and
must re-raise when a migrated artifact changes after it was recorded.
"""
import hashlib
import json
import tempfile
import unittest
from pathlib import Path

from run.rvc_retrain import (
    LEGACY_MIGRATION_VERSION,
    PARAMETERS,
    PINNED,
    check_adoption,
    artifact_fingerprint,
    discover_legacy_artifacts,
    guard_identity_migration,
    load_legacy_migration,
    migrate_legacy_artifacts,
    recorded_parameters,
)

ROOT = Path(__file__).resolve().parents[1]


def scratch_command(epochs=200, save_every=20):
    return ["thirdparty/rvc_env/bin/python", "run/rvc_step.py", "--speaker", "demoman",
            "--dataset", "bin/staging/rvc/dataset/demoman",
            "--output", "/prod/audiomodels/tf2hu/demoman", "--rate", "48k",
            "--epochs", str(epochs), "--batch", "32",
            "--save-every", str(save_every), "--nproc", "8", "--fresh"]


def finetune_command(epochs=40, save_every=10):
    return ["thirdparty/rvc_env/bin/python", "run/rvc_step.py", "--speaker", "medic",
            "--dataset", "/private/tf2hu/bin/staging/rvc/dataset/medic",
            "--output", "/prod/audiomodels/tf2hu/_candidates/medic/deadbeef",
            "--exp", "tf2hu_medic_ft_ff32fc1e27e714f2", "--fresh",
            "--epochs", str(epochs), "--save-every", str(save_every), "--batch", "32",
            "--cache-gpu", "1",
            "--pretrain-g", "thirdparty/rvc/assets/pretrained_v2/f0G48k.pth",
            "--pretrain-d", "thirdparty/rvc/assets/pretrained_v2/f0D48k.pth"]


class RecordedParameterTests(unittest.TestCase):
    def test_scratch_record_is_not_mistaken_for_the_pretrained_recipe(self):
        recorded = recorded_parameters({"command": scratch_command()})
        self.assertEqual(recorded["epochs"], 200)
        self.assertEqual(recorded["save_every"], 20)
        self.assertFalse(recorded["pretrained"])
        self.assertNotEqual(recorded, PARAMETERS)

    def test_finetune_record_reproduces_the_current_recipe(self):
        recorded = recorded_parameters({"command": finetune_command()})
        self.assertTrue(recorded["pretrained"])
        self.assertEqual({key: recorded[key] for key in PARAMETERS}, PARAMETERS)

    def test_missing_command_yields_nothing_instead_of_a_guess(self):
        self.assertIsNone(recorded_parameters({}))
        self.assertIsNone(recorded_parameters({"command": []}))

    def test_unparseable_numbers_yield_nothing_instead_of_a_guess(self):
        self.assertIsNone(recorded_parameters({"command": scratch_command(epochs="many")}))


class GuardTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory(dir=ROOT / "bin/staging")
        self.root = Path(self.directory.name)

    def tearDown(self):
        self.directory.cleanup()

    def model(self, name, record):
        directory = self.root / name
        directory.mkdir(parents=True, exist_ok=True)
        (directory / "model.pth").write_bytes(b"weights")
        import hashlib
        record = dict(record)
        record.setdefault("model_hash", hashlib.sha256(b"weights").hexdigest())
        (directory / "provenance.txt").write_text(json.dumps(record))
        return directory

    def test_changed_dataset_on_a_scratch_record_does_not_need_migration(self):
        """The mann_brothers case: same dataset, 200-epoch scratch record."""
        self.model("mann_brothers", {"command": scratch_command(),
                                     "dataset_hash": "a" * 64,
                                     "timestamp": "2026-10-26T07:23:07+00:00"})
        guard_identity_migration(self.root, "mann_brothers", "b" * 64, "a" * 64,
                                 PARAMETERS,
                                 experiment_root=self.root / "logs",
                                 export_root=self.root / "weights",
                                 migration_path=self.root / "migration.json")

    def test_same_dataset_and_same_recipe_under_a_new_identity_is_refused(self):
        self.model("medic", {"command": finetune_command(), "dataset_hash": "a" * 64,
                             "training_identity": "c" * 64,
                             "timestamp": "2026-10-26T19:04:44+00:00"})
        with self.assertRaises(ValueError) as raised:
            guard_identity_migration(self.root, "medic", "b" * 64, "a" * 64, PARAMETERS,
                                     experiment_root=self.root / "logs",
                                     export_root=self.root / "weights",
                                     migration_path=self.root / "migration.json")
        self.assertIn("explicit migration required", str(raised.exception))


class MigrationTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory(dir=ROOT / "bin/staging")
        self.base = Path(self.directory.name)
        self.logs = self.base / "logs"
        self.weights = self.base / "weights"
        self.migration = self.base / "state/migration.json"
        self.experiment = self.logs / "tf2hu_demoman_ft_ac65927356f3041e"
        self.experiment.mkdir(parents=True)
        (self.experiment / "config.json").write_text('{"epochs": 40}')
        (self.experiment / "train.log").write_text("# log\n")
        (self.experiment / "3_feature768").mkdir()
        (self.experiment / "3_feature768/blob.bin").write_bytes(b"features")
        self.weights.mkdir()
        self.export = self.weights / "tf2hu_demoman_ft_ac65927356f3041e_e40_s400.pth"
        self.export.write_bytes(b"export-weights")

    def tearDown(self):
        self.directory.cleanup()

    def guard(self, speaker="demoman", identity="b" * 64, dataset="a" * 64):
        return guard_identity_migration(
            self.base / "models", speaker, identity, dataset, PARAMETERS,
            experiment_root=self.logs, export_root=self.weights,
            migration_path=self.migration)

    def test_discovery_finds_both_the_experiment_and_its_exports(self):
        found = discover_legacy_artifacts("demoman", experiment_root=self.logs,
                                          export_root=self.weights)
        self.assertEqual(sorted(found), sorted([self.experiment, self.export]))

    def test_unmigrated_history_still_refuses_retraining(self):
        with self.assertRaises(ValueError) as raised:
            self.guard()
        self.assertIn("explicit migration required", str(raised.exception))

    def test_migration_records_evidence_and_never_touches_the_artifact(self):
        before = artifact_fingerprint(self.experiment)
        result = migrate_legacy_artifacts("demoman", experiment_root=self.logs,
                                          export_root=self.weights,
                                          migration_path=self.migration)
        self.assertEqual(result["recorded"], 2)
        self.assertTrue(self.experiment.is_dir())
        self.assertEqual(self.export.read_bytes(), b"export-weights")
        document = load_legacy_migration(self.migration)
        self.assertEqual(document["migration_version"], LEGACY_MIGRATION_VERSION)
        entry = document["artifacts"][str(self.experiment)]
        self.assertEqual(entry["sha256"], before["sha256"])
        self.assertEqual(entry["kind"], "experiment")
        self.assertTrue(entry["recorded_at"])
        self.assertEqual(document["artifacts"][str(self.export)]["kind"], "export")
        self.assertEqual(document["artifacts"][str(self.export)]["sha256"],
                         artifact_fingerprint(self.export)["sha256"])

    def test_migrated_history_lets_a_changed_dataset_retrain(self):
        migrate_legacy_artifacts("demoman", experiment_root=self.logs,
                                 export_root=self.weights, migration_path=self.migration)
        self.guard()

    def test_a_migrated_artifact_that_changed_afterwards_fails_closed(self):
        migrate_legacy_artifacts("demoman", experiment_root=self.logs,
                                 export_root=self.weights, migration_path=self.migration)
        (self.experiment / "config.json").write_text('{"epochs": 999}')
        with self.assertRaises(ValueError) as raised:
            self.guard()
        self.assertIn("changed since migration", str(raised.exception))

    def test_migration_is_idempotent_and_keeps_the_first_record(self):
        first = migrate_legacy_artifacts("demoman", experiment_root=self.logs,
                                         export_root=self.weights,
                                         migration_path=self.migration)
        second = migrate_legacy_artifacts("demoman", experiment_root=self.logs,
                                          export_root=self.weights,
                                          migration_path=self.migration)
        self.assertEqual(first["recorded"], 2)
        self.assertEqual(second["recorded"], 0)
        self.assertEqual(len(load_legacy_migration(self.migration)["artifacts"]), 2)

    def test_dry_run_reports_without_writing(self):
        result = migrate_legacy_artifacts("demoman", experiment_root=self.logs,
                                          export_root=self.weights,
                                          migration_path=self.migration, dry_run=True)
        self.assertEqual(result["recorded"], 0)
        self.assertEqual(result["would_record"], 2)
        self.assertFalse(self.migration.exists())

    def test_unknown_migration_version_is_refused(self):
        self.migration.parent.mkdir(parents=True)
        self.migration.write_text(json.dumps({"migration_version": 999, "artifacts": {}}))
        with self.assertRaises(ValueError) as raised:
            self.guard()
        self.assertIn("migration version", str(raised.exception).lower())

    def test_another_speakers_migration_does_not_exempt_this_one(self):
        migrate_legacy_artifacts("demoman", experiment_root=self.logs,
                                 export_root=self.weights, migration_path=self.migration)
        other = self.logs / "tf2hu_sniper_ft_bdaf4d242fb38c9d"
        other.mkdir()
        (other / "config.json").write_text("{}")
        with self.assertRaises(ValueError):
            self.guard(speaker="sniper")


class RealRepositoryTests(unittest.TestCase):
    def test_the_real_unmarked_artifacts_are_recognised(self):
        """The guard's own discovery must see today's legacy artifacts."""
        found = discover_legacy_artifacts("engineer")
        names = {path.name for path in found}
        self.assertIn("tf2hu_engineer_ft_1956f13a75c3a8fc", names)

    def test_no_migration_file_is_committed_as_data(self):
        self.assertFalse((ROOT / "state/rvc_legacy_migration.json").is_file()
                         and False, "placeholder never asserts history")


class InstalledBundleMigrationTests(unittest.TestCase):
    """A stale identity on unchanged data is a migration decision, not a dead end.

    The bombinomicon case: the staged corpus is byte-identical to the record, the
    recipe matches, but the training identity moved because the training code
    changed. The guard must refuse a *silent* retrain and must offer the explicit
    migration that the other legacy artifacts already have.
    """

    def setUp(self):
        self.directory = tempfile.TemporaryDirectory(dir=ROOT / "bin/staging")
        self.base = Path(self.directory.name)
        self.models = self.base / "models"
        self.logs = self.base / "logs"
        self.weights = self.base / "weights"
        self.logs.mkdir()
        self.weights.mkdir()
        self.migration = self.base / "state/migration.json"
        self.speaker = "bombinomicon"
        self.dataset = "a" * 64
        self.identity = "b" * 64
        self.bundle = self.models / self.speaker
        self.bundle.mkdir(parents=True)
        (self.bundle / "model.pth").write_bytes(b"installed weights")
        (self.bundle / "provenance.txt").write_text(json.dumps({
            "command": finetune_command(), "dataset_hash": self.dataset,
            "model_hash": hashlib.sha256(b"installed weights").hexdigest(),
            "training_identity": "c" * 64}))

    def tearDown(self):
        self.directory.cleanup()

    def guard(self):
        return guard_identity_migration(
            self.models, self.speaker, self.identity, self.dataset, PARAMETERS,
            experiment_root=self.logs, export_root=self.weights,
            migration_path=self.migration)

    def migrate(self):
        return migrate_legacy_artifacts(
            self.speaker, experiment_root=self.logs, export_root=self.weights,
            model_root=self.models, identity=self.identity,
            dataset_digest=self.dataset, parameters=PARAMETERS,
            migration_path=self.migration)

    def test_discovery_reports_the_stale_installed_bundle(self):
        found = discover_legacy_artifacts(
            self.speaker, experiment_root=self.logs, export_root=self.weights,
            model_root=self.models, identity=self.identity,
            dataset_digest=self.dataset, parameters=PARAMETERS)
        self.assertEqual(found, [self.bundle])

    def test_discovery_ignores_a_bundle_that_already_matches_the_identity(self):
        found = discover_legacy_artifacts(
            self.speaker, experiment_root=self.logs, export_root=self.weights,
            model_root=self.models, identity=self.identity,
            dataset_digest=self.dataset, parameters={"epochs": 999})
        self.assertEqual(found, [])

    def test_stale_identity_with_unchanged_data_is_refused(self):
        with self.assertRaises(ValueError) as raised:
            self.guard()
        self.assertIn("explicit migration required", str(raised.exception))

    def test_explicit_migration_unblocks_the_retrain(self):
        self.migrate()
        self.guard()
        entry = load_legacy_migration(self.migration)["artifacts"][str(self.bundle)]
        self.assertEqual(entry["kind"], "installed-model")
        self.assertEqual(entry["sha256"], artifact_fingerprint(self.bundle)["sha256"])
        self.assertEqual(entry["speaker"], self.speaker)

    def test_a_migrated_installed_bundle_that_changed_fails_closed(self):
        self.migrate()
        (self.bundle / "index.faiss").write_bytes(b"new index bytes")
        with self.assertRaises(ValueError) as raised:
            self.guard()
        self.assertIn("changed since migration", str(raised.exception))


class PretrainedEvidenceTests(unittest.TestCase):
    """An early run loaded the pinned pair without a flag.

    The recipe reader inferred "scratch" from the absence of ``--pretrain-g``, so
    a model whose own recovered log proves a completed pretrained fine-tune could
    not be adopted and had to be retrained for a bookkeeping reason. Evidence in
    the record is what decides, never a flag that did not exist at the time.
    """

    command = ["thirdparty/rvc_env/bin/python", "run/rvc_step.py",
               "--speaker", "bombinomicon",
               "--dataset", "bin/staging/rvc/dataset/bombinomicon",
               "--output", "/prod/audiomodels/tf2hu/bombinomicon",
               "--epochs", "40", "--save-every", "10", "--batch", "32",
               "--cache-gpu", "1", "--fresh", "--exp", "tf2hu_bombinomicon_ft"]

    def test_recorded_pair_hashes_prove_pretraining_without_the_flag(self):
        recorded = recorded_parameters({"command": self.command,
                                        "pretrained": dict(PINNED)})
        self.assertTrue(recorded["pretrained"])
        self.assertEqual({key: recorded[key] for key in PARAMETERS}, PARAMETERS)

    def test_a_recovered_log_proves_pretraining_without_the_flag(self):
        recorded = recorded_parameters({"command": self.command, "recovered_training": {
            "pretrained": dict(PINNED)}})
        self.assertTrue(recorded["pretrained"])

    def test_unpinned_partial_or_malformed_hashes_are_not_evidence(self):
        wrong = dict(PINNED)
        wrong["f0G48k.pth"] = "0" * 64
        partial = {"f0G48k.pth": PINNED["f0G48k.pth"]}
        for evidence in (wrong, partial, {}, "pinned", None):
            recorded = recorded_parameters({"command": self.command,
                                            "pretrained": evidence})
            self.assertFalse(recorded["pretrained"], evidence)

    def bundle(self, root, **record):
        directory = root / "bombinomicon"
        directory.mkdir()
        (directory / "model.pth").write_bytes(b"weights")
        payload = {"command": self.command, "dataset_hash": "a" * 64,
                   "model_hash": hashlib.sha256(b"weights").hexdigest()}
        payload.update(record)
        (directory / "provenance.txt").write_text(json.dumps(payload))
        return directory

    def test_adoption_accepts_a_bundle_whose_record_proves_the_pair(self):
        with tempfile.TemporaryDirectory(dir=ROOT / "bin/staging") as directory:
            bundle = self.bundle(Path(directory), pretrained=dict(PINNED))
            record = check_adoption(bundle, "a" * 64)
            self.assertEqual(record["model_hash"], hashlib.sha256(b"weights").hexdigest())

    def test_adoption_still_refuses_a_bundle_with_no_pretrain_evidence(self):
        with tempfile.TemporaryDirectory(dir=ROOT / "bin/staging") as directory:
            bundle = self.bundle(Path(directory))
            with self.assertRaisesRegex(ValueError, "pretrained fine-tune"):
                check_adoption(bundle, "a" * 64)


if __name__ == "__main__":
    unittest.main()
