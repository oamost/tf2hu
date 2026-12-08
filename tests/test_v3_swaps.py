"""Live swap learning: strict two-listener hits, decisions, candidate fallback, persistence."""
from run import v3_swaps as S


def test_word_hit_is_strict_for_short_words_and_tolerant_for_long_ones():
    assert S.word_hit("hol a doki van", "doki") and not S.word_hit("hol a dokit", "doki")
    assert S.word_hit("nyer", "nyer") and not S.word_hit("nier ember", "nyer")           # the owner's example
    assert S.word_hit("rendezzuk meg", "rendezzük") and S.word_hit("a jobb oldalra menj", "a jobb oldalra")
    assert not S.word_hit("jobbra menj", "a jobb oldalra")


def test_a_word_counts_only_when_both_listeners_hear_it():
    assert S.take_hit({"hyp": "hol a nyer", "lit": "hol a nyer"}, "nyer")
    assert not S.take_hit({"hyp": "hol a nyer", "lit": "hol a nier"}, "nyer")           # Whisper repairs it, the literal listener does not
    assert S.take_hit({"hyp": "hol a nyer"}, "nyer")


def test_decide():
    assert S.decide(0.1, 0.8, 20, 20) == "keep"
    assert S.decide(0.9, 0.95, 20, 20) == "drop_original_ok"
    assert S.decide(0.4, 0.45, 20, 20) == "drop_no_gain"
    assert S.decide(0.5, 0.2, 20, 20) == "drop_worse"
    assert S.decide(0.2, 0.9, 5, 5) == "undecided"


def _scored(line, o_hits, s_hits):
    sc = {}
    for i, lab in enumerate("ABCDE"):
        sc[f"{line}~{lab}"] = {"verdict": "bad", "hyp": "x doki" if i < o_hits else "x toki", "lit": "x doki" if i < o_hits else "x toki"}
    for i, lab in enumerate("FGHIJ"):
        sc[f"{line}~{lab}"] = {"verdict": "ok", "hyp": "x doktor" if i < s_hits else "x dokter", "lit": "x doktor" if i < s_hits else "x dokter"}
    return sc


def test_learning_drops_a_useless_swap_and_falls_back_to_the_next_candidate(tmp_path):
    st = S.SwapState({"doki": ["doktor", "orvos"]}, tmp_path / "stats.json")
    assert st.current() == {"doki": ("doktor", "")}                                     # no evidence yet: the default candidate is used
    for n in range(3):                                                                  # 3 lines x 5 takes per side = 15 >= MIN_TAKES
        st.record({f"L{n}": [("doki", "doktor")]}, _scored(f"L{n}", o_hits=2, s_hits=2))   # swap not better than the original
    assert st.verdict("doki", "doktor") == "drop_no_gain" and st.current() == {"doki": ("orvos", "")}


def test_learning_keeps_a_proven_swap_and_persists(tmp_path):
    p = tmp_path / "stats.json"
    st = S.SwapState({"doki": ["doktor"]}, p)
    for n in range(3):
        st.record({f"L{n}": [("doki", "doktor")]}, _scored(f"L{n}", o_hits=0, s_hits=5))
    assert st.verdict("doki", "doktor") == "keep"
    again = S.SwapState({"doki": ["doktor"]}, p)
    assert again.current() == {"doki": ("doktor", "")} and again.report()[0]["p_swap"] == 1.0 and again.report()[0]["p_orig"] == 0.0


def test_when_every_candidate_is_dropped_the_word_stays_original(tmp_path):
    st = S.SwapState({"doki": ["doktor"]}, tmp_path / "s.json")
    for n in range(3):
        st.record({f"L{n}": [("doki", "doktor")]}, _scored(f"L{n}", o_hits=5, s_hits=5))
    assert st.current() == {}


def test_a_batch_is_counted_once(tmp_path):
    st = S.SwapState({"doki": ["doktor"]}, tmp_path / "s.json")
    for _ in range(3):
        st.record({"L0": [("doki", "doktor")]}, _scored("L0", 2, 2), batch_id="heavy-000")
    assert st.stats["doki|doktor"]["on"] == 5 and st.stats["doki|doktor"]["sn"] == 5


def test_sound_level_matching_accepts_assimilation_and_rejects_drama_errors():
    assert S.word_hit("ne tojjad", "toljad") and S.word_hit("VÉGYÉTEK EZT", "védjétek")     # spelling != sound, both right
    assert not S.word_hit("hol a kem", "kém") and not S.word_hit("ferrek", "férgek")          # vowel errors count


def test_a_compound_written_as_two_words_is_a_hit():
    assert S.word_hit("az a nehéz fiú egy kém", "nehézfiú") and S.word_hit("a nehézfiú", "nehézfiú")
    assert not S.word_hit("az a képágyús egy kém", "gépágyús") and not S.word_hit("nehéz nap", "nehézfiú")


def test_rebuild_recounts_finished_batches_only(tmp_path):
    import json
    for name, ready in (("b1", True), ("b2", False)):
        wd = tmp_path / "batches" / name
        wd.mkdir(parents=True)
        (wd / "swapped.json").write_text(json.dumps({"L": [["gépágyús", "nehézfiú"]]}))
        g = {f"L~{lab}": {"verdict": "ok", "hyp": "a képágyús", "lit": "a képágyús"} for lab in "ABCDE"}
        g.update({f"L~{lab}": {"verdict": "ok", "hyp": "a nehéz fiú", "lit": "a nehéz fiú"} for lab in "FGHIJ"})
        (wd / "gate.json").write_text(json.dumps(g))
        if ready:
            (wd / "ready.done").write_text("x")
    st = S.rebuild(tmp_path / "stats.json", tmp_path / "batches")
    assert st.stats["gépágyús|nehézfiú"] == {"o": 0, "on": 5, "s": 5, "sn": 5} and "_batches" in st.stats and st.stats["_batches"] == ["b1"]
