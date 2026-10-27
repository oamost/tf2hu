"""Frozen owner-evidence selection and diagnostic subset regression tests."""

import csv
import hashlib
import io
import json
from pathlib import Path
import tempfile
import unittest
from contextlib import redirect_stdout

from qa.diagnostic_selection import (OWNER_REVIEW, OWNER_REVIEW_SHA256,
                                     STAGE_ANCHORS, frozen_selection, main)


class FrozenSelectionTests(unittest.TestCase):
    def test_exact_feedback_and_all_positive_controls_are_preserved(self):
        doc = frozen_selection()
        with OWNER_REVIEW.open(encoding="utf-8", newline="") as stream:
            source = list(csv.DictReader(stream, delimiter="\t"))
        self.assertEqual(doc["feedback_sha256"], hashlib.sha256(OWNER_REVIEW.read_bytes()).hexdigest())
        self.assertEqual(doc["feedback_sha256"], OWNER_REVIEW_SHA256)
        self.assertEqual(doc["judgments"], source)
        self.assertEqual(doc["counts"], dict(judged=176, ok=34, bad=142, unjudged=2, selected=178))
        self.assertEqual(set(doc["positive_controls"]), {row["id"] for row in source if row["verdict"] == "ok"})

    def test_missing_and_conflicting_owner_judgments_are_not_inferred(self):
        doc = frozen_selection()
        self.assertEqual([r["id"] for r in doc["unjudged"]], ["medic:MEDIC-0110", "pyro:PYRO-0251"])
        self.assertTrue(all(row["verdict"] is None and row["audio_sha256"] is None for row in doc["unjudged"]))
        self.assertEqual(doc["conflicts"][0]["id"], "spy:SPY-0571")
        self.assertEqual(doc["conflicts"][0]["owner_verdict"], "bad")
        self.assertEqual(doc["conflicts"][0]["owner_note"], "perfect")

    def test_stage_subset_is_small_distinct_bound_and_has_positive_controls(self):
        doc = frozen_selection()
        stage = doc["stage_anchors"]
        self.assertLessEqual(len(stage), 12)
        self.assertEqual({r["id"] for r in stage}, {i for i, _ in STAGE_ANCHORS})
        self.assertGreaterEqual(sum(r["verdict"] == "ok" for r in stage), 2)
        indexed = {r["id"]: r for r in doc["judgments"]}
        for anchor in stage:
            old = indexed[anchor["id"]]
            for key in ("verdict", "model_sha256", "audio_sha256", "english_audio_sha256"):
                self.assertEqual(anchor[key], old[key])

    def test_mutated_feedback_refused_instead_of_rebinding(self):
        with tempfile.TemporaryDirectory() as tmp:
            bad = Path(tmp) / "feedback.tsv"
            bad.write_bytes(OWNER_REVIEW.read_bytes() + b"\n")
            with self.assertRaisesRegex(ValueError, "SHA-256 mismatch"):
                frozen_selection(bad)

    def test_json_serialization_and_cli_do_not_write_or_approve(self):
        original = OWNER_REVIEW.read_bytes()
        before = frozen_selection()
        with io.StringIO() as output, redirect_stdout(output):
            self.assertEqual(main(["--json"]), 0)
            parsed = json.loads(output.getvalue())
        self.assertEqual(parsed, before)
        self.assertEqual(OWNER_REVIEW.read_bytes(), original)


if __name__ == "__main__":
    unittest.main()
