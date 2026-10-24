"""Carry-over must preserve source bytes without touching other outputs."""

from pathlib import Path
import tempfile
import unittest
import zlib

try:
    from mapping.carry_audio import carry_one
except ModuleNotFoundError:
    carry_one = None


class CarryAudioTests(unittest.TestCase):
    def setUp(self):
        self.assertIsNotNone(carry_one, "the carry-over implementation is missing")
        self.temp = tempfile.TemporaryDirectory(dir="thirdparty/tmp")
        self.addCleanup(self.temp.cleanup)
        root = Path(self.temp.name)
        self.options = dict(input_root=root / "input", output_root=root / "output",
                            staging_root=root / "staging")
        self.relative = "sound/vo/wordless.wav"
        self.data = b"pristine original audio fixture\x00\xff"
        self.source = self.options["input_root"] / self.relative
        self.target = self.options["output_root"] / self.relative
        self.source.parent.mkdir(parents=True)
        self.source.write_bytes(self.data)
        self.crc = zlib.crc32(self.data)

    def carry(self, **options):
        return carry_one(self.relative, len(self.data), self.crc,
                         **self.options, **options)

    def test_copies_original_bytes_and_leaves_source_and_other_outputs_alone(self):
        other = self.options["output_root"] / "sound/vo/translated.mp3"
        other.parent.mkdir(parents=True)
        other.write_bytes(b"existing Hungarian synthesis")
        self.assertEqual(self.carry(), "copied")
        self.assertEqual(self.target.read_bytes(), self.data)
        self.assertEqual(self.source.read_bytes(), self.data)
        self.assertEqual(other.read_bytes(), b"existing Hungarian synthesis")
        self.assertFalse((self.options["staging_root"] / self.relative).exists())

    def test_correct_existing_target_is_not_rewritten(self):
        self.carry()
        before = self.target.stat().st_mtime_ns
        self.assertEqual(self.carry(), "kept")
        self.assertEqual(self.target.stat().st_mtime_ns, before)

    def test_corrupt_source_is_rejected_before_touching_existing_output(self):
        self.target.parent.mkdir(parents=True)
        self.target.write_bytes(b"previous good output")
        self.source.write_bytes(b"corrupt source")
        with self.assertRaises(ValueError):
            self.carry()
        self.assertEqual(self.target.read_bytes(), b"previous good output")

    def test_verify_does_not_create_or_repair_targets(self):
        with self.assertRaises(FileNotFoundError):
            self.carry(verify=True)
        self.assertFalse(self.target.exists())
        self.target.parent.mkdir(parents=True)
        self.target.write_bytes(b"bad")
        with self.assertRaises(ValueError):
            self.carry(verify=True)
        self.assertEqual(self.target.read_bytes(), b"bad")

    def test_wrong_existing_output_is_replaced_and_then_verifies(self):
        self.target.parent.mkdir(parents=True)
        self.target.write_bytes(b"bad")
        self.assertEqual(self.carry(), "copied")
        self.assertEqual(self.carry(verify=True), "kept")
        self.assertEqual(self.target.read_bytes(), self.data)

    def test_paths_cannot_escape_the_owned_roots(self):
        for relative in ("../escape.wav", "/absolute.wav", "sound/../escape.wav"):
            with self.subTest(relative=relative):
                with self.assertRaises(ValueError):
                    carry_one(relative, len(self.data), self.crc, **self.options)


if __name__ == "__main__":
    unittest.main()
