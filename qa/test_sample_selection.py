"""Tests for deterministic, diverse audition sample selection."""
import unittest

from mapping.sample_selection import page_items, select_samples, selection_document


def line(line_id, variant="base", seconds=1.0, **extra):
    row = {"line_id": line_id, "variant": variant, "seconds": seconds,
           "rel_path": f"{line_id}.mp3", "hungarian": f"hu {line_id}",
           "english": f"en {line_id}", "speaker": "unit"}
    row.update(extra)
    return row


class SelectionTests(unittest.TestCase):
    def test_same_seed_is_deterministic(self):
        rows = [line(f"L{index:03d}") for index in range(50)]
        first = [row["line_id"] for row in select_samples(rows, count=10, seed=42)]
        second = [row["line_id"] for row in select_samples(rows, count=10, seed=42)]
        self.assertEqual(first, second)

    def test_different_seed_changes_selection(self):
        rows = [line(f"L{index:03d}") for index in range(50)]
        first = [row["line_id"] for row in select_samples(rows, count=10, seed=42)]
        other = [row["line_id"] for row in select_samples(rows, count=10, seed=7)]
        self.assertNotEqual(first, other)

    def test_count_is_respected_and_unique(self):
        rows = [line(f"L{index:03d}") for index in range(50)]
        chosen = select_samples(rows, count=10, seed=42)
        self.assertEqual(len(chosen), 10)
        self.assertEqual(len({row["line_id"] for row in chosen}), 10)

    def test_shortfall_returns_everything_available(self):
        rows = [line(f"L{index:03d}") for index in range(3)]
        self.assertEqual(len(select_samples(rows, count=10, seed=42)), 3)

    def test_nonpositive_count_is_rejected(self):
        with self.assertRaises(ValueError):
            select_samples([line("L001")], count=0, seed=42)

    def test_variants_are_represented_when_available(self):
        rows = ([line(f"B{index:02d}", "base") for index in range(20)]
                + [line(f"C{index:02d}", "compmode") for index in range(10)]
                + [line(f"M{index:02d}", "mvm_normal") for index in range(10)]
                + [line(f"G{index:02d}", "mvm_giant") for index in range(10)])
        chosen = select_samples(rows, count=8, seed=42)
        self.assertEqual({row["variant"] for row in chosen},
                         {"base", "compmode", "mvm_normal", "mvm_giant"})

    def test_selection_spans_the_duration_range(self):
        rows = [line(f"L{index:03d}", seconds=0.3 + index * 0.5) for index in range(40)]
        chosen = select_samples(rows, count=9, seed=42)
        durations = [row["seconds"] for row in chosen]
        low, high = min(durations), max(durations)
        self.assertLess(low, 6.9)          # bottom tercile of 0.3..19.8
        self.assertGreaterEqual(high, 13.3)  # top tercile

    def test_empty_plan_selects_nothing(self):
        self.assertEqual(select_samples([], count=10, seed=42), [])


class DocumentTests(unittest.TestCase):
    def test_selection_document_records_the_contract(self):
        rows = [line("L001"), line("L002", "mvm_normal", 4.0)]
        document = selection_document(2, 42, {"unit": rows})
        self.assertEqual(document["count"], 2)
        self.assertEqual(document["seed"], 42)
        recorded = document["speakers"]["unit"]
        self.assertEqual([row["line_id"] for row in recorded], ["L001", "L002"])
        self.assertEqual(recorded[1]["variant"], "mvm_normal")

    def test_page_items_pair_english_with_the_rendered_take(self):
        rows = [line("L001")]
        items = page_items({"unit": rows}, rendered={"L001": "/tmp_example/take.wav"},
                           input_root="/tmp_example/input", speaker_names=["unit"])
        self.assertEqual(len(items), 1)
        item = items[0]
        self.assertEqual(item["id"], "unit:L001")
        self.assertTrue(item["english_audio"].endswith("sound/vo/L001.mp3"))
        self.assertTrue(item["hungarian_audio"].endswith("take.wav"))
        self.assertEqual(item["english_text"], "en L001")
        self.assertEqual(item["hungarian_text"], "hu L001")

    def test_page_items_attach_identity_scores_only_to_scored_lines(self):
        rows = [line("L001"), line("L002")]
        items = page_items({"unit": rows},
                           rendered={"L001": "/tmp_example/a.wav",
                                     "L002": "/tmp_example/b.wav"},
                           input_root="/tmp_example/input", speaker_names=["unit"],
                           identity={"L001": {"score": 0.341, "ceiling": 0.317,
                                              "ratio_to_ceiling": 1.0757}})
        self.assertEqual(items[0]["identity_score"], 0.341)
        self.assertEqual(items[0]["identity_ceiling"], 0.317)
        self.assertAlmostEqual(items[0]["identity_ratio"], 1.0757)
        self.assertNotIn("identity_score", items[1])

    def test_page_items_carry_no_identity_keys_without_a_score_set(self):
        items = page_items({"unit": [line("L001")]},
                           rendered={"L001": "/tmp_example/a.wav"},
                           input_root="/tmp_example/input", speaker_names=["unit"])
        self.assertFalse([key for key in items[0] if key.startswith("identity_")])

    def test_page_items_skip_unrendered_lines(self):
        items = page_items({"unit": [line("L001"), line("L002")]},
                           rendered={"L001": "/tmp_example/a.wav"},
                           input_root="/tmp_example/input", speaker_names=["unit"])
        self.assertEqual([item["id"] for item in items], ["unit:L001"])


if __name__ == "__main__":
    unittest.main()
