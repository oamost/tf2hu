"""Per-sentence shouting (owner 2026-12-10): only the segments the reviewer keeps stay loud, the others get [emphasis] and lose the "!"."""
from run import shout_soften as ss


def test_nothing_kept_turns_every_shout_into_emphasis_and_drops_the_exclamation():
    assert ss.soften("[angry][shouting] Elég! [calm] Menj.", set()) == "[angry][emphasis] Elég. [calm] Menj."


def test_only_the_kept_segment_still_shouts():
    text = "[scared][shouting] Tűz! [scared][shouting] Fuss! [angry][screaming] Neee!"
    assert ss.soften(text, {3}) == "[scared][emphasis] Tűz. [scared][emphasis] Fuss. [angry][screaming] Neee!"


def test_no_duplicate_emphasis_and_question_exclamation_stays_a_question():
    assert ss.soften("[angry][emphasis][shouting] Mi?! Nem!", set()) == "[angry][emphasis] Mi? Nem."


def test_speaker_markers_and_leading_text_survive():
    text = "<blutarch> [angry][shouting] Maguk ott! <redmond> [calm] Mindegy."
    assert ss.soften(text, set()) == "<blutarch> [angry][emphasis] Maguk ott. <redmond> [calm] Mindegy."
    assert ss.soften(text, {1}) == text


def test_decisions_are_parsed_from_the_compact_form():
    assert ss.parse_keep("3\n7:2\n12:1,3\n# note\n") == {3: None, 7: {2}, 12: {1, 3}}
