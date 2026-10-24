import unittest

import qa.asr as transcribe
from qa.asr import verdict


class VerdictTest(unittest.TestCase):
    def test_agreement_on_words(self):
        self.assertEqual(verdict("Alert!", "Alert!", "announcer_alert.mp3")[0], "words")

    def test_empty_nonverbal_cue(self):
        self.assertEqual(verdict("", "", "scout_laugh01.mp3")[0], "wordless")

    def test_conflicting_word_and_silence_is_uncertain(self):
        self.assertEqual(verdict("Help!", "", "scout_pain01.mp3")[0], "unsure")

    def test_empty_without_cue_is_uncertain(self):
        self.assertEqual(verdict("", "", "scout_generic01.mp3")[0], "unsure")

    def test_two_unrelated_decodings_are_uncertain(self):
        self.assertEqual(verdict("Hello there", "Goodbye now", "scout_generic01.mp3")[0], "unsure")

    def test_muffled_pyro_decoding_is_uncertain(self):
        self.assertEqual(verdict("Hello!", "Hello!", "taunts/pyro/pyro_trade_06.mp3")[0], "unsure")

    def test_snoring_with_both_decodings_empty_is_wordless(self):
        self.assertEqual(verdict("", "", "demoman_snore1.mp3")[0], "wordless")

    def test_words_in_nonverbal_filename_require_listening(self):
        self.assertEqual(verdict("Ha ha!", "Ha ha!", "engineer_laugh01.mp3")[0], "unsure")

    def test_sudden_death_is_spoken_context_not_death_sound(self):
        self.assertEqual(verdict("Prepare for sudden death.", "Prepare for sudden death.",
                                 "announcer_failed_prepare_sudden_death.mp3")[0], "words")

    def test_warcry_filename_does_not_override_clear_spoken_words(self):
        self.assertEqual(verdict("Sound off if you love freedom, maggot!",
                                 "Sound off if you love freedom, maggot!",
                                 "soldier_tank_warcry_08.wav")[0], "words")

    def test_originally_unresolved_reclassified_ids_are_kept(self):
        rows = [{'id': 'a.mp3', 'verdict': 'asr'}, {'id': 'b.wav', 'verdict': 'translate'}]
        self.assertTrue(hasattr(transcribe, 'select_ids'))
        self.assertEqual(transcribe.select_ids(rows, ['b.wav']), ['a.mp3', 'b.wav'])


if __name__ == "__main__":
    unittest.main()
