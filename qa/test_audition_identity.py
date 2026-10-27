"""Identity scoring of audition takes against held-out speaker recordings."""

import csv
import json
import tempfile
import unittest
import wave
from pathlib import Path
from unittest.mock import patch

import numpy as np

from qa.audition_identity import main, score_takes


REPO = Path(__file__).resolve().parents[1]


def wav(path, seconds=0.6):
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(16000)
        handle.writeframes(b"\0\0" * int(seconds * 16000))
    return path


class AuditionIdentityTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory(dir=REPO / "thirdparty/tmp")
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name)

    def test_cross_half_ceiling_and_normalized_centroid(self):
        refs = [wav(self.root / f"r{i}.wav") for i in range(4)]
        take = wav(self.root / "take.wav")
        vectors = dict(zip(refs + [take], [
            [1, 0], [0, 1], [1, 0], [1, 0], [1, 0],
        ]))
        result = score_takes([{"speaker": "unit", "line_id": "U-1", "path": take}],
                             {"unit": refs}, embedder=lambda path: vectors[Path(path)])
        self.assertAlmostEqual(result["speakers"]["unit"]["ceiling"], 0.5)
        self.assertAlmostEqual(result["takes"][0]["score"], 3 / np.sqrt(10))
        leave_one_out = 3 * (2 / np.sqrt(5)) / 4
        self.assertAlmostEqual(result["speakers"]["unit"]["ceiling_leave_one_out"],
                               leave_one_out)
        self.assertAlmostEqual(result["takes"][0]["ceiling"], leave_one_out)
        self.assertAlmostEqual(result["takes"][0]["ratio_to_ceiling"],
                               (3 / np.sqrt(10)) / leave_one_out)
        self.assertAlmostEqual(result["speakers"]["unit"]["median"], 3 / np.sqrt(10))
        self.assertAlmostEqual(result["speakers"]["unit"]["min"], 3 / np.sqrt(10))

    def test_ratio_uses_a_like_for_like_ceiling_not_the_split_half_one(self):
        # One tight voice: clip-to-clip across halves is inflated by the spread,
        # while a clip against the centroid of the others is what a take is
        # actually compared with.
        refs = [wav(self.root / f"r{i}.wav") for i in range(4)]
        take = wav(self.root / "take.wav")
        vectors = dict(zip(refs + [take], [[1, 0], [1, 0.1], [1, 0.2], [1, 0.3],
                                           [1, 0.15]]))
        result = score_takes([{"speaker": "unit", "line_id": "U-1", "path": take}],
                             {"unit": refs},
                             embedder=lambda path: vectors[Path(path)])
        speaker = result["speakers"]["unit"]
        item = result["takes"][0]
        self.assertGreater(item["ceiling"], speaker["ceiling"])
        self.assertAlmostEqual(item["ratio_to_ceiling"], item["score"] / item["ceiling"])
        self.assertLess(abs(item["ratio_to_ceiling"] - 1.0), 0.05)

    def test_copy_of_reference_is_near_ceiling_and_different_voice_is_low(self):
        refs = [wav(self.root / f"r{i}.wav") for i in range(2)]
        same, different = wav(self.root / "same.wav"), wav(self.root / "different.wav")
        vectors = {refs[0]: [1, 0], refs[1]: [1, 0],
                   same: [1, 0], different: [0, 1]}
        result = score_takes([{"speaker": "unit", "line_id": "U-1", "path": same},
                              {"speaker": "unit", "line_id": "U-2", "path": different}],
                             {"unit": refs}, embedder=lambda path: vectors[Path(path)])
        self.assertAlmostEqual(result["speakers"]["unit"]["ceiling"], 1)
        self.assertAlmostEqual(result["takes"][0]["score"], 1)
        self.assertAlmostEqual(result["takes"][1]["score"], 0)
        self.assertAlmostEqual(result["speakers"]["unit"]["median"], 0.5)
        self.assertAlmostEqual(result["speakers"]["unit"]["min"], 0)

    def test_one_reference_is_unscorable(self):
        ref, take = wav(self.root / "ref.wav"), wav(self.root / "take.wav")
        result = score_takes([{"speaker": "unit", "line_id": "U-1", "path": take}],
                             {"unit": [ref]}, embedder=lambda path: [1, 0])
        self.assertIsNone(result["speakers"]["unit"]["ceiling"])
        self.assertIsNone(result["takes"][0]["score"])
        self.assertIn("fewer than 2", result["speakers"]["unit"]["error"])

    def test_missing_reference_set_does_not_invent_score(self):
        take = wav(self.root / "take.wav")
        result = score_takes([{"speaker": "unit", "line_id": "U-1", "path": take}],
                             {}, embedder=lambda path: [1, 0])
        self.assertIsNone(result["takes"][0]["score"])
        self.assertIsNone(result["speakers"]["unit"]["ceiling"])
        self.assertIn("fewer than 2", result["takes"][0]["error"])

    def test_missing_take_is_error_not_zero(self):
        refs = [wav(self.root / f"r{i}.wav") for i in range(2)]
        result = score_takes([{"speaker": "unit", "line_id": "U-1",
                               "path": self.root / "missing.wav"}],
                             {"unit": refs}, embedder=lambda path: [1, 0])
        self.assertIsNone(result["takes"][0]["score"])
        self.assertIn("missing", result["takes"][0]["error"])
        self.assertEqual(result["speakers"]["unit"]["n"], 0)

    def test_short_and_unreadable_references_are_recorded(self):
        good = wav(self.root / "good.wav")
        short = wav(self.root / "short.wav", 0.4)
        broken = self.root / "broken.wav"
        broken.write_bytes(b"bad audio")
        take = wav(self.root / "take.wav")
        result = score_takes([{"speaker": "unit", "line_id": "U-1", "path": take}],
                             {"unit": [good, short, broken]},
                             embedder=lambda path: [1, 0])
        self.assertEqual(len(result["speakers"]["unit"]["reference_errors"]), 2)
        self.assertIsNone(result["takes"][0]["score"])

    def test_short_take_is_error(self):
        refs = [wav(self.root / f"r{i}.wav") for i in range(2)]
        take = wav(self.root / "short.wav", 0.4)
        result = score_takes([{"speaker": "unit", "line_id": "U-1", "path": take}],
                             {"unit": refs}, embedder=lambda path: [1, 0])
        self.assertIsNone(result["takes"][0]["score"])
        self.assertIn("shorter than 0.5", result["takes"][0]["error"])

    def test_unreadable_take_is_error(self):
        refs = [wav(self.root / f"r{i}.wav") for i in range(2)]
        take = self.root / "broken.wav"
        take.write_bytes(b"bad audio")
        result = score_takes([{"speaker": "unit", "line_id": "U-1", "path": take}],
                             {"unit": refs}, embedder=lambda path: [1, 0])
        self.assertIsNone(result["takes"][0]["score"])
        self.assertIn("unreadable", result["takes"][0]["error"])

    def test_zero_ceiling_never_divides_by_zero(self):
        refs = [wav(self.root / f"r{i}.wav") for i in range(2)]
        take = wav(self.root / "take.wav")
        vectors = {refs[0]: [1, 0], refs[1]: [0, 1], take: [1, 0]}
        result = score_takes([{"speaker": "unit", "line_id": "U-1", "path": take}],
                             {"unit": refs}, embedder=lambda path: vectors[Path(path)])
        self.assertEqual(result["speakers"]["unit"]["ceiling"], 0)
        self.assertIsNone(result["takes"][0]["ratio_to_ceiling"])
        self.assertAlmostEqual(result["takes"][0]["score"], 1 / np.sqrt(2))

    def test_cli_schema_and_byte_identical_runs(self):
        stage = self.root / "audition"
        stage.mkdir()
        take = wav(stage / "output/sound/vo/base/a.wav")
        refs = [self.root / f"r{i}.wav" for i in range(2)]
        for ref in refs:
            wav(ref)
        with (stage / "audition.tsv").open("w", newline="") as stream:
            writer = csv.writer(stream, delimiter="\t")
            writer.writerow(["speaker", "line_id", "rel_path", "take", "model_sha256", "voice_donor"])
            writer.writerow(["unit", "U-1", "base/a.wav", str(take), "f" * 64, "donor"])
        out = self.root / "identity.json"
        with patch("qa.audition_identity.HOLDOUT_ROOT", self.root), \
             patch("qa.audition_identity.embed_audio", return_value=[1, 0]):
            # Reference discovery uses the same speaker/holdout layout as staging.
            target = self.root / "unit/holdout"
            target.mkdir(parents=True)
            for ref in refs:
                wav(target / ref.name)
            self.assertEqual(main(["--root", str(stage), "--out", str(out)]), 0)
            first = out.read_bytes()
            self.assertEqual(main(["--root", str(stage), "--out", str(out)]), 0)
        self.assertEqual(out.read_bytes(), first)
        document = json.loads(first)
        self.assertEqual(document["schema"], 1)
        self.assertEqual(document["speakers"]["unit"]["model_sha256"], "f" * 64)
        self.assertEqual(document["speakers"]["unit"]["donor"], "donor")
        self.assertEqual(document["speakers"]["unit"]["n"], 1)
        self.assertEqual(document["takes"][0]["line_id"], "U-1")
        self.assertAlmostEqual(document["takes"][0]["score"], 1)


if __name__ == "__main__":
    unittest.main()
