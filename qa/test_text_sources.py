"""Regression checks for source precedence in voice text resolution."""

import io
import hashlib
import unittest
from unittest.mock import patch

from mapping import text_sources
from mapping.build_lines import classify_verdict
from mapping.context import split_annotation
from mapping.roster import PROFILES


class TextSourceTests(unittest.TestCase):
    def test_robot_marker_before_number_preserves_extension_and_identity(self):
        for extension in ("mp3", "wav"):
            with self.subTest(extension=extension):
                variants = text_sources._marker_twins(
                    f"mvm/norm/engineer_mvm_dominationengineer_mvm01.{extension}")
                self.assertIn(f"engineer_dominationengineer01.{extension}", variants)
                self.assertNotIn(f"engineer_dominationengineer02.{extension}", variants)
                self.assertTrue(all(path.endswith(f".{extension}") for path in variants))

    def test_robot_repeated_marker_uses_exact_repo_twin_before_wrong_asr(self):
        target = "mvm/norm/engineer_mvm_dominationengineer_mvm06.mp3"
        donor = "engineer_dominationengineer06.mp3"
        records = self.resolve(
            [target, donor],
            repo={donor: {"transcript": "I'm wolverine-mean, you son of a bitch!"}},
            asr={target: "I'm all over being mean, you son of a bitch."})
        self.assertEqual((records[target].text, records[target].source),
                         ("I'm wolverine-mean, you son of a bitch!", "repo_via_twin"))

    def resolve(self, paths, repo=None, phoneme=None, events=None, asr=None,
                  reviews=None, aliases=None, audio=None, public=None):
        with (patch.object(text_sources, "inventory", return_value=paths),
              patch.object(text_sources, "_repo_transcripts", return_value=repo or {}),
              patch.object(text_sources, "_phoneme_text", return_value=phoneme or {}),
              patch.object(text_sources, "_voice_events", return_value=events or {}),
               patch.object(text_sources, "_asr_transcripts", return_value=asr or {}),
               patch.object(text_sources, "_public_transcripts", return_value=public or {}),
               patch.object(text_sources, "_voice_reviews", return_value=reviews or {}),
               patch.object(text_sources, "_audio_aliases", return_value=aliases or {}),
               patch.object(text_sources, "_audio_bytes", side_effect=(audio or {}).get)):
            return text_sources.load()

    def test_public_caption_beats_phoneme_and_wrong_asr_only_on_exact_target(self):
        target = "bot_worker/tinybot_crosspaths_03.mp3"
        neighbor = "bot_worker/tinybot_crosspaths_04.mp3"
        records = self.resolve([target, neighbor], public={target: "Path not found."},
                               phoneme={target: "Phonetic."},
                               asr={target: "Path is found.", neighbor: "Neighbor ASR."})
        self.assertEqual((records[target].text, records[target].source),
                         ("Path not found.", "wiki_caption"))
        self.assertEqual((records[neighbor].text, records[neighbor].source),
                         ("Neighbor ASR.", "asr"))

    def test_direct_repo_and_owner_review_outrank_public_caption(self):
        direct, approved = "heavy_yell4.mp3", "heavy_yell5.mp3"
        records = self.resolve([direct, approved], public={direct: "Wrong.", approved: "Wrong."},
                               repo={direct: {"transcript": "Direct."}},
                               reviews={approved: ("translate", "Approved.")})
        self.assertEqual((records[direct].text, records[direct].source), ("Direct.", "repo"))
        self.assertEqual((records[approved].text, records[approved].source),
                         ("Approved.", "owner_review"))

    def test_public_caption_is_never_inherited_by_twins_or_events(self):
        donor = "scout_call01.mp3"
        twin = "mvm/norm/scout_mvm_call01.mp3"
        event_target = "mvm/mght/scout_mvm_m_alert01.mp3"
        records = self.resolve([donor, twin, event_target], public={donor: "Caption."},
                               events={"scout.mvm_alert": ["vo/" + event_target],
                                       "scout.alert": ["vo/" + donor]})
        self.assertEqual((records[donor].text, records[donor].source),
                         ("Caption.", "wiki_caption"))
        self.assertEqual(records[twin].text, "")
        self.assertEqual(records[event_target].text, "")

    def test_public_caption_annotation_carries_but_robot_words_translate(self):
        grunt = "taunts/pyro/pyro_taunt_head_pain_03.mp3"
        robot = "bot_worker/tinybot_incidental_01.mp3"
        records = self.resolve([grunt, robot], public={grunt: "(exhausted grunt)",
                                                        robot: "Beep boop."})
        for path, verdict in ((grunt, "carry"), (robot, "translate")):
            spoken, _ = split_annotation(records[path].text)
            self.assertEqual(classify_verdict("pyro" if path == grunt else "bot_worker",
                                              records[path], spoken), verdict)
        self.assertFalse(PROFILES["bot_worker"].non_verbal)

    def test_public_reader_rejects_invalid_rows_and_unknown_installed_targets(self):
        header = "id\ttranscript\tsource_url\tmedia_url\tevidence\n"
        good = ("bot_worker/tinybot_incidental_01.mp3\tBeep boop.\t"
                "https://web.archive.org/web/20241220021149id_/https://wiki.teamfortress.com/wiki/Robot_Destruction\t"
                "https://wiki.teamfortress.com/w/images/4/40/Tinybot_incidental_01.wav\t"
                "revision=3881893; stock sound event\n")
        for data in (header + good + good,
                     header + good.replace("Beep boop.", "  "),
                     header + good.replace("bot_worker/", "../bot_worker/"),
                     header + good.replace("bot_worker/", "/bot_worker/"),
                     header + good.replace(".mp3\t", ".ogg\t"),
                     header + good.replace("revision=3881893; stock sound event", ""),
                     header + good.replace("https://wiki.teamfortress.com/w/images/", ""),
                     header + good.replace("tinybot_incidental_01", "tinybot_unknown"),
                     "bad\theader\n" + good,
                     header + good.rstrip("\n") + "\textra\n"):
            with self.subTest(data=data):
                with patch.object(text_sources, "PUBLIC_TRANSCRIPTS_TSV", "fixture.tsv"), \
                     patch.object(text_sources, "inventory", return_value=["bot_worker/tinybot_incidental_01.mp3"]), \
                     patch("builtins.open", return_value=io.StringIO(data)):
                    with self.assertRaises(ValueError):
                        text_sources._public_transcripts()

    def test_committed_public_captions_match_thirty_six_installed_paths(self):
        expected = {
            "bot_worker/tinybot_incidental_01.mp3": "Beep boop.",
            "bot_worker/tinybot_incidental_02.mp3": "Beep boop beep.",
            "bot_worker/tinybot_crosspaths_03.mp3": "Path not found.",
            "bot_worker/tinybot_crosspaths_05.mp3": "Er-ror.",
            "bot_worker/tinybot_crosspaths_06.mp3": "Error.",
            "bot_worker/tinybot_takedamage_01.mp3": "Oww.",
            "bot_worker/tinybot_takedamage_09.mp3": "Ow.",
            "bot_worker/tinybot_death_01.mp3": "Oh no.",
            "bot_worker/tinybot_death_02.mp3": "(gurgling noise)",
            "taunts/pyro/pyro_taunt_head_pain_03.mp3": "(exhausted grunt)",
            "compmode/cm_admin_stalemate.mp3": "Stalemate!",
            "taunts/demo/demo_aerobic_boom_02.mp3": "And boom!",
            "taunts/demo/demo_aerobic_boom_03.mp3": "And...boom goes the bomb! Ha ha!",
            "taunts/demo/demo_aerobic_boom_04.mp3": "And..boom goes the bomb!",
            "taunts/medic_taunt_kill_08.mp3": "Vell, you'll be dead soon!",
            "compmode/cm_admin_matchwin_blu_01.mp3": "BLU team...is victorious!",
            "compmode/cm_admin_matchwin_blu_02.mp3": "BLU team is victorious!",
            "compmode/cm_admin_matchwin_blu_03.mp3": "BLU team is victorious!",
            "compmode/cm_admin_matchwin_blu_04.mp3": "Victory! BLU team wins!",
            "compmode/cm_admin_matchwin_blu_05.mp3": "Victory! For BLU team!",
            "compmode/cm_admin_roundwin_blu_01.mp3": "BLU wins.",
            "compmode/cm_admin_roundwin_blu_02.mp3": "Winner: BLU team!",
            "compmode/cm_admin_roundwin_blu_03.mp3": "Winner: BLU team!",
            "compmode/cm_admin_roundwin_blu_04.mp3": "Winner: BLU!",
            "compmode/cm_admin_roundwin_blu_06.mp3": "BLU wins.",
            "compmode/cm_admin_matchwin_red_01.mp3": "RED team is victorious!",
            "compmode/cm_admin_matchwin_red_02.mp3": "RED team is victorious!",
            "compmode/cm_admin_matchwin_red_03.mp3": "RED team...is victorious!",
            "compmode/cm_admin_matchwin_red_04.mp3": "Victory! RED team wins!",
            "compmode/cm_admin_matchwin_red_05.mp3": "Victory! For RED team!",
            "compmode/cm_admin_roundwin_red_01.mp3": "RED wins.",
            "compmode/cm_admin_roundwin_red_02.mp3": "Winner: RED!",
            "compmode/cm_admin_roundwin_red_03.mp3": "RED wins!",
            "compmode/cm_admin_roundwin_red_04.mp3": "Winner: RED!",
            "compmode/cm_admin_roundwin_red_06.mp3": "Winner: RED team!",
            "compmode/cm_admin_outlier_question_09.mp3":
                "Let's see which of you is a statistical outlier.",
        }
        self.assertEqual(text_sources._public_transcripts(), expected)

    def test_admin_public_captions_do_not_spread_to_five_unresolved_paths(self):
        captions = text_sources._public_transcripts()
        for path in ("announcer_failed_prepare_sudden_death.mp3",
                     "announcer_failed_stalemate.mp3", "announcer_victory.mp3",
                     "compmode/cm_admin_matchwin_blu_06.mp3",
                     "compmode/cm_admin_matchwin_red_06.mp3"):
            with self.subTest(path=path):
                self.assertNotIn(path, captions)
        red = "compmode/cm_admin_roundwin_red_06.mp3"
        blu = "compmode/cm_admin_roundwin_blu_06.mp3"
        self.assertEqual(captions[red], "Winner: RED team!")
        self.assertEqual(captions[blu], "BLU wins.")
        records = self.resolve([red, blu, "compmode/cm_admin_matchwin_red_06.mp3"],
                               public=captions, asr={"compmode/cm_admin_matchwin_red_06.mp3":
                                                     "Unverified ASR."})
        self.assertEqual(records[red].source, "wiki_caption")
        self.assertEqual(records[blu].source, "wiki_caption")
        self.assertEqual(records["compmode/cm_admin_matchwin_red_06.mp3"].source, "asr")

    def test_exact_audio_identity_uses_direct_repo_donor_before_asr(self):
        target = "heavy_yell5.mp3"
        donor = "heavy_yell4.mp3"
        raw = b"identical shipped audio"
        digest = hashlib.sha256(raw).hexdigest()
        records = self.resolve(
            [target, donor, "heavy_yell6.mp3"],
            repo={donor: {"transcript": "Cry some more!"}},
            asr={target: "Incorrect ASR.", "heavy_yell6.mp3": "Other ASR."},
            aliases={target: (donor, digest)},
            audio={target: raw, donor: raw})
        self.assertEqual((records[target].text, records[target].source),
                         ("Cry some more!", "repo_via_audio_identity"))
        self.assertEqual(classify_verdict("heavy", records[target], records[target].text),
                         "translate")
        self.assertEqual((records["heavy_yell6.mp3"].text,
                          records["heavy_yell6.mp3"].source), ("Other ASR.", "asr"))

    def test_verified_audio_alias_base_can_resolve_exact_robot_twins(self):
        donor = "heavy_yell4.mp3"
        base = "heavy_yell5.mp3"
        targets = ["mvm/mght/heavy_mvm_m_yell5.mp3",
                   "mvm/norm/heavy_mvm_yell5.mp3"]
        raw = b"verified heavy audio"
        digest = hashlib.sha256(raw).hexdigest()
        records = self.resolve(
            [*targets, base, donor],
            repo={donor: {"transcript": "Cry some more!"}},
            aliases={base: (donor, digest)},
            audio={base: raw, donor: raw})
        for target in targets:
            with self.subTest(target=target):
                self.assertEqual((records[target].text, records[target].source),
                                 ("Cry some more!", "repo_via_audio_identity_via_twin"))

    def test_robot_twin_does_not_inherit_unverified_alias_or_textless_donor(self):
        donor, base = "heavy_yell4.mp3", "heavy_yell5.mp3"
        target = "mvm/norm/heavy_mvm_yell5.mp3"
        raw = b"verified heavy audio"
        digest = hashlib.sha256(raw).hexdigest()
        with self.assertRaises(ValueError):
            self.resolve([target, base, donor], repo={donor: {"transcript": "Words."}},
                         aliases={base: (donor, digest)}, audio={base: raw, donor: b"changed"})
        with self.assertRaises(ValueError):
            self.resolve([target, base, donor], phoneme={donor: "Phonemes."},
                         aliases={base: (donor, digest)}, audio={base: raw, donor: raw})

    def test_audio_identity_cannot_override_direct_source_or_owner_review(self):
        donor = "heavy_yell4.mp3"
        target = "heavy_yell5.mp3"
        raw = b"same"
        digest = hashlib.sha256(raw).hexdigest()
        for repo, reviews, expected in (
            ({target: {"transcript": "Direct."}}, {}, ("Direct.", "repo")),
            ({}, {target: ("translate", "Approved.")},
             ("Approved.", "owner_review")),
        ):
            with self.subTest(expected=expected):
                records = self.resolve(
                    [target, donor], repo={**repo, donor: {"transcript": "Donor."}},
                    reviews=reviews, aliases={target: (donor, digest)},
                    audio={target: raw, donor: raw})
                self.assertEqual((records[target].text, records[target].source), expected)

    def test_audio_identity_refuses_changed_bytes_or_nonrepo_donor(self):
        target, donor = "heavy_yell5.mp3", "heavy_yell4.mp3"
        raw = b"original"
        alias = {target: (donor, hashlib.sha256(raw).hexdigest())}
        for audio, repo in (
            ({target: b"changed", donor: raw}, {donor: {"transcript": "Donor."}}),
            ({target: raw, donor: raw}, {}),
        ):
            with self.subTest(audio=audio, repo=repo):
                with self.assertRaises(ValueError):
                    self.resolve([target, donor], repo=repo, phoneme={donor: "Phonetic."},
                                 asr={target: "ASR."}, aliases=alias, audio=audio)

    def test_audio_alias_reader_rejects_malformed_duplicate_and_unsafe_rows(self):
        digest = hashlib.sha256(b"same").hexdigest()
        header = "target\tdonor\tsha256\tevidence\n"
        good = f"heavy_yell5.mp3\theavy_yell4.mp3\t{digest}\tverified raw bytes\n"
        for data in (
            header + good + good,
            header + good.replace("heavy_yell5.mp3", "../heavy_yell5.mp3"),
            header + good.replace(digest, "bad"),
            header + good.replace("verified raw bytes", ""),
            header + good.replace("heavy_yell4.mp3", "heavy_yell5.mp3"),
            header + good.replace("heavy_yell4.mp3", "spy_yell4.mp3"),
            header + good.rstrip("\n") + "\textra\n",
        ):
            with self.subTest(data=data):
                with patch("builtins.open", return_value=io.StringIO(data)):
                    with self.assertRaises(ValueError):
                        text_sources._audio_aliases()

    def test_owner_review_overrides_false_sources_only_for_exact_paths(self):
        first = "taunts/scout/mtt_medic_punchnslaps.mp3"
        second = "taunts/scout/scout_motorcycle_08.wav"
        neighbor = "taunts/scout/scout_motorcycle_35.wav"
        records = self.resolve(
            [first, second, neighbor],
            repo={first: {"transcript": "Wrong curated words."},
                  neighbor: {"transcript": "Real neighbor words."}},
            phoneme={second: "Wrong phoneme words."},
            asr={first: "Wrong ASR.", second: "Wrong ASR.",
                 neighbor: "Wrong ASR."},
            reviews={first: ("carry", ""), second: ("carry", "")})
        for path in (first, second):
            with self.subTest(path=path):
                record = records[path]
                self.assertEqual((record.text, record.source),
                                 ("(wordless)", "owner_review"))
                spoken, _ = split_annotation(record.text)
                self.assertEqual(spoken, "")
                self.assertEqual(classify_verdict("scout", record, spoken), "carry")
        self.assertEqual((records[neighbor].text, records[neighbor].source),
                         ("Real neighbor words.", "repo"))

    def test_committed_owner_reviews_have_only_seven_confirmed_decisions(self):
        reviews = text_sources._voice_reviews()
        scout_reviews = {path: decision for path, decision in reviews.items()
                         if path.startswith(("compmode/cm_scout_", "taunts/scout/"))}
        self.assertEqual(scout_reviews, {
            "compmode/cm_scout_summary_callout_11.mp3": ("translate", "Yeah, that's right."),
            "compmode/cm_scout_summary_callout_15.mp3": (
                "translate", "About time we got a little recognition around here."),
            "taunts/scout/mtt_medic_punchnslaps.mp3": ("carry", ""),
            "taunts/scout/scout_motorcycle_08.wav": ("carry", ""),
            "taunts/scout/scout_motorcycle_31.wav": (
                "translate", "Pretty manly motorcycle here."),
            "taunts/scout/scout_taunt_flip_int_03.mp3": ("translate", "Flippin'!"),
            "taunts/scout/scout_taunt_rps_win_51.mp3": ("translate", "Paper!"),
        })

    def test_every_hhh_and_monoculus_manifest_path_has_owner_carry_review(self):
        import csv
        from mapping import roster
        with open("mapping/manifest_audio.tsv", encoding="utf-8", newline="") as stream:
            paths = [row["path"][len("sound/vo/"):] for row in csv.DictReader(stream, delimiter="\t")]
        expected = {path for path in paths if roster.classify(path) in {"hhh", "monoculus"}}
        reviews = text_sources._voice_reviews()
        self.assertTrue(expected)
        scout = {path for path in reviews if path.startswith(("compmode/cm_scout_", "taunts/scout/"))}
        self.assertEqual(len(scout), 7)
        self.assertEqual(set(reviews), scout | expected | set(self.confirmed_owner_reviews()))
        self.assertTrue(expected <= reviews.keys(), f"missing reviews: {sorted(expected - reviews.keys())}")
        for path in expected:
            self.assertEqual(reviews[path], ("carry", ""), path)

    @staticmethod
    def confirmed_owner_reviews():
        carry = (
            "mvm/norm/engineer_mvm_laughlong02_work.mp3",
            *(f"mvm/norm/engineer_mvm_paincriticaldeath{i:02d}.mp3" for i in range(1, 7)),
            "demoman_snore1.mp3", "demoman_snore2.mp3",
            "taunts/demo/taunt_demo_flip_neg_01.mp3",
            "taunts/demo_taunt_wild_25.mp3", "taunts/demo_taunt_wild_27.mp3",
            "taunts/pyro/pyro_trade_02.mp3", "taunts/pyro/pyro_trade_06.mp3",
            "taunts/pyro/pyro_trade_09.mp3", "taunts/pyro_lollichop.mp3",
            "taunts/medic_taunt_kill_06.mp3",
            "taunts/soldier/soldier_taunt_head_pain_02.mp3",
            "taunts/spy/spy_taunt_bos_kick_02.mp3",
        )
        translate = {
            "halloween_merasmus/sf12_hide_idles_demo01.mp3":
                "Demoman! Would you have your eye back? Come find me!",
            "halloween_merasmus/sf12_wheel_happy04.mp3":
                "(laughs) Everything's coming up Merasmus!",
            "pauling/plng_give_contract_engie_14.mp3":
                "Engie. Administrator asked for you on this one. Specifically.",
            "announcer_failed_prepare_sudden_death.mp3":
                "You've failed. Prepare for sudden death!",
            "announcer_failed_stalemate.mp3": "You've failed. Stalemate!",
            "announcer_victory.mp3": "Victory!",
            "compmode/cm_admin_matchwin_blu_06.mp3": "Winner: BLU team!",
            "compmode/cm_admin_matchwin_red_06.mp3": "Winner: RED team!",
        }
        return {**{path: ("carry", "") for path in carry},
                **{path: ("translate", words) for path, words in translate.items()}}

    def test_exact_2026_10_25_owner_reviews_and_precedence(self):
        approved = self.confirmed_owner_reviews()
        self.assertEqual(len(approved), 27)
        reviews = text_sources._voice_reviews()
        self.assertEqual({path: reviews[path] for path in approved}, approved)
        other = "taunts/pyro/pyro_trade_03.mp3"
        records = self.resolve(
            [*approved, other], reviews={path: reviews[path] for path in approved},
            repo={path: {"transcript": "Wrong repo words."} for path in approved},
            phoneme={path: "Wrong phoneme words." for path in approved},
            asr={path: "Wrong ASR words." for path in [*approved, other]})
        from mapping.roster import classify
        for path, (verdict, transcript) in approved.items():
            with self.subTest(path=path):
                record = records[path]
                self.assertEqual((record.text, record.source),
                                 (transcript if verdict == "translate" else "(wordless)",
                                  "owner_review"))
                spoken, _ = split_annotation(record.text)
                self.assertEqual(classify_verdict(classify(path), record, spoken), verdict)
        self.assertEqual((records[other].text, records[other].source),
                         ("Wrong ASR words.", "asr"))

    def test_owner_translates_exact_clips_over_provisional_sources(self):
        approved = {
            "compmode/cm_scout_summary_callout_11.mp3": "Yeah, that's right.",
            "compmode/cm_scout_summary_callout_15.mp3":
                "About time we got a little recognition around here.",
            "taunts/scout/scout_taunt_rps_win_51.mp3": "Paper!",
            "taunts/scout/scout_taunt_flip_int_03.mp3": "Flippin'!",
            "taunts/scout/scout_motorcycle_31.wav": "Pretty manly motorcycle here.",
        }
        other = "taunts/scout/scout_motorcycle_35.wav"
        records = self.resolve(
            [*approved, other],
            repo={key: {"transcript": "Wrong curated."} for key in approved},
            phoneme={key: "Wrong phoneme." for key in approved},
            asr={key: "Wrong ASR." for key in [*approved, other]},
            reviews={key: ("translate", transcript)
                     for key, transcript in approved.items()})
        for path, transcript in approved.items():
            with self.subTest(path=path):
                record = records[path]
                self.assertEqual((record.text, record.source),
                                 (transcript, "owner_review"))
                spoken, _ = split_annotation(record.text)
                self.assertEqual(classify_verdict("scout", record, spoken), "translate")
        self.assertEqual((records[other].text, records[other].source),
                         ("Wrong ASR.", "asr"))

    def test_owner_review_reader_rejects_malformed_and_conflicting_rows(self):
        for data in (
            "id\tverdict\ttranscript\tevidence\na.mp3\tcarry\t\t\n",
            "id\tverdict\ttranscript\tevidence\na.mp3\ttranslate\t\tOwner listened\n",
            "id\tverdict\ttranscript\tevidence\na.mp3\tcarry\tSpoken!\tOwner listened\n",
            "id\tverdict\ttranscript\tevidence\na.mp3\ttranslate\tWords\t\n",
            "id\tverdict\ttranscript\tevidence\na.mp3\tunsure\tWords\tOwner listened\n",
            "id\tverdict\ttranscript\tevidence\na.mp3\tcarry\t\tOwner listened\n"
            "a.mp3\ttranslate\tWords\tOwner listened again\n",
            "id\tverdict\ttranscript\tevidence\na.mp3\tcarry\t\n",
        ):
            with self.subTest(data=data):
                with patch("builtins.open", return_value=io.StringIO(data)):
                    with self.assertRaises(ValueError):
                        text_sources._voice_reviews()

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
