"""CPU-only regression checks for the owner-calibrated take verifier."""

import json
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import numpy as np

from qa.verifier import (
    BALANCED_BADNESS_THRESHOLD,
    HIGH_PRECISION_BADNESS_THRESHOLD,
    compute_composite_badness,
    evaluate_benchmark_cards,
    verify_take,
)


BASE = {
    "speaker": "medic", "negative_control_margin": .10,
    "negative_control_speaker": "spy", "identity_ratio": 1.0,
    "paired_en_hu_cosine": .7, "en_self_speaker_margin": .15,
    "duration_ratio": 1.0, "is_mvm": False, "f0_ratio": 1.,
    "mask_high_frequency_delta_log10": 0., "whisper_tag_mismatch": False,
    "trailing_silence_s": 0., "compression_ratio": 1.,
    "token_similarity": 1., "character_similarity": 1.,
    "word_substitution": False,
}


class CompositeTests(unittest.TestCase):
    def test_clean_take_passes_without_reasons(self):
        score, reasons = compute_composite_badness(BASE)
        self.assertAlmostEqual(score, -.109)
        self.assertEqual(reasons, [])
        self.assertLess(score, BALANCED_BADNESS_THRESHOLD)

    def test_nonfinite_numeric_gate_features_fail_closed(self):
        for feature in ("negative_control_margin", "duration_ratio", "identity_ratio",
                        "paired_en_hu_cosine", "token_similarity"):
            for value in (float("nan"), float("inf"), float("-inf")):
                with self.subTest(feature=feature, value=value):
                    metrics = {**BASE, feature: value}
                    with self.assertRaisesRegex(ValueError, "non-finite verifier feature"):
                        compute_composite_badness(metrics)

    def test_missing_optional_features_remain_permitted(self):
        metrics = {**BASE, "f0_ratio": None, "mask_high_frequency_delta_log10": None,
                   "compression_ratio": None}
        score, reasons = compute_composite_badness(metrics)
        self.assertAlmostEqual(score, -.109)
        self.assertEqual(reasons, [])

    def test_identity_drift_is_rejected(self):
        score, reasons = compute_composite_badness({**BASE, "negative_control_margin": -.1,
                                                      "identity_ratio": .4})
        self.assertAlmostEqual(score, .112)
        self.assertTrue(any("identity" in reason.lower() or "closer" in reason.lower()
                            for reason in reasons))

    def test_runaway_and_truncated_audio_are_rejected(self):
        for ratio in (2., .34):
            with self.subTest(ratio=ratio):
                score, reasons = compute_composite_badness({**BASE, "duration_ratio": ratio,
                                                              "negative_control_margin": .01})
                self.assertGreater(score, BALANCED_BADNESS_THRESHOLD)
                self.assertTrue(any("duration" in reason.lower() for reason in reasons))

    def test_mvm_matches_original_robot_pitch_without_false_shift_penalty(self):
        # The EN original is *already* robot-processed: HU_final / EN_robot == 1
        # is a match, not evidence of a missing robot effect.
        controls = {**BASE, "negative_control_margin": .01}
        baseline_score, _ = compute_composite_badness(controls)
        for ratio in (1.0, .98):
            with self.subTest(ratio=ratio):
                score, reasons = compute_composite_badness(
                    {**controls, "is_mvm": True, "f0_ratio": ratio})
                self.assertAlmostEqual(score, baseline_score)
                self.assertFalse(any("robot pitch shift missing" in reason.lower()
                                     for reason in reasons))
                self.assertTrue(any("review" in reason.lower() for reason in reasons))

    def test_unmeasurable_mvm_pitch_requires_review_not_automatic_pitch_success(self):
        score, reasons = compute_composite_badness(
            {**BASE, "is_mvm": True, "f0_ratio": None})
        self.assertAlmostEqual(score, -.109)
        self.assertTrue(any("pitch" in reason.lower() and "review" in reason.lower()
                            for reason in reasons))

    def test_unreliable_voicing_has_explicit_pitch_status(self):
        from qa.verifier import _acoustic
        empty = _acoustic(np.zeros(32000, dtype=np.float32))
        self.assertIsNone(empty["f0_hz"])
        self.assertEqual(empty["f0_status"], "unvoiced")
        self.assertEqual(empty["f0_voiced_frames"], 0)
        short = _acoustic((.2 * np.sin(2*np.pi*120*np.arange(800)/16000)).astype(np.float32))
        self.assertIsNone(short["f0_hz"])
        self.assertIn(short["f0_status"], ("insufficient_voicing", "unreliable"))
        stable = _acoustic((.2 * np.sin(2*np.pi*120*np.arange(32000)/16000)).astype(np.float32))
        self.assertAlmostEqual(stable["f0_hz"], 120, delta=8)
        self.assertEqual(stable["f0_status"], "measured")
        self.assertGreater(stable["f0_voiced_frames"], 3)
        # Two disjoint, incompatible voiced registers produce a non-trustworthy
        # single median F0, even though every frame has a good correlation peak.
        slow = .2 * np.sin(2*np.pi*100*np.arange(16000)/16000)
        fast = .2 * np.sin(2*np.pi*330*np.arange(16000)/16000)
        unstable = _acoustic(np.concatenate([slow, fast]).astype(np.float32))
        self.assertEqual(unstable["f0_status"], "unreliable")
        self.assertIsNone(unstable["f0_hz"])
        self.assertGreater(unstable["f0_voiced_frames"], 3)


    def test_pyro_mask_missing_is_rejected(self):
        score, reasons = compute_composite_badness({**BASE, "speaker": "pyro",
                                                      "negative_control_margin": .01,
                                                      "mask_high_frequency_delta_log10": .30})
        self.assertGreater(score, BALANCED_BADNESS_THRESHOLD)
        self.assertTrue(any("mask" in reason.lower() for reason in reasons))

    def test_whisper_mismatch_is_rejected(self):
        score, reasons = compute_composite_badness({**BASE, "negative_control_margin": .01,
                                                      "whisper_tag_mismatch": True})
        self.assertGreater(score, BALANCED_BADNESS_THRESHOLD)
        self.assertTrue(any("whisper" in reason.lower() for reason in reasons))

    def test_source_speaker_contamination_is_rejected(self):
        score, reasons = compute_composite_badness({**BASE, "en_self_speaker_margin": -.10,
                                                      "negative_control_margin": .01})
        self.assertGreater(score, BALANCED_BADNESS_THRESHOLD)
        self.assertTrue(any("english source" in reason.lower() for reason in reasons))

    def test_bombinomicon_route_contributes_exact_benchmark_penalty(self):
        score, reasons = compute_composite_badness({**BASE, "speaker": "merasmus",
                                                      "negative_control_margin": .01,
                                                      "paired_bombinomicon_en_margin": -.02})
        self.assertAlmostEqual(score, .061)
        self.assertTrue(any("bombinomicon" in reason.lower() for reason in reasons))

    def test_nested_hungarian_trailing_silence_matches_benchmark_formula(self):
        score, reasons = compute_composite_badness({**BASE, "negative_control_margin": .01,
                                                      "hungarian": {"trailing_silence_s": .7}})
        self.assertAlmostEqual(score, .021)
        self.assertTrue(any("silence" in reason.lower() for reason in reasons))

    def test_hungarian_accents_remain_distinguishable_without_punctuation_noise(self):
        from qa.verifier import _normalize, text_features

        self.assertEqual(_normalize("KÉSZ! [laughs]"), "kész")
        self.assertEqual(_normalize("ke\u0301sz"), "kész")
        self.assertNotEqual(_normalize("kész"), _normalize("kesz"))
        self.assertNotEqual(_normalize("Amerika adta a majmot"),
                            _normalize("Ámeriká ádtá á májmot"))
        self.assertEqual(text_features("Kész!", "kész?")["token_similarity"], 1.)
        accents = text_features("Amerika adta a majmot", "Ámeriká ádtá á májmot")
        self.assertLess(accents["token_similarity"], 1.)
        self.assertEqual([item["expected"] for item in accents["diacritic_mismatches"]],
                         ["amerika", "adta", "a", "majmot"])

    def test_missing_word_and_final_consonant_are_independent_asr_diagnostics(self):
        from qa.verifier import text_features

        ending = text_features("A futárt!", "a futár")
        self.assertGreater(ending["token_similarity"], .8)
        self.assertEqual(ending["missing_endings"],
                         [{"expected": "futárt", "heard": "futár", "suffix": "t"}])
        self.assertEqual(ending["omitted_words"], [])
        omission = text_features("Ezt a fiúk mondták", "ezt fiúk mondták")
        self.assertEqual(omission["omitted_words"], ["a"])
        self.assertEqual(omission["missing_endings"], [])
        clean = text_features("A fiúk!", "a fiúk?")
        self.assertEqual(clean["missing_endings"], [])
        self.assertEqual(clean["omitted_words"], [])
        self.assertEqual(clean["diacritic_mismatches"], [])

    def test_fuzzy_compound_is_not_zero_token_overlap_or_substitution(self):
        from qa.verifier import text_features
        features = text_features("Újabb bombát hoznak!", "Új a bombáthoznak!")
        self.assertGreater(features["token_similarity"], .85)
        self.assertFalse(features["word_substitution"])


