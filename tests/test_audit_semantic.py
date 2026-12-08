from run import audit_semantic as A


def test_wer_basics():
    assert A.wer("Turn your head and cough", "turn your head and cough!") == 0.0
    assert A.wer("a b c d", "a x c d") == 0.25


def test_suspect_needs_a_reliable_source_and_a_low_similarity():
    off = "That is not a hat! That is an excuse to kick your ass!"
    assert A.is_suspect(0.10, off, off)                                  # sources agree, meaning far apart: a real error
    assert not A.is_suspect(0.70, off, off)                              # fine translation
    assert not A.is_suspect(0.10, off, "Hohohohohohohoho")               # the official text and Whisper disagree: source unreliable
    assert not A.is_suspect(0.10, "way to go", "way to go")              # too short to judge
