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

    def test_mvm_unshifted_pitch_is_rejected(self):
        score, reasons = compute_composite_badness({**BASE, "is_mvm": True,
                                                      "f0_ratio": .98,
                                                      "negative_control_margin": .01})
        self.assertGreater(score, BALANCED_BADNESS_THRESHOLD)
        self.assertTrue(any("robot" in reason.lower() for reason in reasons))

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

    def test_mocked_identity_drift_fails_hard_floor(self):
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

    def test_mocked_unshifted_mvm_take_is_rejected_despite_strong_identity(self):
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
        self.assertFalse(result["passed"])
        self.assertGreater(result["metrics"]["f0_ratio"], .85)
        self.assertTrue(any("robot" in reason.lower() for reason in result["reasons"]))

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
            score, _reasons = compute_composite_badness(card)
            self.assertAlmostEqual(score, card["composite_badness"], places=10)
        high = evaluate_benchmark_cards(cards, threshold=HIGH_PRECISION_BADNESS_THRESHOLD)
        balanced = evaluate_benchmark_cards(cards)
        self.assertGreaterEqual(high["auc"], .88)
        self.assertEqual(high["confusion"], {"TP": 36, "FP": 2, "TN": 12, "FN": 10})
        self.assertEqual(balanced["confusion"], {"TP": 34, "FP": 0, "TN": 14, "FN": 12})
        self.assertGreaterEqual(high["precision"], .94)
        self.assertGreaterEqual(balanced["precision"], .97)


if __name__ == "__main__":
    unittest.main()
