"""Synthetic, source-free selection contract for the T3.9 reference list."""

import unittest

from mapping import spike_samples
from mapping.roster import SPEAKERS
from mapping.text_sources import TextRecord


class SpikeSamplesTests(unittest.TestCase):
    def test_deterministic_unique_roles_and_longest_remaining_duration(self):
        records = {
            "scout/statement.mp3": TextRecord("We have a plan.", "repo"),
            "scout/question.mp3": TextRecord("What is the plan?", "repo"),
            "scout/attack01.mp3": TextRecord("Get moving!", "repo"),
            "scout/laugh01.mp3": TextRecord("(Laughs)", "repo"),
            "scout/long01.mp3": TextRecord("This is a longer line.", "repo"),
            "scout/long02.mp3": TextRecord("Short words.", "repo"),
        }
        duration = {path: (9 if "long02" in path else 4 if "long01" in path else 1)
                    for path in records}
        # A simple filename classifier only owns real TF2-style prefixes.
        records = {path.replace("scout/", "scout_"): rec for path, rec in records.items()}
        duration = {path.replace("scout/", "scout_"): sec for path, sec in duration.items()}
        first, _ = spike_samples.select(records, duration, owners=("scout",))
        second, _ = spike_samples.select(dict(reversed(list(records.items()))), duration,
                                         owners=("scout",))
        self.assertEqual(first, second)
        self.assertEqual([row.role for row in first],
                         ["question", "plain_statement", "yell_battlecry", "laugh_nonverbal", "longline"])
        self.assertEqual(len({row.id for row in first}), 5)
        self.assertEqual(first[-1].id, "scout_long02.mp3")
        self.assertIn("duration", first[-1].evidence)

    def test_sparse_nonverbal_owner_and_unknown_evidence_not_invented(self):
        records = {
            "bot_worker/tinybot_takedamage_01.mp3": TextRecord("", "unresolved"),
            "pyro_laugh01.mp3": TextRecord("(muffled laugh)", "repo"),
            "pyro_question01.mp3": TextRecord("Heh thubba wohha?", "repo"),
            "pyro_statement01.mp3": TextRecord("Heh dum dummad.", "repo"),
            "scout_unknown.mp3": TextRecord("What's up?", "asr"),
        }
        durations = {id: 1.0 for id in records}
        rows, missing = spike_samples.select(records, durations,
                                             owners=("bot_worker", "pyro", "scout"))
        self.assertEqual([(r.speaker, r.role) for r in rows],
                         [("bot_worker", "laugh_nonverbal"), ("pyro", "laugh_nonverbal")])
        self.assertEqual(missing["bot_worker"],
                         ("question", "plain_statement", "yell_battlecry", "longline"))
        self.assertEqual(len(missing["scout"]), 5)
        self.assertIn("question", missing["pyro"])
        self.assertIn("plain_statement", missing["pyro"])
        self.assertNotIn("What's up?", str(rows))

    def test_wordless_bosses_never_get_spoken_candidate_roles(self):
        records = {
            "halloween_boss/knight_attack01.mp3": TextRecord("An old false transcript?", "repo"),
            "halloween_boss/knight_idle01.mp3": TextRecord("This is several words.", "repo"),
            "halloween_eyeball/eyeball01.mp3": TextRecord("An old false transcript?", "repo"),
            "halloween_eyeball/eyeball02.mp3": TextRecord("This is several words.", "repo"),
        }
        rows, missing = spike_samples.select(records, dict.fromkeys(records, 1.0),
                                             owners=("hhh", "monoculus"))
        self.assertFalse(any(row.role in {"question", "plain_statement", "longline"}
                             for row in rows))
        for owner in ("hhh", "monoculus"):
            self.assertTrue({"question", "plain_statement", "longline"} <= set(missing[owner]))

    def test_all_current_owners_with_sparse_profiles_and_sfx_excluded(self):
        named = {"administrator": "announcer_laugh01.mp3",
                 "pauling": "pauling/plng_laugh01.mp3",
                 "merasmus": "halloween_merasmus/sf14_merasmus_laugh01.mp3",
                 "redmond": "halloween_mann_brothers/sf13_redmond_laugh01.mp3",
                 "blutarch": "halloween_mann_brothers/sf13_blutarch_laugh01.mp3",
                 "mann_brothers": "halloween_mann_brothers/sf13_mannbros_laugh01.mp3",
                 "bombinomicon": "halloween_bombinomicon/sf13_bcon_laugh01.mp3",
                 "hhh": "halloween_boss/knight_laugh01.mp3",
                 "wheatley": "items/wheatley_sapper/wheatley_laugh01.mp3"}
        records = {named.get(owner, f"{owner}_laugh01.mp3"): TextRecord("(laughing)", "repo")
                   for owner in SPEAKERS if owner not in {"bot_worker", "monoculus"}}
        records["bot_worker/tinybot_takedamage_01.mp3"] = TextRecord("", "unresolved")
        records["halloween_eyeball/eyeball_laugh01.mp3"] = TextRecord("(laugh)", "repo")
        records["whistle_01.mp3"] = TextRecord("(whistle)", "repo")
        duration = {id: 1 for id in records}
        rows, _ = spike_samples.select(records, duration)
        self.assertEqual({r.speaker for r in rows}, set(SPEAKERS))
        self.assertNotIn("sfx", {r.speaker for r in rows})

    def test_pure_laugh_precedes_a_spoken_line_with_incidental_laughter(self):
        records = {
            "scout_a01.mp3": TextRecord("Hello there. (laughs)", "repo"),
            "scout_laugh02.mp3": TextRecord("(laughs)", "repo"),
        }
        rows, _ = spike_samples.select(records, dict.fromkeys(records, 2.0), owners=("scout",))
        self.assertEqual(next(r.id for r in rows if r.role == "laugh_nonverbal"),
                          "scout_laugh02.mp3")

    def test_explicit_robot_gurgle_precedes_worded_pain_clip(self):
        records = {
            "bot_worker/tinybot_death_02.mp3": TextRecord("(gurgling noise)", "wiki_caption"),
            "bot_worker/tinybot_takedamage_01.mp3": TextRecord("Oww.", "wiki_caption"),
        }
        rows, _ = spike_samples.select(records, dict.fromkeys(records, 1.0),
                                       owners=("bot_worker",))
        self.assertEqual(next(r.id for r in rows if r.role == "laugh_nonverbal"),
                          "bot_worker/tinybot_death_02.mp3")


if __name__ == "__main__":
    unittest.main()
