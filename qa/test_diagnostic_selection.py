"""Frozen owner-evidence selection and diagnostic classification regression tests."""

import csv
import hashlib
import io
import json
from pathlib import Path
import tempfile
import unittest
from contextlib import redirect_stdout

from qa.diagnostic_selection import (ANNOTATIONS, CLASSIFICATION_VERSION,
                                     DEFECT_TAXONOMY, OWNER_REVIEW,
                                     OWNER_REVIEW_SHA256, POSITIVE_ASPECTS,
                                     STAGE_ANCHORS, classify_judgments,
                                     evidence_span, frozen_selection, main)


def _source_rows():
    with OWNER_REVIEW.open(encoding="utf-8", newline="") as stream:
        return list(csv.DictReader(stream, delimiter="\t"))


class FrozenSelectionTests(unittest.TestCase):
    def test_exact_feedback_and_all_positive_controls_are_preserved(self):
        doc = frozen_selection()
        source = _source_rows()
        self.assertEqual(doc["feedback_sha256"], hashlib.sha256(OWNER_REVIEW.read_bytes()).hexdigest())
        self.assertEqual(doc["feedback_sha256"], OWNER_REVIEW_SHA256)
        self.assertEqual(doc["judgments"], source)
        self.assertEqual(doc["counts"], dict(judged=176, ok=34, bad=142, unjudged=2, selected=178))
        self.assertEqual(set(doc["positive_controls"]), {row["id"] for row in source if row["verdict"] == "ok"})
        self.assertEqual(doc["schema"], "tf2hu-owner-diagnostic-v1")

    def test_missing_and_conflicting_owner_judgments_are_not_inferred(self):
        doc = frozen_selection()
        self.assertEqual([r["id"] for r in doc["unjudged"]], ["medic:MEDIC-0110", "pyro:PYRO-0251"])
        self.assertTrue(all(row["verdict"] is None and row["audio_sha256"] is None for row in doc["unjudged"]))
        self.assertEqual(doc["conflicts"][0]["id"], "spy:SPY-0571")
        self.assertEqual(doc["conflicts"][0]["owner_verdict"], "bad")
        self.assertEqual(doc["conflicts"][0]["owner_note"], "perfect")
        classified = {r["id"]: r for r in doc["classification"]["records"]}
        self.assertNotIn("medic:MEDIC-0110", classified)
        self.assertNotIn("pyro:PYRO-0251", classified)
        self.assertTrue(classified["spy:SPY-0571"]["conflict"])
        self.assertEqual(classified["spy:SPY-0571"]["defects"], [])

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


class DiagnosticClassificationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.doc = frozen_selection()
        cls.classification = cls.doc["classification"]
        cls.records = cls.classification["records"]
        cls.by_id = {record["id"]: record for record in cls.records}
        cls.source = _source_rows()
        cls.notes = {row["id"]: row["note"] for row in cls.source}

    def codes(self, identifier):
        return [defect["code"] for defect in self.by_id[identifier]["defects"]]

    def test_complete_ordered_coverage_and_immutable_owner_fields(self):
        self.assertEqual(self.classification["version"], CLASSIFICATION_VERSION)
        self.assertEqual([record["id"] for record in self.records],
                         [row["id"] for row in self.source])
        self.assertEqual(list(ANNOTATIONS), [row["id"] for row in self.source])
        self.assertEqual(len(self.records), 176)
        source_by_id = {row["id"]: row for row in self.source}
        for record in self.records:
            self.assertEqual(record["verdict"], source_by_id[record["id"]]["verdict"])
            self.assertIn(record["note_state"], {"criticism_recorded", "positive_only", "empty"})
        self.assertEqual(self.doc["judgments"], self.source)
        self.assertEqual(len(self.doc["positive_controls"]), 34)
        self.assertEqual(self.doc["counts"]["ok"], 34)
        self.assertEqual(self.doc["counts"]["bad"], 142)
        self.assertEqual(self.classification["taxonomy"], DEFECT_TAXONOMY)
        self.assertEqual(tuple(self.classification["positive_aspects"]), POSITIVE_ASPECTS)
        # No causal stage or robot-processing field may appear on a record.
        allowed = {"id", "verdict", "note_state", "defects", "positive_remarks",
                   "ambiguity_status", "ambiguity_reason", "conflict"}
        for record in self.records:
            self.assertEqual(set(record), allowed)

    def test_every_evidence_span_is_an_exact_parsed_note_substring(self):
        for record in self.records:
            note = self.notes[record["id"]]
            self.assertTrue(note or record["note_state"] == "empty")
            for item in record["defects"] + record["positive_remarks"]:
                evidence = item["evidence"]
                self.assertGreaterEqual(evidence["start"], 0)
                self.assertGreater(evidence["end"], evidence["start"])
                self.assertLessEqual(evidence["end"], len(note))
                self.assertEqual(evidence["text"], note[evidence["start"]:evidence["end"]])
                self.assertEqual(
                    evidence_span(note, evidence["text"], evidence["occurrence"]), evidence)
                if "code" in item:
                    self.assertIn(item["status"], ("reported", "ambiguous", "unspecified"))
                    if item["code"] is not None:
                        self.assertIn(item["code"], DEFECT_TAXONOMY)
                    else:
                        self.assertIn(item["status"], ("ambiguous", "unspecified"))
                else:
                    self.assertIn(item["aspect"], POSITIVE_ASPECTS)
        self.assertEqual([record["id"] for record in self.records
                          if record["note_state"] == "empty"],
                         ["wheatley:WHEAT-0126"])

    def test_duplicate_phrases_need_a_unique_occurrence_and_bad_evidence_fails(self):
        note = "urak, urak, urak!"
        with self.assertRaisesRegex(ValueError, "ambiguous repeated"):
            evidence_span(note, "urak")
        self.assertEqual(evidence_span(note, "urak", 0)["start"], 0)
        self.assertEqual(evidence_span(note, "urak", 1)["start"], 6)
        self.assertEqual(evidence_span(note, "urak", 2)["start"], 12)
        for occurrence in (3, -1):
            with self.assertRaisesRegex(ValueError, "out of range"):
                evidence_span(note, "urak", occurrence)
        with self.assertRaisesRegex(ValueError, "not present"):
            evidence_span(note, "not in this note")
        # ADMIN-0250 repeats one phrase; both occurrences are retained deliberately.
        admin = self.by_id["administrator:ADMIN-0250"]["positive_remarks"]
        self.assertEqual(len(admin), 2)
        self.assertEqual([item["evidence"]["occurrence"] for item in admin], [0, 1])
        self.assertNotEqual(admin[0]["evidence"]["start"], admin[1]["evidence"]["start"])

    def test_changed_note_or_quote_is_rejected_not_silently_rebound(self):
        changed = [dict(row) for row in self.source]
        for row in changed:
            if row["id"] == "administrator:ADMIN-0201":
                row["note"] = "a changed note"
        with self.assertRaisesRegex(ValueError, "not present"):
            classify_judgments(changed)
        poisoned = dict(ANNOTATIONS)
        poisoned["administrator:ADMIN-0201"] = {
            "defects": [{"code": "identity", "quote": "words the owner never wrote",
                         "status": "reported", "occurrence": None, "detail": ""}],
            "positives": [],
        }
        with self.assertRaisesRegex(ValueError, "not present"):
            classify_judgments(self.source, poisoned)
        partial = {key: value for key, value in ANNOTATIONS.items()
                   if key != "administrator:ADMIN-0201"}
        with self.assertRaisesRegex(ValueError, "cover every frozen judgment"):
            classify_judgments(self.source, partial)
        # A reported defect cannot hide behind a missing class.
        unclassified = dict(ANNOTATIONS)
        unclassified["administrator:ADMIN-0201"] = {
            "defects": [{"code": None, "quote": "voice identity mismatch",
                         "status": "reported", "occurrence": None, "detail": ""}],
            "positives": [],
        }
        with self.assertRaisesRegex(ValueError, "must name a taxonomy code"):
            classify_judgments(self.source, unclassified)

    def test_qualified_identity_praise_and_separate_emotion_positives(self):
        for identifier, quote in (
                ("engineer:ENGIN-0108", "identity okayish"),
                ("heavy:HEAVY-0073", "voice identity kinda okay")):
            self.assertNotIn("identity", self.codes(identifier))
            identity_praise = [item["evidence"]["text"]
                               for item in self.by_id[identifier]["positive_remarks"]
                               if item["aspect"] == "identity"]
            self.assertEqual(identity_praise, [quote])
        for identifier in ("medic:MEDIC-0597", "medic:MEDIC-0628"):
            self.assertNotIn("identity", self.codes(identifier))
            identity_praise = [item["evidence"]["text"]
                               for item in self.by_id[identifier]["positive_remarks"]
                               if item["aspect"] == "identity"]
            self.assertEqual(identity_praise, ["voice identity is okay"])
        for identifier in (
                "bombinomicon:BOMBI-0062", "bombinomicon:BOMBI-0002",
                "bombinomicon:BOMBI-0056", "bombinomicon:BOMBI-0012",
                "bombinomicon:BOMBI-0003", "bombinomicon:BOMBI-0007",
                "bombinomicon:BOMBI-0019", "bombinomicon:BOMBI-0033"):
            positives = self.by_id[identifier]["positive_remarks"]
            self.assertEqual([item["evidence"]["text"] for item in positives
                              if item["aspect"] == "emotion"],
                             ["emotions and tone sounds good"])
            self.assertEqual([item["evidence"]["text"] for item in positives
                              if item["aspect"] == "tone"], ["tone sounds good"])
            self.assertFalse([item for item in positives if item["aspect"] == "clarity"])

    def test_defect_quotes_keep_negation_and_context(self):
        def quote(identifier, code):
            return next(item["evidence"]["text"]
                        for item in self.by_id[identifier]["defects"]
                        if item["code"] == code)

        self.assertEqual(quote("blutarch:BLUTA-0102", "tone"),
                         "lacks energy and emotion and tone as the original.")
        self.assertEqual(quote("medic:MEDIC-0632", "emotion_energy"),
                         "and the emotion and sentence tone is by far not the same")
        self.assertEqual(quote("sniper:SNIPE-0863", "intelligibility"),
                         "not enough emotion and clearness")
        self.assertEqual(self.codes("blutarch:BLUTA-0102"),
                         ["echo", "emotion_energy", "tone"])
        self.assertEqual(self.codes("medic:MEDIC-0632"),
                         ["identity", "emotion_energy", "tone"])
        self.assertEqual(self.codes("sniper:SNIPE-0863"),
                         ["emotion_energy", "intelligibility", "tone"])

    def test_malformed_annotation_shapes_are_rejected_with_the_record_id(self):
        def altered(identifier, spec):
            annotations = dict(ANNOTATIONS)
            annotations[identifier] = spec
            return annotations

        base = "administrator:ADMIN-0201"
        base_defect = dict(ANNOTATIONS[base]["defects"][0])
        with self.assertRaisesRegex(ValueError, base):
            classify_judgments(self.source, altered(base, {
                "defects": [base_defect], "positives": [], "unexpected": True}))
        with self.assertRaisesRegex(ValueError, base):
            classify_judgments(self.source, altered(base, {"defects": [base_defect]}))
        poisoned = dict(base_defect)
        poisoned["evidence"] = {}
        with self.assertRaisesRegex(ValueError, base):
            classify_judgments(self.source, altered(base, {
                "defects": [poisoned], "positives": []}))
        poisoned = dict(base_defect)
        del poisoned["detail"]
        with self.assertRaisesRegex(ValueError, base):
            classify_judgments(self.source, altered(base, {
                "defects": [poisoned], "positives": []}))
        positive = dict(ANNOTATIONS["administrator:ADMIN-0357"]["positives"][0])
        positive["detail"] = "unexpected"
        with self.assertRaisesRegex(ValueError, "administrator:ADMIN-0357"):
            classify_judgments(self.source, altered(
                "administrator:ADMIN-0357", {"defects": [], "positives": [positive]}))
        positive = dict(ANNOTATIONS["administrator:ADMIN-0357"]["positives"][0])
        del positive["occurrence"]
        with self.assertRaisesRegex(ValueError, "administrator:ADMIN-0357"):
            classify_judgments(self.source, altered(
                "administrator:ADMIN-0357", {"defects": [], "positives": [positive]}))

        for key, value, message in (
                ("status", "maybe", "unknown defect status"),
                ("code", "robot_fx", "outside the closed taxonomy")):
            poisoned = dict(base_defect)
            poisoned[key] = value
            with self.assertRaisesRegex(ValueError, message):
                classify_judgments(self.source, altered(base, {
                    "defects": [poisoned], "positives": []}))
        poisoned_positive = dict(ANNOTATIONS["administrator:ADMIN-0357"]["positives"][0])
        poisoned_positive["aspect"] = "quality"
        with self.assertRaisesRegex(ValueError, "outside the closed set"):
            classify_judgments(self.source, altered(
                "administrator:ADMIN-0357",
                {"defects": [], "positives": [poisoned_positive]}))

        ambiguous = dict(ANNOTATIONS["pauling:PAULI-0335"]["defects"][0])
        with self.assertRaisesRegex(ValueError, "unresolved defect without an authored reason"):
            classify_judgments(self.source, altered(
                "pauling:PAULI-0335", {"defects": [ambiguous], "positives": []}))
        with self.assertRaisesRegex(ValueError, "ambiguity reason without an unresolved defect"):
            classify_judgments(self.source, altered(base, {
                "defects": [base_defect], "positives": [],
                "ambiguity_reason": "unnecessary"}))

        for occurrence in (True, -1):
            positive = dict(ANNOTATIONS["administrator:ADMIN-0250"]["positives"][0])
            positive["occurrence"] = occurrence
            with self.assertRaisesRegex(ValueError, "administrator:ADMIN-0250.*out of range"):
                classify_judgments(self.source, altered(
                    "administrator:ADMIN-0250", {"defects": [], "positives": [positive]}))
        with self.assertRaisesRegex(ValueError, "wheatley:WHEAT-0126.*empty note"):
            classify_judgments(self.source, altered("wheatley:WHEAT-0126", {
                "defects": [{"code": "tone", "quote": "not there",
                             "status": "reported", "occurrence": None, "detail": ""}],
                "positives": []}))

    def test_seven_criticised_positives_and_no_flawless_inference(self):
        criticised = {record["id"] for record in self.records
                      if record["verdict"] == "ok" and record["defects"]}
        self.assertEqual(criticised, {
            "administrator:ADMIN-0357", "administrator:ADMIN-0554",
            "administrator:ADMIN-0250", "administrator:ADMIN-0407",
            "administrator:ADMIN-0286", "pauling:PAULI-0325", "spy:SPY-0501",
        })
        self.assertEqual(sum(len(self.by_id[i]["defects"]) for i in criticised), 8)
        self.assertEqual(len(self.by_id["administrator:ADMIN-0286"]["defects"]), 2)
        clean_ok = [record for record in self.records
                    if record["verdict"] == "ok" and not record["defects"]]
        self.assertEqual(len(clean_ok), 27)
        self.assertEqual(sum(record["note_state"] == "positive_only" for record in clean_ok), 26)
        self.assertEqual(sum(record["note_state"] == "empty" for record in clean_ok), 1)
        empty = self.by_id["wheatley:WHEAT-0126"]
        self.assertEqual((empty["note_state"], empty["defects"], empty["positive_remarks"]),
                         ("empty", [], []))
        for record in self.records:
            self.assertNotIn("flawless", json.dumps(record, ensure_ascii=False).lower())
            self.assertNotIn("accepted", record)

    def test_conflict_absent_judgments_and_anchor_classes_are_preserved(self):
        self.assertEqual([row["id"] for row in self.doc["unjudged"]],
                         ["medic:MEDIC-0110", "pyro:PYRO-0251"])
        self.assertTrue(self.by_id["spy:SPY-0571"]["conflict"])
        self.assertEqual([p["aspect"] for p in self.by_id["spy:SPY-0571"]["positive_remarks"]],
                         ["overall"])
        for anchor in self.doc["stage_anchors"]:
            self.assertEqual(anchor["defect_codes"],
                             self.codes(anchor["id"]))
        self.assertEqual(self.by_id["pyro:PYRO-0157"]["defects"], [])
        self.assertEqual({a["id"]: a["defect_codes"] for a in self.doc["stage_anchors"]},
                         self.classification["counts"]["anchor_defect_codes"])

    def test_honest_ambiguous_unspecified_and_non_causal_labels(self):
        self.assertEqual(self.codes("bombinomicon:BOMBI-0012"),
                         ["pronunciation", "intelligibility", "echo"])
        self.assertNotIn("duplicate_line", self.codes("bombinomicon:BOMBI-0012"))
        self.assertIn("expected line", self.by_id["bombinomicon:BOMBI-0012"]["defects"][0]["detail"])
        vague = self.by_id["soldier:SOLDI-0638"]
        self.assertEqual(vague["ambiguity_status"], "unspecified")
        self.assertEqual([(d["code"], d["status"]) for d in vague["defects"]], [(None, "unspecified")])
        self.assertIn("no observable defect class", vague["ambiguity_reason"])
        pauli = self.by_id["pauling:PAULI-0335"]
        self.assertEqual(pauli["ambiguity_status"], "ambiguous")
        self.assertEqual([(d["code"], d["status"]) for d in pauli["defects"]], [(None, "ambiguous")])
        self.assertIn("language", pauli["ambiguity_reason"])
        self.assertIn("pronunciation", pauli["ambiguity_reason"])
        medic = self.by_id["medic:MEDIC-0196"]
        self.assertEqual(self.codes("medic:MEDIC-0196"), ["text_mismatch"])
        self.assertIn("does not claim English", medic["defects"][0]["detail"])
        self.assertEqual(self.codes("engineer:ENGIN-0217"), ["wrong_language"])
        self.assertEqual(self.codes("scout:SCOUT-1721"), ["wrong_language"])
        for identifier in ("wheatley:WHEAT-0127", "wheatley:WHEAT-0128"):
            self.assertEqual(self.codes(identifier), ["source_contamination"])
            self.assertIn("claim", self.by_id[identifier]["defects"][0]["detail"])
        for identifier in ("spy:SPY-0869", "wheatley:WHEAT-0203"):
            self.assertEqual(self.codes(identifier), ["tone"])
            self.assertEqual(self.by_id[identifier]["defects"][0]["evidence"]["text"],
                             "not the same tone")
        self.assertEqual(self.codes("soldier:SOLDI-1077"),
                         ["pronunciation", "pace_pause", "tone"])
        # MvM/robot variants are identity reports, not robot-processing findings.
        self.assertEqual(self.codes("pyro:PYRO-0096"), ["identity"])
        self.assertFalse(any("robot" in code for code in DEFECT_TAXONOMY))
        kinds = {row["id"]: row["kind"] for row in self.source}
        robot_variants = [record for record in self.records
                          if kinds[record["id"]] in ("identity-mvm_normal",
                                                     "identity-mvm_giant")]
        self.assertEqual(len(robot_variants), 48)
        self.assertTrue(all(record["verdict"] == "bad" for record in robot_variants))
        for record in self.records:
            for defect in record["defects"]:
                self.assertNotIn("robot", (defect["detail"] or "").lower())

    def test_counts_are_deterministic_and_add_up(self):
        counts = self.classification["counts"]
        self.assertEqual(counts["records"], 176)
        self.assertEqual(counts["defect_mentions"], 267)
        self.assertEqual(counts["positive_mentions"], 91)
        self.assertEqual(counts["by_verdict"]["ok"],
                         {"records": 34, "records_with_defects": 7,
                          "defect_mentions": 8, "positive_mentions": 34})
        self.assertEqual(counts["by_verdict"]["bad"],
                         {"records": 142, "records_with_defects": 141,
                          "defect_mentions": 259, "positive_mentions": 57})
        self.assertEqual(counts["by_status"],
                         {"reported": 265, "ambiguous": 1, "unspecified": 1})
        self.assertEqual(counts["by_code"], {
            "audibility": 2, "identity": 47, "intelligibility": 32, "echo": 49,
            "tone": 55, "emotion_energy": 23, "pace_pause": 3,
            "pronunciation": 25, "text_mismatch": 2, "translation_quality": 6,
            "wrong_language": 2, "loudness": 2, "duration_budget": 1,
            "pitch_register": 1, "speaker_separation": 10,
            "source_contamination": 2, "duplicate_line": 2, "silence_gap": 1,
        })
        self.assertEqual(sum(counts["by_code"].values()), 265)
        self.assertEqual(counts["records_without_defects"], 28)
        self.assertEqual(counts["empty_notes"], ["wheatley:WHEAT-0126"])
        self.assertEqual(counts["ambiguous_records"], ["pauling:PAULI-0335"])
        self.assertEqual(counts["unspecified_records"], ["soldier:SOLDI-0638"])

    def test_compact_cli_reports_counts_without_writing(self):
        original = OWNER_REVIEW.read_bytes()
        with io.StringIO() as output, redirect_stdout(output):
            self.assertEqual(main(["--defects"]), 0)
            text = output.getvalue()
        self.assertIn("267 defect mentions", text)
        self.assertIn("ok: 34 records, 7 with defects, 8 defect mentions", text)
        self.assertIn("ambiguous: pauling:PAULI-0335", text)
        self.assertIn("unspecified: soldier:SOLDI-0638", text)
        self.assertNotIn("{", text)
        self.assertEqual(OWNER_REVIEW.read_bytes(), original)


if __name__ == "__main__":
    unittest.main()
