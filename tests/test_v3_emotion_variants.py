"""Emotion variety (owner 2026-12-09): the no-reference takes D, I carry the first alternative tag set and E, J the second;
the word-swap axis (A-E original word, F-J swapped) stays independent of it.

Owner 2026-12-10: the no-reference takes (D/E/I/J) must never shout either, so in their text a [shouting]/[screaming] tag
becomes [emphasis], or is dropped when that tag group already has [emphasis] (no duplicate).  Every other take keeps its tags.
"""
from run import v3_plan as P

MAIN = "[angry][shouting] Hol a doki?"
SOFT = "[angry][emphasis] Hol a doki?"
ALT1 = "[worried][shouting] Hol a doki?"
ALT2 = "[confused][shouting] Hol a doki?"
SOFT1 = "[worried][emphasis] Hol a doki?"
SOFT2 = "[confused][emphasis] Hol a doki?"
KEEP = (0, 1, 2, 5, 6, 7)          # A B C / F G H


def texts(vs):
    return [t for t, _ in vs]


def test_without_alternatives_the_no_reference_takes_stop_shouting():
    base = P.take_variants(MAIN, {})
    vs = P.emotion_variants(MAIN, {}, {})
    assert texts(vs) == [MAIN, MAIN, MAIN, SOFT, SOFT, MAIN, MAIN, MAIN, SOFT, SOFT]         # A B C D E / F G H I J
    assert all(vs[i] == base[i] for i in KEEP)                                              # every other take is unchanged
    assert [ch for _, ch in vs] == [ch for _, ch in base]                                   # the swap statistics do not change


def test_takes_d_e_i_j_carry_the_alternative_tags_without_the_shout():
    vs = P.emotion_variants(MAIN, {}, {MAIN: (ALT1, ALT2)})
    assert texts(vs) == [MAIN, MAIN, MAIN, SOFT1, SOFT2, MAIN, MAIN, MAIN, SOFT1, SOFT2]
    assert [ch for _, ch in vs] == [ch for _, ch in P.take_variants(MAIN, {})]


def test_the_swap_axis_is_kept_on_the_alternative_takes():
    opt = {"doki": [("doktor", "")]}
    vs = P.emotion_variants(MAIN, opt, {MAIN: (ALT1, ALT2)})
    assert texts(vs) == [MAIN] * 3 + [SOFT1, SOFT2] + ["[angry][shouting] Hol a doktor?"] * 3 + [
        "[worried][emphasis] Hol a doktor?", "[confused][emphasis] Hol a doktor?"]
    assert [ch for _, ch in vs] == [ch for _, ch in P.take_variants(MAIN, opt)]               # the swap statistics see the same changes


def test_a_missing_second_alternative_leaves_those_takes_on_the_main_tags():
    vs = P.emotion_variants(MAIN, {}, {MAIN: (ALT1, "")})
    assert texts(vs)[3:5] == [SOFT1, SOFT] and texts(vs)[8:] == [SOFT1, SOFT]


def test_a_screaming_tag_is_softened_too():
    text = "[angry][screaming] Hol a doki?"
    vs = P.emotion_variants(text, {}, {})
    assert texts(vs)[3:5] == ["[angry][emphasis] Hol a doki?"] * 2 and texts(vs)[:3] == [text] * 3


def test_a_group_that_already_has_emphasis_only_loses_the_loud_tag():
    for text, want in (("[shouting][emphasis] Hol a doki?", "[emphasis] Hol a doki?"),
                       ("[proud][emphasis][shouting] Fentről!", "[proud][emphasis] Fentről!")):
        vs = P.emotion_variants(text, {}, {})
        assert texts(vs)[3] == want and texts(vs)[4] == want                                  # D and E: no duplicate [emphasis]
        assert texts(vs)[0] == text                                                           # take A keeps the shout


def test_speaker_markers_and_other_tag_groups_stay_untouched():
    text = "<redmond> [worried][shouting] Varázslatok! <blutarch> [angry] Ne higgyenek!"
    vs = P.emotion_variants(text, {}, {})
    assert texts(vs)[3] == "<redmond> [worried][emphasis] Varázslatok! <blutarch> [angry] Ne higgyenek!"
    assert texts(vs)[0] == text
