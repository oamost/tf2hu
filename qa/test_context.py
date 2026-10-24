"""Regression checks for evidence-scoped situation and delivery resolution."""

import unittest

from mapping.context import resolve


class ContextTests(unittest.TestCase):
    def test_outro_event_preserves_transcript_delivery(self):
        for number in (6, 7):
            with self.subTest(number=number):
                situation, delivery, source = resolve(
                    f"halloween_bombinomicon/sf13_bcon_misc{number:02}.mp3",
                    "laughing")
                self.assertIn("outro", situation)
                self.assertEqual(source, "soundscript")
                self.assertIn("laughing", delivery)

    def test_event_override_does_not_match_unrelated_directory(self):
        _, _, source = resolve("unrelated/sf13_bcon_misc06.mp3")
        self.assertNotEqual(source, "soundscript")


if __name__ == "__main__":
    unittest.main()
