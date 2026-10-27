import csv
import hashlib
import tempfile
import unittest
from collections import defaultdict
from pathlib import Path

from mapping import train_manifest
from mapping.build_lines import build
from mapping.reference_set import voice_owner_for_path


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


if __name__ == "__main__":
    unittest.main()
