"""Synthetic, filesystem-backed translation-package integrity checks."""

import contextlib
import io
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from qa import verify_packages


class VerifyPackagesTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(dir="thirdparty/tmp")
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.packages = self.root / "packages"
        self.packages.mkdir()
        self.lines = self.root / "lines.tsv"
        self.lines.write_text(
            "id\tspeaker\tverdict\n"
            "scout/a.wav\tscout\ttranslate\n"
            "scout/b.wav\tscout\tcheck\n"
            "scout/laugh.wav\tscout\tcarry\n"
            "spy/c.wav\tspy\ttranslate\n"
            "heavy/laugh.wav\theavy\tcarry\n", encoding="utf-8")
        self.installed = {"scout/a.wav", "scout/b.wav", "scout/laugh.wav",
                          "spy/c.wav", "heavy/laugh.wav"}

    def package(self, speaker, pairs):
        directory = self.packages / speaker
        directory.mkdir()
        (directory / "prompt.md").write_text("prompt\n", encoding="utf-8")
        (directory / "lines.md").write_text(
            "## 6. Lines\n" + "".join(
                f"{line_id} | 1.00 | 4 | Hello | calm | context\n"
                for line_id, _ in pairs), encoding="utf-8")
        (directory / "ids.tsv").write_text(
            "id\tpath\n" + "".join(f"{line_id}\t{path}\n"
                                   for line_id, path in pairs), encoding="utf-8")

    def check(self):
        output = io.StringIO()
        with (patch.object(verify_packages, "PACKAGES", os.fspath(self.packages)),
              patch.object(verify_packages, "LINES", os.fspath(self.lines)),
              patch.object(verify_packages, "installed", return_value=self.installed),
              contextlib.redirect_stdout(output)):
            status = verify_packages.main()
        return status, output.getvalue()

    def test_valid_packages_do_not_require_carry_only_speaker(self):
        self.package("scout", [("SCOUT-0001", "scout/a.wav"),
                               ("SCOUT-0002", "scout/b.wav")])
        self.package("spy", [("SPY-0001", "spy/c.wav")])
        status, output = self.check()
        self.assertEqual(status, 0, output)
        self.assertIn("PASS", output)

    def test_missing_entire_expected_speaker_package_fails(self):
        self.package("scout", [("SCOUT-0001", "scout/a.wav"),
                               ("SCOUT-0002", "scout/b.wav")])
        status, output = self.check()
        self.assertEqual(status, 1, output)
        self.assertIn("spy", output)
        self.assertIn("missing", output)

    def test_installed_replacement_of_canonical_path_fails(self):
        self.package("scout", [("SCOUT-0001", "scout/a.wav"),
                               ("SCOUT-0002", "scout/laugh.wav")])
        self.package("spy", [("SPY-0001", "spy/c.wav")])
        status, output = self.check()
        self.assertEqual(status, 1, output)
        self.assertIn("scout", output)
        self.assertIn("scout/b.wav", output)

    def test_wrong_speaker_installed_path_fails(self):
        self.package("scout", [("SCOUT-0001", "scout/a.wav"),
                               ("SCOUT-0002", "spy/c.wav")])
        self.package("spy", [("SPY-0001", "spy/c.wav")])
        status, output = self.check()
        self.assertEqual(status, 1, output)
        self.assertIn("scout/b.wav", output)

    def test_duplicate_path_replacing_canonical_path_fails(self):
        self.package("scout", [("SCOUT-0001", "scout/a.wav"),
                               ("SCOUT-0002", "scout/a.wav")])
        self.package("spy", [("SPY-0001", "spy/c.wav")])
        status, output = self.check()
        self.assertEqual(status, 1, output)
        self.assertIn("scout/b.wav", output)

    def test_existing_mismatched_ids_and_extra_directory_still_fail(self):
        self.package("scout", [("SCOUT-0001", "scout/a.wav"),
                               ("SCOUT-0002", "scout/b.wav")])
        self.package("spy", [("SPY-0001", "spy/c.wav")])
        (self.packages / "scout" / "ids.tsv").write_text(
            "id\tpath\nSCOUT-0002\tscout/a.wav\nSCOUT-0001\tscout/b.wav\n",
            encoding="utf-8")
        status, output = self.check()
        self.assertEqual(status, 1, output)
        self.assertIn("ids do not match", output)

        (self.packages / "extra").mkdir()
        status, output = self.check()
        self.assertEqual(status, 1, output)
        self.assertIn("extra: missing", output)


if __name__ == "__main__":
    unittest.main()
