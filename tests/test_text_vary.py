"""Text variety tool: the "ágyú" sentry gag ("őrgépágyú") and per-line reworded takes of repeated words (hermetic, tmp_path only)."""
import pytest

from run import text_vary as tv


# ---------------------------------------------------------------- sentry
@pytest.mark.parametrize("old, new", [
    ("ágyú", "őrgépágyú"),
    ("Ágyú", "Őrgépágyú"),
    ("ÁGYÚ", "ŐRGÉPÁGYÚ"),
    ("ágyút", "őrgépágyút"),
    ("ÁGYÚT", "ŐRGÉPÁGYÚT"),
    ("ágyúmnál", "őrgépágyúmnál"),
    ("ágyúkkal", "őrgépágyúkkal"),
    ("Ágyúrobbantó", "Őrgépágyú-robbantó"),
])
def test_every_ágyú_word_gets_the_sentry_prefix(old, new):
    assert tv.sentry(old) == new


@pytest.mark.parametrize("text", ["gépágyú", "Gépágyús", "őrgépágyú", "a gépágyúk", "gépágyúkkal"])
def test_ágyú_inside_a_word_is_left_alone(text):
    assert tv.sentry(text) == text


def test_ágyú_starts_a_word_after_a_non_letter_and_in_a_sentence():
    assert tv.sentry("A gépágyú és az ágyú.") == "A gépágyú és az őrgépágyú."
    assert tv.sentry("(ágyú)") == "(őrgépágyú)"
    assert tv.sentry("Ágyú! Ágyú!") == "Őrgépágyú! Őrgépágyú!"


def test_sentry_is_idempotent():
    once = tv.sentry("Őrgépágyú és ágyú")
    assert tv.sentry(once) == once


# ---------------------------------------------------------------- reword
def test_reword_replaces_the_words_of_every_tag_group_and_keeps_the_tags():
    text = "[angry] Maga gyilkos. [calm] Rendben."
    assert tv.reword(text, ["Te gyilkos vagy.", "Jó."]) == "[angry] Te gyilkos vagy. [calm] Jó."


def test_reword_keeps_consecutive_tags_and_the_speaker_marker():
    assert tv.reword("<blutarch> [angry][shouting] Tűz!", ["Tűz van!"]) == "<blutarch> [angry][shouting] Tűz van!"
    assert tv.reword("<blutarch> [angry] Maga.", ["Maga ott."]) == "<blutarch> [angry] Maga ott."


def test_a_text_without_tags_takes_exactly_one_segment():
    assert tv.reword("Szia.", ["Hello."]) == "Hello."
    assert tv.reword("<redmond> Szia.", ["Hello."]) == "<redmond> Hello."
    with pytest.raises(ValueError):
        tv.reword("Szia.", ["Hello.", "Szia."])


@pytest.mark.parametrize("text, segments", [
    ("[angry] Maga.", []),
    ("[angry] Maga. [calm] Jó.", ["Csak egy."]),
    ("[angry] Maga.", ["Egy.", "Kettő."]),
])
def test_a_wrong_segment_count_raises(text, segments):
    with pytest.raises(ValueError):
        tv.reword(text, segments)


# ---------------------------------------------------------------- plain
def test_plain_drops_the_tags_keeps_markers_and_normalises_spaces():
    text = "<blutarch> [angry] Maga  gyilkos. [calm]  Rendben."
    assert tv.plain(text) == "<blutarch> Maga gyilkos. Rendben."
    assert tv.plain("") == ""


# ---------------------------------------------------------------- repeated
@pytest.mark.parametrize("text", [
    "Jobbra, jobbra!",
    "Mozgás! Mozgás!",
    "Nem nem nem.",
    "Hát, hát...",
    "Meg mondom, meg mondom, meg mondom.",
    "is is is",
    "a a",
])
def test_repeated_words_are_detected(text):
    assert tv.repeated(text)


@pytest.mark.parametrize("text", [
    "Mozgás! Jobbra!",
    "[laughs] Ha ha ha!",
    "Haha! Hehe!",
    "Na na.",
    "Á, á, á.",
    "Az a ház ott.",
    "",
])
def test_interjections_and_ordinary_lines_are_not_repeated(text):
    assert not tv.repeated(text)


# ---------------------------------------------------------------- apply
IN_TSV = (
    "n\tids\tenglish\ttext_a\n"
    "1\tID1 ID2\tGo, go!\t[angry] Jobbra, jobbra! [calm] Most.\n"
    "2\tID3\tThat cannon.\t[angry] Az ágyú itt van.\n"
    "3\tID4\tFine.\t[angry] Semmi baj.\n"
)
OUT_TSV = "n\tseg1 | seg2\n1\tJobbra! | Most, azonnal.\n"
TRANS_TSV = (
    "id\thungarian\ttts_text\n"
    "ID1\tJobbra, jobbra! Most.\t[angry] Jobbra, jobbra! [calm] Most.\n"
    "ID2\tJobbra, jobbra! Most.\t[angry] Jobbra, jobbra! [calm] Most.\n"
    "ID3\tAz ágyú itt van.\t[angry] Az ágyú itt van.\n"
    "ID4\tSemmi baj.\t[angry] Semmi baj.\n"
)


