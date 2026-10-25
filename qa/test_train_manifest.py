import csv
import unittest
from collections import defaultdict
from pathlib import Path

from mapping import train_manifest
from mapping.build_lines import build


ROOT = Path(__file__).resolve().parents[1]
MANIFEST = ROOT / "mapping" / "train_manifest.tsv"


def rows():
    with MANIFEST.open(encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle, delimiter="\t"))


class TrainManifestTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        train_manifest.write()
        cls.manifest = rows()
        cls.catalogue = build()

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
        before = MANIFEST.read_bytes()
        train_manifest.write()
        self.assertEqual(before, MANIFEST.read_bytes())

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

    def test_sparse_shared_and_wordless_feasibility(self):
        by_speaker = defaultdict(list)
        for row in self.manifest:
            by_speaker[row["speaker"]].append(row)
        bot = [r for r in by_speaker["bot_worker"] if r["role"] in ("train", "holdout")]
        self.assertEqual(len(bot), 8)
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
