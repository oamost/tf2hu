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


def test_owner_examples_are_pronunciation_errors():
    # a Hungarian word said with an English-like approximation (owner's examples)
    assert classify_failure("siker", "sziker", "sziker")[0] == "pronunciation"
    assert classify_failure("celtabla", "szeltabla", "szeltabla")[0] == "pronunciation"
    assert classify_failure("a siker kulcsa", "a sziker kulcsa", "a sziker kulcsa")[0] == "pronunciation"


def test_a_clearly_different_word_next_to_a_distorted_one_is_not_pure_pronunciation():
    assert classify_failure("a siker kulcsa", "a sziker mehet", "a sziker mehet")[1] == "different_words"


def test_consensus_needs_both_asr_to_hear_the_same_distorted_word():
    from pipeline.pron_class import consensus_pronunciation
    # both ASRs hear "sziker": a hidden error the gate lets through (CER 0.2)
    assert consensus_pronunciation("siker", "sziker", "sziker")[0] == "pronunciation"
    assert consensus_pronunciation("a siker kulcsa", "a sziker kulcsa", "a sziker kulcsa")[0] == "pronunciation"
    # only one ASR hears it: noise, not an error
    assert consensus_pronunciation("siker", "sziker", "siker") == ("retake_other", "no_consensus")
    # both hear a distorted word but DIFFERENT words are involved
    assert consensus_pronunciation("a siker kulcsa", "a sziker kulcsa", "a siker kulcsa")[1] == "no_consensus"
