"""Promote a checked candidate on the owner's ear alone, never as a measured PASS.

Pyro cannot be gated by any of our instruments (T6.41: textless mumble), so the
only honest acceptance is the owner's judgement. That judgement is already
stored, hash-bound, in the git-tracked sign-off record; this module lets it
replace the installed voice without inventing a gate verdict it never earned.
"""
import contextlib
import hashlib
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest import mock

from qa.signoff import COLUMNS
from run.rvc_promote import main, promote_ear_accepted


TMP = Path(__file__).resolve().parents[1] / "thirdparty/tmp"
IDENTITY = "a" * 64


def candidate_bundle(store, speaker="pyro", identity=IDENTITY, data=b"candidate voice"):
    directory = store / "_candidates" / speaker / identity
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "model.pth").write_bytes(data)
    digest = hashlib.sha256(data).hexdigest()
    (directory / "provenance.txt").write_text(json.dumps({
        "model_hash": digest,
        "dataset_hash": "d" * 64,
        "training_identity": identity,
        "command": ["train", "--pretrain-g", "f0G48k.pth"],
    }), encoding="utf-8")
    return directory, digest


def installed_bundle(store, speaker="pyro", data=b"installed voice"):
    directory = store / speaker
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "model.pth").write_bytes(data)
    (directory / "provenance.txt").write_text(json.dumps({
        "model_hash": hashlib.sha256(data).hexdigest(),
        "dataset_hash": "e" * 64,
    }), encoding="utf-8")
    return directory


def signoff(record, speaker, digest, *, verdict="accept", basis="owner-ear",
            date="2026-10-27"):
    text = record.read_text(encoding="utf-8") if record.exists() else "\t".join(COLUMNS) + "\n"
    row = "\t".join([date, speaker, verdict, basis, digest, "0" * 64, "42", ""])
    record.write_text(text + row + "\n", encoding="utf-8")


class EarPromotionTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(dir=TMP)
        self.addCleanup(self.temp.cleanup)
        self.store = Path(self.temp.name) / "models"
        self.store.mkdir()
        self.record = Path(self.temp.name) / "signoff.tsv"

    def test_refuses_without_any_owner_judgement(self):
        candidate, _ = candidate_bundle(self.store)
        with self.assertRaisesRegex(ValueError, "no owner-ear acceptance"):
            promote_ear_accepted("pyro", candidate, model_store=self.store,
                                 record=self.record)
        self.assertTrue((candidate / "model.pth").is_file())

    def test_refuses_a_judgement_bound_to_other_bytes(self):
        candidate, _ = candidate_bundle(self.store)
        signoff(self.record, "pyro", "b" * 64)
        with self.assertRaisesRegex(ValueError, "no owner-ear acceptance"):
            promote_ear_accepted("pyro", candidate, model_store=self.store,
                                 record=self.record)

    def test_refuses_a_rejected_judgement(self):
        candidate, digest = candidate_bundle(self.store)
        signoff(self.record, "pyro", digest, verdict="reject")
        with self.assertRaisesRegex(ValueError, "no owner-ear acceptance"):
            promote_ear_accepted("pyro", candidate, model_store=self.store,
                                 record=self.record)

    def test_refuses_a_bundle_outside_the_candidate_area(self):
        outside = Path(self.temp.name) / "elsewhere"
        outside.mkdir()
        (outside / "model.pth").write_bytes(b"x")
        (outside / "provenance.txt").write_text(json.dumps({
            "model_hash": hashlib.sha256(b"x").hexdigest(), "dataset_hash": "d" * 64}),
            encoding="utf-8")
        signoff(self.record, "pyro", hashlib.sha256(b"x").hexdigest())
        with self.assertRaisesRegex(ValueError, "checked candidate"):
            promote_ear_accepted("pyro", outside, model_store=self.store,
                                 record=self.record)

    def test_refuses_a_bundle_whose_record_does_not_match_its_bytes(self):
        candidate, _ = candidate_bundle(self.store)
        (candidate / "model.pth").write_bytes(b"different bytes")
        signoff(self.record, "pyro", hashlib.sha256(b"candidate voice").hexdigest())
        with self.assertRaisesRegex(ValueError, "candidate"):
            promote_ear_accepted("pyro", candidate, model_store=self.store,
                                 record=self.record)

    def test_accepted_candidate_replaces_the_installed_voice(self):
        installed_bundle(self.store)
        candidate, digest = candidate_bundle(self.store)
        signoff(self.record, "pyro", digest)
        result = promote_ear_accepted("pyro", candidate, model_store=self.store,
                                      record=self.record)
        self.assertEqual(result["model_sha256"], digest)
        self.assertEqual(result["basis"], "owner-ear")
        active = self.store / "pyro"
        self.assertEqual(hashlib.sha256((active / "model.pth").read_bytes()).hexdigest(), digest)
        self.assertFalse(candidate.exists(), "the candidate must move, not be copied twice")
        record = json.loads((active / "provenance.txt").read_text(encoding="utf-8"))
        self.assertEqual(record["owner_ear"]["basis"], "owner-ear")
        self.assertEqual(record["owner_ear"]["model_sha256"], digest)
        # The acceptance is not a measurement: nothing may claim a gate PASS.
        self.assertNotEqual((record.get("validation") or {}).get("passed"), True)
        self.assertEqual(record["dataset_hash"], "d" * 64)

    def test_second_promotion_of_the_same_bytes_is_refused(self):
        installed_bundle(self.store)
        candidate, digest = candidate_bundle(self.store)
        signoff(self.record, "pyro", digest)
        promote_ear_accepted("pyro", candidate, model_store=self.store, record=self.record)
        again = self.store / "_candidates" / "pyro" / ("f" * 64)
        again.mkdir(parents=True)
        (again / "model.pth").write_bytes(b"candidate voice")
        (again / "provenance.txt").write_text(json.dumps({
            "model_hash": digest, "dataset_hash": "d" * 64}), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "already installed"):
            promote_ear_accepted("pyro", again, model_store=self.store, record=self.record)

    def test_cli_dry_run_reports_and_changes_nothing(self):
        candidate, digest = candidate_bundle(self.store)
        signoff(self.record, "pyro", digest)
        with mock.patch("run.rvc_promote.DEFAULT_MODEL_STORE", self.store):
            stream = io.StringIO()
            with contextlib.redirect_stdout(stream):
                code = main(["--speaker", "pyro", "--candidate", str(candidate),
                             "--model-store", str(self.store), "--record", str(self.record),
                             "--dry-run"])
        self.assertEqual(code, 0)
        self.assertIn(digest, stream.getvalue())
        self.assertTrue(candidate.exists())

    def test_cli_refuses_and_exits_nonzero_without_acceptance(self):
        candidate, _ = candidate_bundle(self.store)
        stream = io.StringIO()
        with contextlib.redirect_stdout(stream):
            code = main(["--speaker", "pyro", "--candidate", str(candidate),
                         "--model-store", str(self.store), "--record", str(self.record)])
        self.assertEqual(code, 2)
        self.assertIn("no owner-ear acceptance", stream.getvalue())


if __name__ == "__main__":
    unittest.main()
