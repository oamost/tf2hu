import csv
import hashlib
import tempfile
import unittest
from collections import defaultdict
from pathlib import Path

from mapping import train_manifest
from mapping.build_lines import build
from mapping.reference_set import select_reference_clips, voice_owner_for_path
from mapping.path_map import by_line_id


ROOT = Path(__file__).resolve().parents[1]
MANIFEST = ROOT / "mapping" / "train_manifest.tsv"
TRACKED_BYTES = MANIFEST.read_bytes()


def rows():
    with MANIFEST.open(encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle, delimiter="\t"))


class TrainManifestTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.staging = tempfile.TemporaryDirectory(dir=ROOT / "thirdparty" / "tmp")
        cls.output = Path(cls.staging.name) / "train_manifest.tsv"
        cls.manifest = train_manifest.write(cls.output)
        cls.catalogue = build()

    @classmethod
    def tearDownClass(cls):
        cls.staging.cleanup()

    def test_catalogue_paths_present_exactly_once(self):
        paths = [row["path"] for row in self.manifest]
        self.assertEqual(len(paths), 12728)
        self.assertEqual(len(paths), len(set(paths)))
        self.assertEqual(set(paths), {row["id"] for row in self.catalogue})
        self.assertTrue(all((ROOT / "input" / "sound" / "vo" / p).is_file() for p in paths))

    def test_no_group_leakage(self):
        roles = defaultdict(set)
        for row in self.manifest:
            if row["role"] in ("train", "holdout"):
                roles[row["group"]].add(row["role"])
        self.assertTrue(all(len(value) == 1 for value in roles.values()))
        self.assertGreater(len(roles), 0)

    def test_deterministic_bytes(self):
        before = self.output.read_bytes()
        train_manifest.write(self.output)
        self.assertEqual(before, self.output.read_bytes())

    def test_manifest_generation_never_changes_tracked_source(self):
        train_manifest.write(self.output)
        self.assertEqual(TRACKED_BYTES, MANIFEST.read_bytes())

    def test_generated_roles_and_identity_match_tracked_manifest(self):
        tracked = {row["path"]: row for row in rows()}
        generated = {row["path"]: row for row in self.manifest}
        self.assertEqual(set(tracked), set(generated))
        for path, expected in tracked.items():
            actual = generated[path]
            for column in train_manifest.COLUMNS:
                if column != "seconds":
                    self.assertEqual(actual[column], expected[column], (path, column))

    def test_role_reason_consistency_and_wordless(self):
        by_path = {row["id"]: row for row in self.catalogue}
        for row in self.manifest:
            verdict = by_path[row["path"]]["verdict"]
            if row["role"] in ("train", "holdout"):
                self.assertEqual(verdict, "translate")
                self.assertTrue(row["group"])
                self.assertTrue(row["reason"])
            elif verdict == "carry":
                self.assertEqual((row["role"], row["reason"]), ("excluded", "wordless"))
            else:
                self.assertEqual(row["role"], "excluded")
                self.assertTrue(row["reason"])

    def test_merasmus_manifest_excludes_ghost_boo_event_assets(self):
        ghost_boo_paths = {f"halloween_boo{number}.mp3" for number in range(1, 8)}
        by_path = {row["path"]: row for row in self.manifest}
        self.assertTrue(ghost_boo_paths <= by_path.keys())
        for path in ghost_boo_paths:
            row = by_path[path]
            self.assertEqual(row["speaker"], "merasmus")
            self.assertEqual(row["role"], "excluded", path)
            self.assertEqual(row["reason"], "Halloween.GhostBoo; not Merasmus voice", path)

        merasmus_speech = by_path["halloween_merasmus/hall2015_bonus_03.mp3"]
        self.assertEqual(merasmus_speech["speaker"], "merasmus")
        self.assertEqual(merasmus_speech["role"], "holdout")
        self.assertEqual(merasmus_speech["reason"], "word-bearing source")

    def test_robot_processed_mvm_rows_are_visible_but_excluded(self):
        verdicts = {row["id"]: row["verdict"] for row in self.catalogue}
        robots = [row for row in self.manifest if row["path"].startswith("mvm/")]
        self.assertTrue(robots)
        for row in robots:
            self.assertEqual(row["role"], "excluded", row["path"])
            if verdicts[row["path"]] == "translate":
                self.assertEqual(row["reason"],
                                 "robot-processed MvM variant; identity training uses clean voice")

    def test_foreign_owned_rows_are_visible_but_excluded(self):
        foreign = [row for row in self.manifest
                   if voice_owner_for_path(row["path"], row["speaker"]) != row["speaker"]]
        self.assertEqual(len(foreign), 72)
        for row in foreign:
            self.assertEqual(row["role"], "excluded", row["path"])
            self.assertEqual(row["reason"], "voice owned by bombinomicon")

    def test_clean_owned_rows_keep_train_and_holdout_roles(self):
        by_path = {row["path"]: row for row in self.manifest}
        for path, role in (("compmode/cm_demo_gamewon_01.mp3", "train"),
                           ("compmode/cm_demo_matchwon_01.mp3", "holdout")):
            self.assertEqual(by_path[path]["role"], role)
            self.assertEqual(by_path[path]["reason"], "word-bearing source")

    def test_sparse_shared_and_wordless_feasibility(self):
        by_speaker = defaultdict(list)
        for row in self.manifest:
            by_speaker[row["speaker"]].append(row)
        bot = [r for r in by_speaker["bot_worker"] if r["role"] in ("train", "holdout")]
        self.assertEqual(len(bot), 8)
        bot_train = [r for r in bot if r["role"] == "train"]
        bot_holdout = [r for r in bot if r["role"] == "holdout"]
        self.assertEqual((len(bot_train), len(bot_holdout)), (6, 2))
        self.assertEqual(len({r["group"] for r in bot}), 8)
        self.assertFalse({r["group"] for r in bot_train} & {r["group"] for r in bot_holdout})
        ordered_groups = sorted(
            {r["group"] for r in bot},
            key=lambda group: hashlib.sha256(group.encode("utf-8")).digest(),
        )
        self.assertEqual({r["group"] for r in bot_holdout}, set(ordered_groups[:2]))
        self.assertEqual(
            {r["path"] for r in bot_holdout},
            {"bot_worker/tinybot_incidental_01.mp3", "bot_worker/tinybot_death_01.mp3"},
        )
        self.assertAlmostEqual(sum(float(r["seconds"]) for r in bot), 5.47, delta=0.2)
        mann = by_speaker["mann_brothers"]
        self.assertEqual(len(mann), 28)
        self.assertTrue(all("shared" in r["reason"] for r in mann))
        for speaker in ("hhh", "monoculus"):
            self.assertTrue(by_speaker[speaker])
            self.assertTrue(all(r["role"] == "excluded" and r["reason"] == "wordless"
                                 for r in by_speaker[speaker]))


