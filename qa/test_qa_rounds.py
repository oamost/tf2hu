"""Focused tests for repeat-free production listening rounds."""
from contextlib import redirect_stderr, redirect_stdout
import hashlib
import io
import json
from pathlib import Path
import math
import struct
import tempfile
import unittest
from unittest.mock import patch
import wave

from qa import qa_rounds as rounds


def write_tone(path, *, seconds=0.4, level=8000, silence=0.05):
    rate = 44100
    frames = round(rate * seconds)
    padding = round(rate * silence)
    with wave.open(str(path), "wb") as handle:
        handle.setparams((1, 2, rate, 0, "NONE", "not compressed"))
        handle.writeframes(b"".join(struct.pack("<h", 0 if i < padding or i >= frames - padding
                                               else round(level * math.sin(2 * math.pi * 440 * i / rate)))
                                    for i in range(frames)))


def items():
    return [dict(line_id=f"A-{index}", speaker="a", variant=("base", "compmode")[index % 2],
                 seconds=index + 1, rel_path=f"a/{index}.mp3", output_sha256="hash")
            for index in range(5)] + [dict(line_id="B-1", speaker="b", variant="base",
                                         seconds=1, rel_path="b/1.mp3", output_sha256="hash")]


class RoundTests(unittest.TestCase):
    def test_clean_take_measures_slot_silence_loudness_and_reference(self):
        with tempfile.TemporaryDirectory(dir="thirdparty/tmp") as directory:
            hu, en = Path(directory) / "hu.wav", Path(directory) / "en.wav"
            write_tone(hu)
            write_tone(en)
            measurements, note = rounds.measure_take(hu, en, 0.4)
            self.assertNotIn("error", measurements)
            self.assertAlmostEqual(measurements["hungarian"]["duration_ratio"], 1.0)
            self.assertAlmostEqual(measurements["hungarian"]["leading_silence_s"], 0.05, places=2)
            self.assertAlmostEqual(measurements["hungarian"]["trailing_silence_s"], 0.05, places=2)
            self.assertEqual(measurements["hungarian"]["clipping_ratio"], 0)
            self.assertEqual(measurements["hungarian"]["approx_lufs"],
                             measurements["english"]["approx_lufs"])
            self.assertIn("100%", note)
            self.assertIn("silence 0.05/0.05", note)
            self.assertIn("LUFS", note)

    def test_clipping_and_long_duration_are_visible(self):
        with tempfile.TemporaryDirectory(dir="thirdparty/tmp") as directory:
            hu, en = Path(directory) / "hu.wav", Path(directory) / "en.wav"
            write_tone(hu, seconds=1.2, level=32767)
            write_tone(en)
            measurements, note = rounds.measure_take(hu, en, 0.4)
            self.assertGreater(measurements["hungarian"]["clipping_ratio"], 0)
            self.assertAlmostEqual(measurements["hungarian"]["duration_ratio"], 3)
            self.assertIn("300%", note)
            self.assertIn("clip", note)

    def test_missing_or_unreadable_audio_is_error_not_zero_score(self):
        with tempfile.TemporaryDirectory(dir="thirdparty/tmp") as directory:
            hu, en = Path(directory) / "missing.wav", Path(directory) / "en.wav"
            write_tone(en)
            metrics, note = rounds.measure_take(hu, en, 0.4)
            self.assertIn("error", metrics)
            self.assertNotIn("score", metrics)
            self.assertIn("Hungarian", note)
            self.assertIn("missing", note)
            hu.write_bytes(b"not audio")
            metrics, note = rounds.measure_take(hu, en, 0.4)
            self.assertIn("error", metrics)
            self.assertIn("unreadable", note)
            hu.unlink()
            write_tone(hu)
            en.unlink()
            metrics, note = rounds.measure_take(hu, en, 0.4)
            self.assertIn("error", metrics)
            self.assertIn("English", note)

    def test_cards_legacy_bytes_and_measurement_determinism(self):
        with tempfile.TemporaryDirectory(dir="thirdparty/tmp") as directory:
            root = Path(directory)
            hu, en = root / "hu.wav", root / "en.wav"
            write_tone(hu)
            write_tone(en)
            row = dict(line_id="A-0", speaker="a", variant="base", seconds=0.4,
                       rel_path="a/0.wav", output_sha256=hashlib.sha256(hu.read_bytes()).hexdigest(),
                       english_audio=str(en), hungarian_audio=str(hu),
                       english_text="hello", hungarian_text="szia")
            args = ["--ledger", str(root / "unused.json"), "--root", str(root / "rounds"),
                    "--round", "1", "--per-speaker", "1", "--seed", "42"]
            with patch.object(rounds, "ledger_items", return_value=[row]), redirect_stdout(io.StringIO()):
                self.assertEqual(rounds.main(args), 0)
            cards = root / "rounds" / "round-1-cards.json"
            original = cards.read_bytes()
            expected = [{"id": "A-0", "speaker": "a", "kind": "base",
                         "english_audio": str(en), "hungarian_audio": str(hu),
                         "english_text": "hello", "hungarian_text": "szia"}]
            self.assertEqual(original, (json.dumps(expected, indent=2, sort_keys=True) + "\n").encode())
            with patch.object(rounds, "ledger_items", return_value=[row]), redirect_stdout(io.StringIO()):
                self.assertEqual(rounds.main(args), 0)
            self.assertEqual(cards.read_bytes(), original)
            # Separate root, identical audio: published notes and all other card bytes repeat.
            measured_args = args[:3] + [str(root / "measured")] + args[4:] + ["--measure"]
            with patch.object(rounds, "ledger_items", return_value=[row]), redirect_stdout(io.StringIO()):
                self.assertEqual(rounds.main(measured_args), 0)
            measured = root / "measured" / "round-1-cards.json"
            first = measured.read_bytes()
            self.assertIn("LUFS", json.loads(first)[0]["notes"])
            with patch.object(rounds, "ledger_items", return_value=[row]), redirect_stdout(io.StringIO()):
                self.assertEqual(rounds.main(measured_args), 0)
            self.assertEqual(measured.read_bytes(), first)

    def test_missing_take_still_fails_under_measure(self):
        with tempfile.TemporaryDirectory(dir="thirdparty/tmp") as directory:
            root = Path(directory)
            english = root / "input" / "sound" / "vo" / "a" / "0.wav"
            english.parent.mkdir(parents=True)
            write_tone(english)
            ledger = root / "ledger.json"
            ledger.write_text(json.dumps({"a": {"A-0": {
                "rel_path": "a/0.wav", "seconds": 0.4, "variant": "base",
                "output_sha256": "prior-hash", "english": "hello", "hungarian": "szia"
            }}}), encoding="utf-8")
            args = ["--ledger", str(ledger), "--root", str(root / "rounds"),
                    "--round", "1", "--per-speaker", "1", "--seed", "42", "--measure",
                    "--input-root", str(root / "input"), "--output-root", str(root / "output")]
            # Measuring must not turn an absent production take into a listenable
            # card: a missing take is a pipeline defect, not a QA observation.
            with self.assertRaises(SystemExit) as raised, redirect_stdout(io.StringIO()), \
                    redirect_stderr(io.StringIO()):
                rounds.main(args)
            self.assertEqual(raised.exception.code, 1)
            self.assertFalse((root / "rounds" / "round-1-cards.json").exists())

    def test_unreadable_but_present_take_becomes_an_error_note(self):
        with tempfile.TemporaryDirectory(dir="thirdparty/tmp") as directory:
            root = Path(directory)
            english = root / "input" / "sound" / "vo" / "a" / "0.wav"
            english.parent.mkdir(parents=True)
            write_tone(english)
            take = root / "output" / "sound" / "vo" / "a" / "0.wav"
            take.parent.mkdir(parents=True)
            take.write_bytes(b"not audio at all")
            ledger = root / "ledger.json"
            ledger.write_text(json.dumps({"a": {"A-0": {
                "rel_path": "a/0.wav", "seconds": 0.4, "variant": "base",
                "output_sha256": hashlib.sha256(b"not audio at all").hexdigest(),
                "english": "hello", "hungarian": "szia"
            }}}), encoding="utf-8")
            args = ["--ledger", str(ledger), "--root", str(root / "rounds"),
                    "--round", "1", "--per-speaker", "1", "--seed", "42", "--measure",
                    "--input-root", str(root / "input"), "--output-root", str(root / "output")]
            with redirect_stdout(io.StringIO()):
                self.assertEqual(rounds.main(args), 0)
            cards = json.loads((root / "rounds" / "round-1-cards.json").read_text())
            self.assertEqual(len(cards), 1)
            self.assertIn("Audio measurement error", cards[0]["notes"])
            self.assertNotIn("score", cards[0])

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