class TakeTests(unittest.TestCase):
    def test_mocked_clean_take_passes_with_measured_features(self):
        wave = (.2 * np.sin(2*np.pi*120*np.arange(32000)/16000)).astype(np.float32)
        embeddings = {"en.wav": np.array([.98, .20]),
                      "hu.wav": np.array([.98, .20]),
                      "ref1.wav": np.array([1., 0.]),
                      "ref2.wav": np.array([1., 0.]),
                      "negative.wav": np.array([0., 1.])}
        with patch("qa.verifier._decode_audio", return_value=wave):
            result = verify_take("en.wav", "hu.wav", "Jó napot!", "Jó napot!", "medic",
                                 speaker_references=["ref1.wav", "ref2.wav"],
                                 negative_references={"spy": ["negative.wav"]},
                                 embedder=lambda path: embeddings[str(path)],
                                 transcriber=lambda path: "Jó napot!")
        self.assertTrue(result["passed"])
        self.assertEqual(result["reasons"], [])
        self.assertEqual(result["mode"], "balanced")
        self.assertAlmostEqual(result["threshold"], BALANCED_BADNESS_THRESHOLD)
        self.assertAlmostEqual(result["metrics"]["duration_ratio"], 1.)
        self.assertGreater(result["metrics"]["negative_control_margin"], 0.)
        self.assertEqual(result["metrics"]["token_similarity"], 1.)

    def test_verified_take_exposes_asr_ending_hypothesis_without_automatic_veto(self):
        wave = (.2 * np.sin(2*np.pi*120*np.arange(32000)/16000)).astype(np.float32)
        embeddings = {"en.wav": [1., 0.], "hu.wav": [1., 0.],
                      "ref1.wav": [1., 0.], "ref2.wav": [1., 0.],
                      "negative.wav": [0., 1.]}
        with patch("qa.verifier._decode_audio", return_value=wave):
            result = verify_take("en.wav", "hu.wav", "Find the courier!", "Keresd a futárt!",
                                 "medic", speaker_references=["ref1.wav", "ref2.wav"],
                                 negative_references={"spy": ["negative.wav"]},
                                 embedder=lambda path: embeddings[str(path)],
                                 transcriber=lambda path: "Keresd a futár!")
        self.assertEqual(result["metrics"]["missing_endings"],
                         [{"expected": "futárt", "heard": "futár", "suffix": "t"}])
        self.assertEqual(result["metrics"]["omitted_words"], [])
        # One forced-HU Whisper transcript is a hypothesis, not a proof that
        # the actual recording dropped this letter; no new uncalibrated gate.
        self.assertTrue(result["passed"])
        self.assertEqual(result["reasons"], [])

        wave = (.2 * np.sin(2*np.pi*120*np.arange(32000)/16000)).astype(np.float32)
        embeddings = {"en.wav": [1., 0.], "hu.wav": [.2, .98],
                      "ref1.wav": [1., 0.], "ref2.wav": [1., 0.],
                      "negative.wav": [0., 1.]}
        with patch("qa.verifier._decode_audio", return_value=wave):
            result = verify_take("en.wav", "hu.wav", "Jó!", "Jó!", "medic",
                                 speaker_references=["ref1.wav", "ref2.wav"],
                                 negative_references={"spy": ["negative.wav"]},
                                 embedder=lambda path: embeddings[str(path)],
                                 transcriber=lambda path: "Jó!")
        self.assertFalse(result["passed"])
        self.assertTrue(any("identity" in r.lower() or "closer" in r.lower()
                            for r in result["reasons"]))

    def test_mocked_source_routing_contamination_rejected(self):
        wave = (.2 * np.sin(2*np.pi*120*np.arange(32000)/16000)).astype(np.float32)
        embeddings = {"en.wav": [0., 1.], "hu.wav": [1., 0.],
                      "ref1.wav": [1., 0.], "ref2.wav": [1., 0.],
                      "negative.wav": [0., 1.]}
        with patch("qa.verifier._decode_audio", return_value=wave):
            result = verify_take("en.wav", "hu.wav", "Bombs!", "Bombák!", "merasmus",
                                 speaker_references=["ref1.wav", "ref2.wav"],
                                 negative_references={"bombinomicon": ["negative.wav"]},
                                 embedder=lambda path: embeddings[str(path)],
                                 transcriber=lambda path: "Bombák!")
        self.assertFalse(result["passed"])
        self.assertLess(result["metrics"]["en_self_speaker_margin"], 0)
        self.assertTrue(any("English source" in reason for reason in result["reasons"]))

    def test_mocked_compound_word_keeps_intelligibility_and_passes(self):
        wave = (.2 * np.sin(2*np.pi*120*np.arange(32000)/16000)).astype(np.float32)
        embeddings = {"en.wav": [1., 0.], "hu.wav": [1., 0.],
                      "ref1.wav": [1., 0.], "ref2.wav": [1., 0.],
                      "negative.wav": [0., 1.]}
        with patch("qa.verifier._decode_audio", return_value=wave):
            result = verify_take("en.wav", "hu.wav", "More bombs!", "Újabb bombát hoznak!",
                                 "administrator", speaker_references=["ref1.wav", "ref2.wav"],
                                 negative_references={"spy": ["negative.wav"]},
                                 embedder=lambda path: embeddings[str(path)],
                                 transcriber=lambda path: "Új a bombáthoznak!")
        self.assertTrue(result["passed"])
        self.assertEqual(result["reasons"], [])
        self.assertGreater(result["metrics"]["token_similarity"], .85)

    def test_mocked_loud_english_whisper_tag_mismatch_rejected(self):
        loud = (.3 * np.sin(2*np.pi*120*np.arange(32000)/16000)).astype(np.float32)
        quiet = loud * .2
        embeddings = {"en.wav": [1., 0.], "hu.wav": [1., 0.],
                      "ref1.wav": [1., 0.], "ref2.wav": [1., 0.],
                      "negative.wav": [0., 1.]}
        with patch("qa.verifier._decode_audio", side_effect=lambda path: loud if path == "en.wav" else quiet):
            result = verify_take("en.wav", "hu.wav", "Forward!", "[whispering] Előre!",
                                 "medic", speaker_references=["ref1.wav", "ref2.wav"],
                                 negative_references={"spy": ["negative.wav"]},
                                 embedder=lambda path: embeddings[str(path)],
                                 transcriber=lambda path: "Előre!")
        self.assertFalse(result["passed"])
        self.assertTrue(result["metrics"]["whisper_tag_mismatch"])
        self.assertTrue(any("whisper" in reason.lower() for reason in result["reasons"]))

    def test_mocked_truncated_duration_is_rejected_despite_strong_identity(self):
        signal = (.2 * np.sin(2*np.pi*120*np.arange(32000)/16000)).astype(np.float32)
        embeddings = {"en.wav": [1., 0.], "hu.wav": [1., 0.],
                      "ref1.wav": [1., 0.], "ref2.wav": [1., 0.],
                      "negative.wav": [0., 1.]}
        with patch("qa.verifier._decode_audio", side_effect=lambda path: signal if path == "en.wav" else signal[:9600]):
            result = verify_take("en.wav", "hu.wav", "Speak!", "Beszélj!", "medic",
                                 speaker_references=["ref1.wav", "ref2.wav"],
                                 negative_references={"spy": ["negative.wav"]},
                                 embedder=lambda path: embeddings[str(path)],
                                 transcriber=lambda path: "Beszélj!")
        self.assertFalse(result["passed"])
        self.assertAlmostEqual(result["metrics"]["duration_ratio"], .3)
        self.assertTrue(any("duration" in reason for reason in result["reasons"]))

    def test_matched_mvm_pitch_is_reviewed_without_false_shift_error(self):
        signal = (.2 * np.sin(2*np.pi*120*np.arange(32000)/16000)).astype(np.float32)
        embeddings = {"en.wav": [1., 0.], "hu.wav": [1., 0.],
                      "ref1.wav": [1., 0.], "ref2.wav": [1., 0.],
                      "negative.wav": [0., 1.]}
        with patch("qa.verifier._decode_audio", return_value=signal):
            result = verify_take("en.wav", "hu.wav", "Go!", "Menj!", "medic",
                                 speaker_references=["ref1.wav", "ref2.wav"],
                                 negative_references={"spy": ["negative.wav"]},
                                 is_mvm=True, embedder=lambda path: embeddings[str(path)],
                                 transcriber=lambda path: "Menj!")
        # A matched pitch is no longer mislabeled as missing robot processing,
        # but it still cannot become an automatic PASS until this QA feature
        # and its score cutoffs are recalibrated on human-reviewed robot takes.
        self.assertFalse(result["passed"])
        self.assertAlmostEqual(result["metrics"]["f0_ratio"], 1.)
        self.assertEqual(result["metrics"]["pitch_comparison"], "measured")
        self.assertEqual(result["metrics"]["pitch_reference"], "final_hu_vs_original_en")
        self.assertEqual(result["reasons"],
                         ["MvM source-matched robot pitch requires owner review pending calibration"])

    def test_unvoiced_mvm_requires_review_and_keeps_missing_ratio(self):
        embeddings = {"en.wav": [1., 0.], "hu.wav": [1., 0.],
                      "ref1.wav": [1., 0.], "ref2.wav": [1., 0.],
                      "negative.wav": [0., 1.]}
        with patch("qa.verifier._decode_audio", return_value=np.zeros(32000, dtype=np.float32)):
            result = verify_take("en.wav", "hu.wav", "Go!", "Menj!", "medic",
                                 speaker_references=["ref1.wav", "ref2.wav"],
                                 negative_references={"spy": ["negative.wav"]},
                                 is_mvm=True, embedder=lambda path: embeddings[str(path)],
                                 transcriber=lambda path: "Menj!")
        self.assertFalse(result["passed"])
        self.assertIsNone(result["metrics"]["f0_ratio"])
        self.assertEqual(result["metrics"]["pitch_comparison"], "unmeasurable")
        self.assertTrue(any("pitch" in r.lower() and "review" in r.lower()
                            for r in result["reasons"]))

    def test_mocked_unmuffled_pyro_take_is_rejected(self):
        times = np.arange(32000) / 16000
        english = (.2 * np.sin(2 * np.pi * 120 * times)).astype(np.float32)
        hungarian = (english + .08 * np.sin(2 * np.pi * 4000 * times)).astype(np.float32)
        embeddings = {"en.wav": [1., 0.], "hu.wav": [1., 0.],
                      "ref1.wav": [1., 0.], "ref2.wav": [1., 0.],
                      "negative.wav": [0., 1.]}
        with patch("qa.verifier._decode_audio", side_effect=lambda path: english if path == "en.wav" else hungarian):
            result = verify_take("en.wav", "hu.wav", "Fire!", "Tűz!", "pyro",
                                 speaker_references=["ref1.wav", "ref2.wav"],
                                 negative_references={"spy": ["negative.wav"]},
                                 embedder=lambda path: embeddings[str(path)],
                                 transcriber=lambda path: "Tűz!")
        self.assertFalse(result["passed"])
        self.assertGreater(result["metrics"]["mask_high_frequency_delta_log10"], .15)
        self.assertTrue(any("mask" in reason.lower() for reason in result["reasons"]))

    def test_whisper_segments_supply_weighted_asr_diagnostics(self):
        signal = (.2 * np.sin(2*np.pi*120*np.arange(32000)/16000)).astype(np.float32)
        embeddings = {"en.wav": [1., 0.], "hu.wav": [1., 0.],
                      "ref1.wav": [1., 0.], "ref2.wav": [1., 0.],
                      "negative.wav": [0., 1.]}
        segment = SimpleNamespace(start=0., end=2., text="Jó napot!",
                                  avg_logprob=-.15, no_speech_prob=.02, compression_ratio=1.)
        with patch("qa.verifier._decode_audio", return_value=signal):
            result = verify_take("en.wav", "hu.wav", "Hello!", "Jó napot!", "medic",
                                 speaker_references=["ref1.wav", "ref2.wav"],
                                 negative_references={"spy": ["negative.wav"]},
                                 embedder=lambda path: embeddings[str(path)],
                                 transcriber=lambda path: (iter([segment]), None))
        self.assertTrue(result["passed"])
        self.assertEqual(result["metrics"]["segment_count"], 1)
        self.assertAlmostEqual(result["metrics"]["avg_logprob"], -.15)

    def test_empty_asr_fails_closed(self):
        signal = (.2 * np.sin(2*np.pi*120*np.arange(32000)/16000)).astype(np.float32)
        embeddings = {"en.wav": [1., 0.], "hu.wav": [1., 0.],
                      "ref1.wav": [1., 0.], "ref2.wav": [1., 0.],
                      "negative.wav": [0., 1.]}
        with patch("qa.verifier._decode_audio", return_value=signal):
            result = verify_take("en.wav", "hu.wav", "Hello!", "Helló!", "medic",
                                 speaker_references=["ref1.wav", "ref2.wav"],
                                 negative_references={"spy": ["negative.wav"]},
                                 embedder=lambda path: embeddings[str(path)],
                                 transcriber=lambda path: "")
        self.assertFalse(result["passed"])
        self.assertTrue(any("no Hungarian speech" in reason for reason in result["reasons"]))

    def test_unknown_gate_mode_is_not_silently_accepted(self):
        with self.assertRaises(ValueError):
            verify_take("en", "hu", "one", "egy", "medic", speaker_references=[],
                        negative_references={}, mode="unsafe")


