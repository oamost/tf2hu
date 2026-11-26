import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from pipeline.pron_class import classify_failure  # noqa: E402


def test_distorted_word_is_a_pronunciation_error():
    assert classify_failure("a gepagyus egy kem", "a gepa jus egy kem", "a gepa jus egy kem")[0] == "pronunciation"
    assert classify_failure("serthetetlen", "szertetetlen", "szertetetlen")[0] == "pronunciation"


def test_empty_loop_and_hallucination_go_to_retake():
    assert classify_failure("hopp", "", "") == ("retake_other", "empty")
    assert classify_failure("vrr vzzt", "vrr vrr vrr vrr vrr vrr", "vrr vrr vrr vrr vrr vrr")[1] == "loop"
    assert classify_failure("nevetseges", "mit dik jon az es", "mit dik jon az es")[1] == "extra_words"


def test_swallowed_words_go_to_retake():
    assert classify_failure("az a szanitec kem", "a", "a")[1] == "swallowed_words"
    assert classify_failure("oljetek meg mindet ha ha ha", "oljetek meg mindet", "oljetek meg mindet")[1] == "swallowed_words"


def test_asr_disagreement_means_unintelligible():
    assert classify_failure("szep volt tolunk", "sipul tuellunk", "xxxx qqqq jjjj")[1] == "asr_disagree"


def test_completely_different_words_are_not_pronunciation():
    assert classify_failure("kerek egy kolat", "mehetunk haza", "mehetunk haza")[1] == "different_words"


def test_mostly_wrong_sentence_is_mixed():
    # one distorted word among several dropped/added words is not a clean pronunciation error
    assert classify_failure("ne merjek otthagyni a testveremet", "ne merjek otthony ide tegnap ra ma", "ne merjek otthony ide tegnap ra ma")[0] == "retake_other"
