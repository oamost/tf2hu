"""Offline tests for the static listening page generator."""

from __future__ import annotations

import json
from pathlib import Path
import tempfile
import unittest

from qa import listening_page


ROOT = Path(__file__).resolve().parents[1]


def sample_item(**overrides):
    item = {"id": "L1", "speaker": "unit", "kind": "question",
            "english_audio": str(ROOT / "input/sound/vo/announcer_alert.mp3"),
            "hungarian_audio": str(ROOT / "bin/staging/unit/L1.wav"),
            "english_text": "Alert!", "hungarian_text": "Riadó!"}
    item.update(overrides)
    return item


class ListeningPageTests(unittest.TestCase):
    def temp_dir(self):
        return tempfile.TemporaryDirectory(dir=ROOT / "bin/staging")

    def test_audio_paths_are_rewritten_relative_to_the_page(self):
        with self.temp_dir() as directory:
            page = Path(directory) / "listen.html"
            text = listening_page.build_html([sample_item()], title="T",
                                             base_dir=page.parent)
        self.assertIn('src="../../../input/sound/vo/announcer_alert.mp3"', text)
        self.assertIn('src="../unit/L1.wav"', text)

    def test_text_and_attributes_are_escaped(self):
        item = sample_item(id='L"1', hungarian_text="<script>alert(1)</script> & kész")
        text = listening_page.build_html([item], title="T", base_dir=ROOT)
        self.assertNotIn("<script>alert(1)</script>", text)
        self.assertIn("&lt;script&gt;alert(1)&lt;/script&gt; &amp; kész", text)
        self.assertIn('data-id="L&quot;1"', text)

    def test_each_item_yields_one_pair_of_players(self):
        items = [sample_item(id="L1"), sample_item(id="L2", speaker="other")]
        text = listening_page.build_html(items, title="T", base_dir=ROOT)
        self.assertEqual(text.count("<audio "), 4)
        self.assertEqual(text.count('class="line"'), 2)

    def test_rejects_empty_manifest_and_missing_fields(self):
        with self.assertRaisesRegex(ValueError, "at least one item"):
            listening_page.build_html([], title="T", base_dir=ROOT)
        with self.assertRaisesRegex(ValueError, "required fields"):
            listening_page.build_html([{"id": "L1"}], title="T", base_dir=ROOT)

    def test_audio_far_from_the_page_gets_a_climbing_relative_path(self):
        with self.temp_dir() as directory:
            text = listening_page.build_html([sample_item()], title="T",
                                             base_dir=directory)
        self.assertIn('src="../../../input/sound/vo/announcer_alert.mp3"', text)

    def test_cli_writes_the_page_and_checks_files(self):
        with self.temp_dir() as directory:
            root = Path(directory)
            wav = root / "hu.wav"
            wav.write_bytes(b"RIFF")
            manifest = root / "items.json"
            manifest.write_text(json.dumps([sample_item(hungarian_audio=str(wav))]))
            output = root / "page.html"
            self.assertEqual(listening_page.main(["--items", str(manifest),
                                                  "--output", str(output),
                                                  "--title", "T", "--check-files"]), 0)
            self.assertTrue(output.is_file())
            self.assertIn("Riadó!", output.read_text(encoding="utf-8"))

    def test_cli_fails_when_a_checked_file_is_missing(self):
        with self.temp_dir() as directory:
            root = Path(directory)
            manifest = root / "items.json"
            manifest.write_text(json.dumps([sample_item(hungarian_audio=str(root / "gone.wav"))]))
            self.assertEqual(listening_page.main(["--items", str(manifest),
                                                  "--output", str(root / "page.html"),
                                                  "--check-files"]), 1)


if __name__ == "__main__":
    unittest.main()
