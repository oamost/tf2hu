"""Ten takes, ten different word-swap variants (owner 2026-12-09): every take of a line gets its own variant of the text
(original, each candidate of each swappable word, their combinations) as far as the swap table has them."""
import json

from run import v3_plan as P
from run import v3_swaps as S

OPT = {"doki": [("doktor", ""), ("orvos", "")], "kém": [("ügynök", "")]}


def texts(vs):
    return [t for t, _ in vs]


def test_a_line_without_swappable_words_has_ten_identical_takes():
    vs = P.take_variants("[calm] Szép munka.", OPT)
    assert len(vs) == 10 and set(texts(vs)) == {"[calm] Szép munka."} and all(ch == [] for _, ch in vs)


def test_one_word_one_candidate_keeps_the_old_five_and_five_split():
    vs = P.take_variants("Hol a doki?", {"doki": [("doktor", "")]})
    assert texts(vs) == ["Hol a doki?"] * 5 + ["Hol a doktor?"] * 5          # A-E original, F-J swapped, exactly as before
    assert vs[5][1] == [("doki", "doktor")] and vs[0][1] == []


def test_one_word_two_candidates_makes_three_variants_original_first():
    vs = P.take_variants("Hol a doki?", {"doki": [("doktor", ""), ("orvos", "")]})
    assert len(set(texts(vs))) == 3 and texts(vs)[0] == "Hol a doki?"
    assert [t for t in texts(vs)] == ["Hol a doki?"] * 4 + ["Hol a doktor?"] * 3 + ["Hol az orvos?"] * 3     # the article agrees


def test_combinations_give_up_to_ten_distinct_variants_fewest_swaps_first():
    vs = P.take_variants("A doki és a kém.", OPT)                              # (1+2) x (1+1) = 6 variants
    assert len(set(texts(vs))) == 6 and texts(vs)[0] == "A doki és a kém."
    swaps = [len(ch) for _, ch in vs]
    assert swaps == sorted(swaps)                                                 # original, single swaps, then the pair
    many = P.take_variants("doki doki doki kém", {"doki": [("a", ""), ("b", ""), ("c", "")], "kém": [("x", ""), ("y", "")]})
    assert len(set(texts(many))) == 10                                            # more combinations than takes: the first ten are used


def test_unless_blocks_a_candidate_for_that_line_only():
    opt = {"doki": [("doktor", "orvos")]}
    assert set(texts(P.take_variants("Az orvos doki.", opt))) == {"Az orvos doki."}
    assert len(set(texts(P.take_variants("Hol a doki?", opt)))) == 2


def test_swap_pool_lists_the_usable_candidates_per_word():
    assert P.swap_pool("A doki és a kém és a doki.", OPT) == {"doki": ["doktor", "orvos"], "kém": ["ügynök"]}
    assert P.swap_pool("Semmi.", OPT) == {}


def _scored(line, hit_orig, hit_cand, variants):
    out = {}
    for lab, changes in variants.items():
        word = "doktor" if changes else "doki"
        good = (word == "doki" and hit_orig) or (word == "doktor" and hit_cand)
        out[f"{line}~{lab}"] = {"verdict": "ok", "hyp": f"x {word}" if good else "x toki", "lit": f"x {word}" if good else "x toki"}
    return out


def test_record_counts_original_and_each_candidate_from_the_takes_that_used_them(tmp_path):
    st = S.SwapState({"doki": ["doktor", "orvos"]}, tmp_path / "s.json")
    takes = {lab: [] for lab in "ABCD"} | {lab: [["doki", "doktor"]] for lab in "EFG"} | {lab: [["doki", "orvos"]] for lab in "HIJ"}
    info = {"L": {"words": {"doki": ["doktor", "orvos"]}, "takes": takes}}
    scored = _scored("L", True, True, takes)
    for lab in "HIJ":
        scored[f"L~{lab}"] = {"verdict": "ok", "hyp": "x orvos", "lit": "x orvos"}
    st.record(info, scored)
    assert st.stats["doki|doktor"] == {"o": 4, "on": 4, "s": 3, "sn": 3}              # originals = the takes WITHOUT any doki swap (A-D)
    assert st.stats["doki|orvos"] == {"o": 4, "on": 4, "s": 3, "sn": 3}


def test_legacy_record_format_still_counts_five_against_five(tmp_path):
    st = S.SwapState({"doki": ["doktor"]}, tmp_path / "s.json")
    sc = {f"L~{lab}": {"verdict": "ok", "hyp": "x doki", "lit": "x doki"} for lab in "ABCDE"} | {f"L~{lab}": {"verdict": "ok", "hyp": "x doktor", "lit": "x doktor"} for lab in "FGHIJ"}
    st.record({"L": [("doki", "doktor")]}, sc)
    assert st.stats["doki|doktor"] == {"o": 5, "on": 5, "s": 5, "sn": 5}


def test_options_lists_every_candidate_not_yet_dropped(tmp_path):
    st = S.SwapState({"doki": [("doktor", ""), ("orvos", "")]}, tmp_path / "s.json")
    assert st.options() == {"doki": [("doktor", ""), ("orvos", "")]}
    for n in range(3):
        st.record({f"L{n}": [("doki", "doktor")]}, {f"L{n}~{lab}": {"verdict": "ok", "hyp": "x doki" if lab in "ABCDE" else "x toki",
                                                                      "lit": "x doki" if lab in "ABCDE" else "x toki"} for lab in "ABCDEFGHIJ"})
    assert st.options() == {"doki": [("orvos", "")]}                                # doktor proven worse: only orvos remains
