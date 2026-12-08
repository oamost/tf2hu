from common.hu_phon import phon_text, phon_word


def test_spelling_and_sound_variants_meet():
    for written, spoken in (("tolja", "tojja"), ("toljátok", "tojjátok"), ("védjétek", "végyétek"), ("nevetséges", "nevecséges"),
                            ("látja", "láttya"), ("rohanjatok", "rohannyatok"), ("hosszú", "hoszu"), ("őrtorony", "örtorony")):
        assert phon_word(written) == phon_word(spoken), (written, spoken)


def test_real_drama3_errors_stay_different():
    for right, wrong in (("kém", "kem"), ("férgek", "ferrek"), ("nyer", "nier"), ("kapd", "kapt"), ("sírj", "szír"),
                         ("szanitéc", "szaniték"), ("gyerünk", "gerünk"), ("bébi", "beibi")):
        assert phon_word(right) != phon_word(wrong), (right, wrong)


def test_text_level():
    assert phon_text("Toljátok, TOLJÁTOK!") == phon_text("tojjátok tojjátok")