class SourceQualityCardsTests(unittest.TestCase):
    """Audit inventory links claims to source groups without diagnosing audio."""

    @classmethod
    def setUpClass(cls):
        cls.entries = by_line_id()
        cls.manifest = {row["path"]: row for row in rows()}
        with (ROOT / "qa/owner_feedback_2026-10-27.tsv").open(newline="", encoding="utf-8") as handle:
            feedback = list(csv.DictReader(handle, delimiter="\t"))
        cls.anchors = {row["id"].split(":")[-1]: row for row in feedback
                       if "echo" in row["note"].lower()
                       or row["id"].split(":")[-1] in {"WHEAT-0127", "WHEAT-0128"}}
        cls.groups = defaultdict(list)
        for line_id in cls.anchors:
            group = cls.manifest[cls.entries[line_id].rel_path]["group"]
            cls.groups[group].append(line_id)

    def cards(self):
        path = ROOT / "mapping/source_quality.tsv"
        self.assertTrue(path.is_file(), "source-group contamination audit inventory is missing")
        with path.open(newline="", encoding="utf-8") as handle:
            data = list(csv.DictReader(handle, delimiter="\t"))
        self.assertTrue(data)
        self.assertTrue(all(all(row.values()) for row in data))
        return data

    def test_exact_source_group_coverage_in_bounded_stable_cards(self):
        data = self.cards()
        expected = {r["path"] for r in self.manifest.values() if r["group"] in self.groups}
        self.assertEqual(len(self.anchors), 51)
        self.assertEqual(len(self.groups), 50)
        self.assertEqual(len(expected), 91)
        self.assertEqual({row["path"] for row in data}, expected)
        self.assertEqual(len(data), len(expected))
        paths_by_card = defaultdict(list)
        groups_by_card = defaultdict(set)
        for row in data:
            paths_by_card[row["card_id"]].append(row["path"])
            groups_by_card[row["card_id"]].add(row["source_group"])
            self.assertEqual(row["source_group"], self.manifest[row["path"]]["group"])
        self.assertEqual(len(paths_by_card), 53)
        self.assertTrue(all(1 <= len(paths) <= 10 for paths in paths_by_card.values()))
        self.assertTrue(all(len(groups) == 1 for groups in groups_by_card.values()))
        for group in self.groups:
            group_paths = sorted(r["path"] for r in self.manifest.values() if r["group"] == group)
            for index, path in enumerate(group_paths):
                row = next(r for r in data if r["path"] == path)
                self.assertEqual(row["card_id"], f"T6.68.{group}.{index // 10 + 1:02d}")

    def test_original_bytes_roles_and_default_reference_membership_are_explicit(self):
        data = self.cards()
        ref_paths = {}
        by_path = {entry.rel_path: entry for entry in self.entries.values()}
        for row in data:
            entry = by_path[row["path"]]
            self.assertEqual(row["id"], entry.line_id)
            self.assertEqual(row["source_sha256"], hashlib.sha256(entry.input_path.read_bytes()).hexdigest())
            self.assertEqual(row["manifest_role"], self.manifest[row["path"]]["role"])
            speaker = self.manifest[row["path"]]["speaker"]
            if speaker not in ref_paths:
                ref_paths[speaker] = {c.clip_id for c in select_reference_clips(speaker, count=3)}
            self.assertEqual(row["default_tts_reference"],
                             "yes" if row["path"] in ref_paths[speaker] else "no")
        wheatley = {row["id"]: row for row in data if row["id"] in {"WHEAT-0127", "WHEAT-0128"}}
        self.assertEqual(set(wheatley), {"WHEAT-0127", "WHEAT-0128"})
        for row in wheatley.values():
            self.assertEqual(row["manifest_role"], "train")
            self.assertEqual(row["default_tts_reference"], "no")

    def test_feedback_claims_preserve_exact_note_and_audio_identity(self):
        for row in self.cards():
            anchor_ids = sorted(self.groups[row["source_group"]])
            self.assertEqual(row["feedback_ids"].split(";"), anchor_ids)
            evidence = []
            for line_id in anchor_ids:
                feedback = self.anchors[line_id]
                digest = hashlib.sha256(feedback["note"].encode()).hexdigest()
                evidence.append(f"qa/owner_feedback_2026-10-27.tsv#{feedback['id']}@{digest}")
            self.assertEqual(row["feedback_evidence"].split(";"), evidence)
            self.assertEqual(row["feedback_audio_sha256"].split(";"),
                             [self.anchors[i]["audio_sha256"] for i in anchor_ids])
            self.assertEqual(row["feedback_claims"],
                             "source_contamination_claim" if "WHEAT-0127" in anchor_ids
                             else "output_echo_claim")

    def test_manifest_or_claim_does_not_invent_actual_membership_or_stage_verdicts(self):
        for row in self.cards():
            for column in ("actual_tts_selection", "training_membership", "index_membership",
                           "source_diagnosis", "raw_stage", "rvc_stage", "dsp_stage",
                           "master_stage", "final_stage"):
                self.assertEqual(row[column], "unknown", (row["id"], column))
            self.assertEqual(row["status"], "pending_source_and_stage_audit")
            self.assertEqual(row["membership_basis"], "manifest_role_is_not_actual_membership")
            evidence = row["membership_evidence"]
            if evidence == "unknown":
                self.assertEqual(row["membership_evidence_sha256"], "unknown")
            else:
                path = Path(evidence)
                self.assertTrue(path.is_relative_to(Path("/prod/audiomodels/tf2hu")))
                self.assertEqual(row["membership_evidence_sha256"],
                                 hashlib.sha256(path.read_bytes()).hexdigest())


if __name__ == "__main__":
    unittest.main()
