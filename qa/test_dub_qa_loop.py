from __future__ import annotations

from array import array
from pathlib import Path
import math
import os
import tempfile
import unittest
import wave
from types import SimpleNamespace

from qa import dub_qa_loop


ROOT = Path(__file__).resolve().parents[1]


def write_wav(path: Path, samples: list[int], rate: int = 44100) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(rate)
        handle.writeframes(array("h", samples).tobytes())


def tone(frequency: int, amplitude: int = 7000) -> list[int]:
    return [int(amplitude * (math.sin(2 * math.pi * frequency * i / 44100)
                        + 0.35 * math.sin(2 * math.pi * frequency * 2 * i / 44100)))
            for i in range(44100)]


class DubQaLoopTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory(dir=ROOT / "bin/staging")
        self.root = Path(self.temp.name)

    def tearDown(self) -> None:
        self.temp.cleanup()

    def entry(self, rel_path: str, *, verdict: str = "translate", speaker: str = "scout",
              input_samples: list[int] | None = None, output_samples: list[int] | None = None):
        source = self.root / "input" / rel_path
        output = self.root / "output" / rel_path
        write_wav(source, input_samples if input_samples is not None else tone(220))
        if output_samples is not None:
            write_wav(output, output_samples)
        return SimpleNamespace(rel_path=rel_path, line_id=Path(rel_path).stem.upper(),
                               speaker=speaker, input_path=source, output_path=output,
                               container="wav", seconds=1.0, verdict=verdict)

    def test_coverage_complete_and_deleted_output_is_pending(self):
        entry = self.entry("healthy.wav", output_samples=tone(220))
        os.utime(entry.output_path, (1, 1))
        complete = dub_qa_loop.coverage_proof([entry])
        self.assertTrue(complete["complete"])
        self.assertEqual((complete["carried"], complete["synthesized"], complete["pending"]),
                         (0, 1, 0))
        entry.output_path.unlink()
        missing = dub_qa_loop.coverage_proof([entry])
        self.assertFalse(missing["complete"])
        self.assertEqual(missing["pending_rel_paths"], ["healthy.wav"])

    def test_scoring_and_retake_adjustments(self):
        healthy = self.entry("healthy.wav", output_samples=tone(220))
        bad = self.entry("silent.wav", speaker="heavy", output_samples=[0] * 44100)
        report = dub_qa_loop.score_corpus([healthy, bad], grace_seconds=0)
        self.assertEqual(report["pass"], 1)
        self.assertEqual(report["fail"], 1)
        rows = dub_qa_loop.build_retake_manifest(report)
        self.assertEqual([row["rel_path"] for row in rows], ["silent.wav"])
        self.assertTrue(rows[0]["adjustments"])

    def test_grace_window_pending_then_finished(self):
        entry = self.entry("recent.wav", output_samples=tone(220))
        now = entry.output_path.stat().st_mtime + 1
        self.assertEqual(dub_qa_loop.scan_outputs([entry], grace_seconds=120, now=now)["pending"], 1)
        self.assertEqual(dub_qa_loop.scan_outputs([entry], grace_seconds=0, now=now)["synthesized"], 1)

    def test_coverage_requires_nonempty_regular_output_for_mapped_verdicts(self):
        translated = self.entry("directory.wav", verdict="translate")
        translated.output_path.mkdir(parents=True)
        zero = self.entry("zero.wav", verdict="translate")
        zero.output_path.parent.mkdir(parents=True, exist_ok=True)
        zero.output_path.touch()
        unknown = self.entry("unknown.wav", verdict="mystery")
        unknown.output_path.parent.mkdir(parents=True, exist_ok=True)
        unknown.output_path.write_bytes(b"present")

        report = dub_qa_loop.coverage_proof([translated, zero, unknown])

        self.assertFalse(report["complete"])
        self.assertEqual(report["pending_rel_paths"], ["directory.wav", "zero.wav", "unknown.wav"])
        self.assertEqual(report["missing_synthesized"], ["directory.wav", "zero.wav"])

    def test_missing_translated_output_is_not_complete_but_drop_needs_no_output(self):
        missing = self.entry("missing.wav", verdict="translate")
        dropped = self.entry("dropped.wav", verdict="drop")

        report = dub_qa_loop.coverage_proof([missing, dropped])

        self.assertFalse(report["complete"])
        self.assertEqual(report["missing_synthesized"], ["missing.wav"])
        self.assertEqual(report["pending_rel_paths"], ["missing.wav"])
        self.assertEqual(report["dropped"], 1)

    def test_symlink_output_is_not_a_regular_finished_file(self):
        entry = self.entry("link.wav", verdict="translate")
        target = self.root / "target.wav"
        target.write_bytes(b"audio")
        entry.output_path.parent.mkdir(parents=True, exist_ok=True)
        entry.output_path.symlink_to(target)

        report = dub_qa_loop.coverage_proof([entry])

        self.assertFalse(report["complete"])
        self.assertEqual(report["pending_rel_paths"], ["link.wav"])

    def test_carried_byte_mismatch_is_reported(self):
        entry = self.entry("carry.wav", verdict="carry", output_samples=tone(440))
        os.utime(entry.output_path, (1, 1))
        report = dub_qa_loop.coverage_proof([entry])
        self.assertEqual(report["carried_mismatch"], ["carry.wav"])

    def test_retake_tsv_round_trip_and_atomic_cleanup(self):
        rows = [{"line_id": "A1", "rel_path": "a.wav", "speaker": "scout",
                 "verdict": "fail", "score": 0.0, "issues": ["silent audio"],
                 "adjustments": {"regenerate": True}}]
        path = self.root / "retakes.tsv"
        dub_qa_loop.write_retake_tsv(rows, path)
        self.assertEqual(dub_qa_loop.load_retake_tsv(path), rows)
        self.assertFalse(path.with_name(path.name + ".staging").exists())

    def test_speaker_continuity_flags_drifting_clip(self):
        entries = [self.entry(f"{index}.wav", output_samples=tone(frequency))
                   for index, frequency in enumerate((220, 220, 2800))]
        for entry in entries:
            os.utime(entry.output_path, (1, 1))
        report = dub_qa_loop.speaker_continuity_report(entries)
        self.assertFalse(report["passed"])
        self.assertFalse(report["by_speaker"]["scout"]["passed"])


if __name__ == "__main__":
    unittest.main()
