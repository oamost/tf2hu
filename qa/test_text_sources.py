"""Regression checks for source precedence in voice text resolution."""

import io
import unittest
from unittest.mock import patch

from mapping import text_sources
from mapping.build_lines import classify_verdict


class TextSourceTests(unittest.TestCase):
    def resolve(self, paths, repo=None, phoneme=None, events=None, asr=None):
        with (patch.object(text_sources, "inventory", return_value=paths),
              patch.object(text_sources, "_repo_transcripts", return_value=repo or {}),
              patch.object(text_sources, "_phoneme_text", return_value=phoneme or {}),
              patch.object(text_sources, "_voice_events", return_value=events or {}),
              patch.object(text_sources, "_asr_transcripts", return_value=asr or {})):
            return text_sources.load()

    def test_disagreeing_twins_use_accepted_asr_for_clip(self):
        target = "scout_mvm_m_hello01.mp3"
        records = self.resolve(
            [target, "scout_hello01.mp3", "scout_m_hello01.mp3"],
            repo={"scout_hello01.mp3": {"transcript": "One!"},
                  "scout_m_hello01.mp3": {"transcript": "Two!"}},
            asr={target: "The clip says hello."})
        self.assertEqual((records[target].text, records[target].source),
                         ("The clip says hello.", "asr"))
        self.assertEqual(classify_verdict("scout", records[target], records[target].text),
                         "check")

    def test_disagreeing_twins_without_accepted_asr_stay_ambiguous(self):
        target = "scout_mvm_m_hello01.mp3"
        records = self.resolve(
            [target, "scout_hello01.mp3", "scout_m_hello01.mp3"],
            repo={"scout_hello01.mp3": {"transcript": "One!"},
                  "scout_m_hello01.mp3": {"transcript": "Two!"}})
        self.assertEqual((records[target].text, records[target].source), ("", "ambiguous"))

    def test_disagreeing_event_candidates_use_accepted_asr_for_clip(self):
        target = "soldier_mvm_call01.mp3"
        records = self.resolve(
            [target],
            repo={"soldier_call01.mp3": {"transcript": "Attack!"},
                  "soldier_call02.mp3": {"transcript": "Retreat!"}},
            events={"soldier.mvm_call": ["vo/" + target],
                    "soldier.call": ["vo/soldier_call01.mp3", "vo/soldier_call02.mp3"]},
            asr={target: "Hold the line."})
        self.assertEqual((records[target].text, records[target].source),
                         ("Hold the line.", "asr"))

    def test_ambiguous_candidates_without_accepted_asr_stay_ambiguous(self):
        target = "soldier_mvm_call01.mp3"
        records = self.resolve(
            [target],
            repo={"soldier_call01.mp3": {"transcript": "Attack!"},
                  "soldier_call02.mp3": {"transcript": "Retreat!"}},
            events={"soldier.mvm_call": ["vo/" + target],
                    "soldier.call": ["vo/soldier_call01.mp3", "vo/soldier_call02.mp3"]})
        self.assertEqual((records[target].text, records[target].source), ("", "ambiguous"))

    def test_curated_phoneme_twin_and_unambiguous_event_outrank_asr(self):
        targets = ["medic_call01.mp3", "medic_call02.mp3",
                   "medic_mvm_call03.mp3", "medic_mvm_call04.mp3"]
        records = self.resolve(
            targets + ["medic_call03.mp3"],
            repo={"medic_call01.mp3": {"transcript": "Curated."},
                  "medic_call03.mp3": {"transcript": "Twin."},
                  "medic_call04.mp3": {"transcript": "Event."}},
            phoneme={"medic_call02.mp3": "Phonetic."},
            events={"medic.mvm_call": ["vo/medic_mvm_call04.mp3"],
                    "medic.call": ["vo/medic_call04.mp3"]},
            asr={target: "Incorrect ASR." for target in targets})
        self.assertEqual([(records[path].text, records[path].source) for path in targets],
                         [("Curated.", "repo"), ("Phonetic.", "phoneme"),
                          ("Twin.", "repo_via_twin"), ("Event.", "repo_via_event")])

    def test_asr_reader_excludes_unsure_wordless_and_empty_transcripts(self):
        data = ("id\ttranscript\tverdict_hint\n"
                "a.mp3\tMaybe words\tunsure\n"
                "b.mp3\tNoise\twordless\n"
                "c.mp3\t  \twords\n"
                "d.mp3\t  Spoken words.  \twords\n")
        with (patch.object(text_sources.os.path, "exists", return_value=True),
              patch("builtins.open", return_value=io.StringIO(data))):
            self.assertEqual(text_sources._asr_transcripts(), {"d.mp3": "Spoken words."})


if __name__ == "__main__":
    unittest.main()