def _apply_tree(tmp_path, alts: str) -> dict[str, int]:
    root = tmp_path / "vary"
    root.mkdir()
    (root / "in.tsv").write_text(IN_TSV, encoding="utf-8")
    (root / "out.tsv").write_text(OUT_TSV, encoding="utf-8")
    trans = tmp_path / "translation"
    trans.mkdir()
    (trans / "demoman.tsv").write_text(TRANS_TSV, encoding="utf-8")
    table = tmp_path / "emotion_alts.tsv"
    table.write_text(alts, encoding="utf-8")
    counts = tv.apply(root=root, translation_dir=trans, alts_table=table)
    assert counts  # returned for the assertions of the caller
    return counts


def test_apply_rewrites_tts_text_and_hungarian_of_the_changed_ids(tmp_path):
    alts = (
        "text_a\talt1\talt2\n"
        "[angry] Jobbra, jobbra! [calm] Most.\t[upset] Jobbra, jobbra! [calm] Most.\t[sad] Jobbra, jobbra! [calm] Most.\n"
        "[angry] Az ágyú itt van.\t[upset][angry] Az ágyú itt van.\t[sad] Az ágyú itt van.\n"
    )
    counts = _apply_tree(tmp_path, alts)
    rows = {p[0]: p for p in (ln.split("\t") for ln in (tmp_path / "translation" / "demoman.tsv")
                              .read_text(encoding="utf-8").splitlines()[1:])}
    assert rows["ID1"][2] == "[angry] Jobbra! [calm] Most, azonnal."
    assert rows["ID1"][1] == "Jobbra! Most, azonnal."
    assert rows["ID2"][2] == "[angry] Jobbra! [calm] Most, azonnal."
    assert rows["ID3"][2] == "[angry] Az őrgépágyú itt van."
    assert rows["ID3"][1] == "Az őrgépágyú itt van."
    assert rows["ID4"][2] == "[angry] Semmi baj."
    assert counts["ids"] == 3 and counts["texts"] == 3 and counts["reworded"] == 1 and counts["sentried"] == 1


def test_apply_adds_the_reworded_alternatives_of_the_new_texts(tmp_path):
    alts = (
        "text_a\talt1\talt2\n"
        "[angry] Jobbra, jobbra! [calm] Most.\t[upset] Jobbra, jobbra! [calm] Most.\t[sad] Jobbra, jobbra! [calm] Most.\n"
        "[angry] Az ágyú itt van.\t[upset][angry] Az ágyú itt van.\t[sad] Az ágyú itt van.\n"
    )
    counts = _apply_tree(tmp_path, alts)
    table = tv.emotion_alts.load_alts(tmp_path / "emotion_alts.tsv")
    assert table["[angry] Jobbra! [calm] Most, azonnal."] == (
        "[upset] Jobbra! [calm] Most, azonnal.", "[sad] Jobbra! [calm] Most, azonnal.")
    assert table["[angry] Az őrgépágyú itt van."] == (
        "[upset][angry] Az őrgépágyú itt van.", "[sad] Az őrgépágyú itt van.")
    assert counts["alts_added"] == 2 and counts["alts_skipped"] == 0


def test_an_alternative_with_a_different_segment_count_is_dropped(tmp_path):
    alts = (
        "text_a\talt1\talt2\n"
        "[angry] Jobbra, jobbra! [calm] Most.\t[upset] Jobbra, jobbra! [calm] Most.\t[sad] Egy tag, két szó.\n"
    )
    counts = _apply_tree(tmp_path, alts)
    table = tv.emotion_alts.load_alts(tmp_path / "emotion_alts.tsv")
    assert table["[angry] Jobbra! [calm] Most, azonnal."] == (
        "[upset] Jobbra! [calm] Most, azonnal.", "")
    assert counts["alts_skipped"] == 1


def test_prep_writes_one_row_per_distinct_text(tmp_path, monkeypatch):
    items = [("[angry] Jobbra, jobbra!", ["A1", "A2"], "Go, go!"), ("[angry] Az ágyú.", ["B1"], "")]
    monkeypatch.setattr(tv, "todo_texts", lambda: items)
    assert tv.prep(root=tmp_path) == 2
    lines = (tmp_path / "in.tsv").read_text(encoding="utf-8").splitlines()
    assert lines == ["n\tids\tenglish\ttext_a",
                     "1\tA1 A2\tGo, go!\t[angry] Jobbra, jobbra!",
                     "2\tB1\t\t[angry] Az ágyú."]
