"""Text fixes keep the Drama 3 pronunciation workarounds (respelled words) and the line's own direction tags."""
from run import text_fix as X


ROWS = [
    {"id": "P-1", "hungarian": "Szia, Pauling vagyok.", "tts_text": "[calm] Szia, Póling vagyok."},
    {"id": "P-2", "hungarian": "Hé, Pauling!", "tts_text": "[calm] Hé, Póling!"},
    {"id": "S-1", "hungarian": "Az a Gépágyús Kém!", "tts_text": "[worried][emphasis] Az a Gépágyús Kém!"},
]


def test_respell_map_comes_from_lines_where_only_a_word_was_respelled():
    m = X.build_respell(ROWS)
    assert m == {"Pauling": "Póling"}


def test_new_text_keeps_first_group_tags_and_respellings():
    m = X.build_respell(ROWS)
    out = X.new_tts("[calm] Szia, Póling vagyok.", "Hé, Pauling! Új szerződés van.", m)
    assert out.startswith("[calm] Hé, Póling!")
    assert "Új szerződés van." in out and out.count("[calm]") == 2          # fill(): the second sentence inherits the direction


def test_explicit_tags_override_the_old_ones():
    out = X.new_tts("[worried][emphasis] Az a Gépágyús Kém!", "Az a gépágyús egy kém!", {}, tags="[angry][emphasis]")
    assert out == "[angry][emphasis] Az a gépágyús egy kém!"


def test_apply_changes_every_row_with_the_old_text_and_reports_the_rest():
    fixes = {"Az a Gépágyús Kém!": ("Az a gépágyús egy kém!", None)}
    rows = [dict(r) for r in ROWS]
    changed, missing = X.apply_fixes(rows, fixes, {})
    assert changed == ["S-1"] and missing == []
    assert rows[2]["hungarian"] == "Az a gépágyús egy kém!" and rows[2]["tts_text"].endswith("Az a gépágyús egy kém!")
    changed, missing = X.apply_fixes(rows, {"Nincs ilyen sor": ("x", None)}, {})
    assert changed == [] and missing == ["Nincs ilyen sor"]


def test_two_voice_rows_are_left_alone():
    rows = [{"id": "M-1", "hungarian": "Ne higgyenek neki!", "tts_text": "<blutarch> [angry] Ne higgyenek neki! <redmond> [angry] Ne!"}]
    changed, missing = X.apply_fixes(rows, {"Ne higgyenek neki!": ("Ne hallgassanak rá!", None)}, {})
    assert changed == [] and rows[0]["tts_text"].startswith("<blutarch>")


def test_dictionary_report_flags_unmeasured_and_risky_words():
    dic = {"az": {"verdict": "OK"}, "kém": {"verdict": "RISK"}}
    rep = X.dictionary_report({"x": ("Az a kém csavargó!", None)}, dic)
    assert rep == {"unknown": ["a", "csavargó"], "risk": ["kém"]}
