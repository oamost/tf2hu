"""Focused tests for repeat-free production listening rounds."""
from pathlib import Path
import tempfile
import unittest

from qa import qa_rounds as rounds


def items():
    return [dict(line_id=f"A-{index}", speaker="a", variant=("base", "compmode")[index % 2],
                 seconds=index + 1, rel_path=f"a/{index}.mp3", output_sha256="hash")
            for index in range(5)] + [dict(line_id="B-1", speaker="b", variant="base",
                                         seconds=1, rel_path="b/1.mp3", output_sha256="hash")]


class RoundTests(unittest.TestCase):
    def test_deterministic_diverse_and_exhausted(self):
        first = rounds.select_round(items(), round_number=1, per_speaker=2, seed=42)
        self.assertEqual(first, rounds.select_round(list(reversed(items())), round_number=1,
                                                    per_speaker=2, seed=42))
        self.assertEqual({row["variant"] for row in first["selected"] if row["speaker"] == "a"},
                         {"base", "compmode"})
        self.assertEqual(first["exhausted"], {"b": {"requested": 2, "available": 1}})

    def test_never_repeat_offered_including_pending(self):
        corpus = items()
        seen = set()
        for n, expected in ((1, 3), (2, 2), (3, 0)):
            choice = rounds.select_round(corpus, round_number=n, per_speaker=3, seed=11)
            ids = {row["line_id"] for row in choice["selected"]}
            self.assertFalse(ids & seen)
            self.assertEqual(len([id_ for id_ in ids if id_.startswith("A-")]), expected)
            seen |= ids
            corpus = [{**row, "offered": row["line_id"] in seen,
                       "verdict": "ok" if row["line_id"] == "A-0" and row["line_id"] in seen else None}
                      for row in corpus]
        self.assertEqual(len(seen), len(corpus))

    def test_wilson_extremes_and_full_sampling(self):
        verdicts = [dict(line_id=str(i), speaker="a", verdict="ok") for i in range(10)]
        full = rounds.summarise(verdicts)["overall"]
        self.assertEqual(full["sampling_fraction"], 1.0)
        self.assertAlmostEqual(full["interval_95"][0], 0.7224598312333834)
        self.assertAlmostEqual(full["interval_95"][1], 1.0)
        bad = rounds.summarise([{**row, "verdict": "bad"} for row in verdicts])["overall"]
        self.assertAlmostEqual(bad["interval_95"][0], 0.0)
        self.assertAlmostEqual(bad["interval_95"][1], 0.2775401687666166)
        verdicts[0]["verdict"] = None
        self.assertEqual(rounds.summarise(verdicts)["speakers"]["a"]["sampling_fraction"], 0.9)

    def test_tsv_rejects_bad_verdict_duplicate_and_missing_header(self):
        with tempfile.TemporaryDirectory(dir="thirdparty/tmp") as directory:
            path = Path(directory) / "feedback.tsv"
            for body, message in (
                ("date\tspeaker\tline_id\tverdict\tnote\n2026-10-27\ta\tA-0\tmaybe\t\n", "verdict"),
                ("date\tspeaker\tline_id\tverdict\tnote\n2026-10-27\ta\tA-0\tok\t\n"
                 "2026-10-27\ta\tA-0\tbad\t\n", "duplicate"),
                ("date\tspeaker\tline_id\tverdict\n", "header"),
            ):
                path.write_text(body, encoding="utf-8")
                with self.assertRaisesRegex(ValueError, message):
                    rounds.read_verdicts(path)

    def test_roundtrip_and_preserve_reviewed(self):
        with tempfile.TemporaryDirectory(dir="thirdparty/tmp") as directory:
            path = Path(directory) / "round-state.json"
            corpus = items()
            initial = rounds.empty_state()
            selection = rounds.select_round(corpus, round_number=1, per_speaker=2, seed=3)
            state = rounds.add_round(initial, selection, round_number=1, per_speaker=2, seed=3)
            rounds.save_state(path, state)
            self.assertEqual(rounds.load_state(path), state)
            picked = selection["selected"][0]
            verdict = dict(date="2026-10-27", speaker=picked["speaker"],
                           line_id=picked["line_id"], verdict="ok", note="heard")
            state = rounds.ingest_verdicts(state, [verdict])
            rounds.save_state(path, state)
            again = rounds.load_state(path)
            self.assertEqual(again["verdicts"][picked["line_id"]], verdict)
            self.assertEqual(rounds.ingest_verdicts(again, [verdict]), again)
            with self.assertRaisesRegex(ValueError, "already reviewed"):
                rounds.ingest_verdicts(again, [{**verdict, "verdict": "bad"}])
            next_choice = rounds.select_round(
                [{**row, "offered": row["line_id"] in again["offered"]} for row in corpus],
                round_number=2, per_speaker=2, seed=3)
            next_state = rounds.add_round(again, next_choice, round_number=2, per_speaker=2, seed=3)
            self.assertIn(picked["line_id"], next_state["verdicts"])
            self.assertNotIn(picked["line_id"], [r["line_id"] for r in next_choice["selected"]])


if __name__ == "__main__":
    unittest.main()
