from pipeline.sentence_tags import fill, untagged_sentences


def test_inherits_direction_per_sentence():
    assert fill("[worried][shouting] Riadó! Foglalják a középső pontot!") == \
        "[worried][shouting] Riadó! [worried][shouting] Foglalják a középső pontot!"


def test_exclamation_gets_emphasis_without_delivery():
    assert fill("[sarcastic] Szép munka. Tegyenek valamit!") == \
        "[sarcastic] Szép munka. [sarcastic][emphasis] Tegyenek valamit!"


def test_question_and_statement_inherit_unchanged():
    assert fill("[confused] Mi az? Hogy csinálta ezt?") == "[confused] Mi az? [confused] Hogy csinálta ezt?"


def test_authored_groups_win_and_events_are_not_carried():
    text = "[mocking] Bolond! [laughing] Haha! Dehogynem. [angry][shouting] Megölünk! Mind!"
    assert fill(text) == ("[mocking] Bolond! [laughing] Haha! [mocking] Dehogynem. [angry][shouting] Megölünk! "
                          "[angry][shouting] Mind!")


def test_inline_group_updates_direction():
    assert fill("[calm] Nyugalom, [angry] most már elég. Menjenek.") == \
        "[calm] Nyugalom, [angry] most már elég. [angry] Menjenek."


def test_ellipsis_inside_sentence_is_not_a_boundary():
    assert fill("[surprised] Ön... öhm... hűha!") == "[surprised] Ön... öhm... hűha!"


def test_idempotent_and_counts():
    text = "[excited][shouting] Végre! Első vér! Milyen gyorsan."
    once = fill(text)
    assert fill(once) == once
    assert untagged_sentences(text) == 2 and untagged_sentences(once) == 0


def test_two_voice_markers_reset_direction():
    text = "<blutarch> [angry] Redmond! Hallod? <redmond> Hallom. Persze!"
    assert fill(text) == "<blutarch> [angry] Redmond! [angry] Hallod? <redmond> Hallom. Persze!"


def test_three_tag_cap_keeps_delivery():
    assert fill("[angry][frustrated][upset] Elég. Most!") == \
        "[angry][frustrated][upset] Elég. [angry][frustrated][emphasis] Most!"


def test_untagged_text_untouched():
    assert fill("Szia. Hogy vagy?") == "Szia. Hogy vagy?"
