"""Emotion variety (owner 2026-12-09): the no-reference takes D, I carry the first alternative tag set and E, J the second;
the word-swap axis (A-E original word, F-J swapped) stays independent of it."""
from run import v3_plan as P

MAIN = "[angry][shouting] Hol a doki?"
ALT1 = "[worried][shouting] Hol a doki?"
ALT2 = "[confused][shouting] Hol a doki?"


def texts(vs):
    return [t for t, _ in vs]


def test_without_alternatives_nothing_changes():
    assert P.emotion_variants(MAIN, {}, {}) == P.take_variants(MAIN, {})


def test_takes_d_e_i_j_carry_the_alternative_tags():
    vs = P.emotion_variants(MAIN, {}, {MAIN: (ALT1, ALT2)})
    assert texts(vs) == [MAIN, MAIN, MAIN, ALT1, ALT2, MAIN, MAIN, MAIN, ALT1, ALT2]          # A B C D E / F G H I J


def test_the_swap_axis_is_kept_on_the_alternative_takes():
    opt = {"doki": [("doktor", "")]}
    vs = P.emotion_variants(MAIN, opt, {MAIN: (ALT1, ALT2)})
    assert texts(vs) == [MAIN] * 3 + [ALT1, ALT2] + ["[angry][shouting] Hol a doktor?"] * 3 + ["[worried][shouting] Hol a doktor?", "[confused][shouting] Hol a doktor?"]
    assert [ch for _, ch in vs] == [ch for _, ch in P.take_variants(MAIN, opt)]               # the swap statistics see the same changes


def test_a_missing_second_alternative_leaves_those_takes_on_the_main_tags():
    vs = P.emotion_variants(MAIN, {}, {MAIN: (ALT1, "")})
    assert texts(vs)[3:5] == [ALT1, MAIN] and texts(vs)[8:] == [ALT1, MAIN]