class BenchmarkTests(unittest.TestCase):
    def test_legacy_mvm_score_requires_explicit_version_and_never_changes_live_scoring(self):
        mvm = {**BASE, "negative_control_margin": .01, "is_mvm": True, "f0_ratio": 1.0}
        live, live_reasons = compute_composite_badness(mvm)
        historical, historical_reasons = compute_composite_badness(
            mvm, score_version="legacy_mvm_v1")
        self.assertAlmostEqual(historical - live, .12)
        self.assertTrue(any("review" in r.lower() for r in live_reasons))
        self.assertIn("MvM robot pitch shift missing", historical_reasons)
        self.assertNotIn("MvM robot pitch shift missing", live_reasons)

        no_penalty = {**mvm, "f0_ratio": .85}
        self.assertAlmostEqual(
            compute_composite_badness(no_penalty)[0],
            compute_composite_badness(no_penalty, score_version="legacy_mvm_v1")[0])
        plain = {**mvm, "is_mvm": False}
        self.assertAlmostEqual(
            compute_composite_badness(plain)[0],
            compute_composite_badness(plain, score_version="legacy_mvm_v1")[0])
        with self.assertRaisesRegex(ValueError, "unknown verifier score version"):
            compute_composite_badness(mvm, score_version="legacy")

    def test_benchmark_legacy_switch_is_opt_in(self):
        cards = [{**BASE, "negative_control_margin": .01, "verdict": "bad",
                  "is_mvm": True, "f0_ratio": .98},
                 {**BASE, "negative_control_margin": .01, "verdict": "ok"}]
        current = evaluate_benchmark_cards(cards, threshold=.05)
        legacy = evaluate_benchmark_cards(cards, threshold=.05, score_version="legacy_mvm_v1")
        self.assertEqual(current["confusion"], {"TP": 0, "FP": 0, "TN": 1, "FN": 1})
        self.assertEqual(legacy["confusion"], {"TP": 1, "FP": 0, "TN": 1, "FN": 0})
        with self.assertRaisesRegex(ValueError, "unknown verifier score version"):
            evaluate_benchmark_cards(cards, score_version="legacy")

    def test_auc_ties_and_confusion_count_bad_as_positive(self):
        cards = [{"verdict": "bad", "composite_badness": .5},
                 {"verdict": "bad", "composite_badness": .4},
                 {"verdict": "ok", "composite_badness": .4},
                 {"verdict": "ok", "composite_badness": .1}]
        result = evaluate_benchmark_cards(cards, threshold=.3)
        self.assertEqual(result["auc"], .875)
        self.assertEqual(result["confusion"], {"TP": 2, "FP": 1, "TN": 1, "FN": 0})
        self.assertAlmostEqual(result["precision"], 2/3)
        self.assertEqual(result["recall"], 1.)
        self.assertEqual(result["false_positive_rate"], .5)

    def test_owner_cards_reproduce_calibrated_auc_and_gates(self):
        report_path = Path(__file__).resolve().parents[1] / "bin/staging/verifier_bench/report.json"
        if not report_path.is_file():
            self.skipTest("staging benchmark report not available")
        report = json.loads(report_path.read_text(encoding="utf-8"))
        cards = [card for card in report["graded_cards"] if not card["dropped"]]
        self.assertEqual(len(cards), 60)
        for card in cards:
            historical, _reasons = compute_composite_badness(
                card, score_version="legacy_mvm_v1")
            self.assertAlmostEqual(historical, card["composite_badness"], places=10)
            current, _ = compute_composite_badness(card)
            removed_penalty = (.12 if card.get("is_mvm") and card.get("f0_ratio") is not None
                               and card["f0_ratio"] > .85 else 0.)
            self.assertAlmostEqual(current, historical - removed_penalty, places=10)
        high = evaluate_benchmark_cards(
            cards, threshold=HIGH_PRECISION_BADNESS_THRESHOLD, score_version="legacy_mvm_v1")
        balanced = evaluate_benchmark_cards(cards, score_version="legacy_mvm_v1")
        self.assertGreaterEqual(high["auc"], .88)
        self.assertEqual(high["confusion"], {"TP": 36, "FP": 2, "TN": 12, "FN": 10})
        self.assertEqual(balanced["confusion"], {"TP": 34, "FP": 0, "TN": 14, "FN": 12})
        self.assertGreaterEqual(high["precision"], .94)
        self.assertGreaterEqual(balanced["precision"], .97)


if __name__ == "__main__":
    unittest.main()
