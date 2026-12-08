"""Tolerant gate for lines of at most 3 words (pipeline v3; analysis in agent/reports/gate-short-lines.md)."""
from run import tts_verify as tv


def test_accent_fold_accepts_ekezet():
    assert tv.tolerant_ok("döntetlen szar", "dontetlen szar")


def test_doktor_abbreviation_and_one_char_prefix():
    assert tv.tolerant_ok("doktor csináld", "dr csináld")
    assert tv.tolerant_ok("most doki", "amost doki")


def test_interjection_only_equivalent():
    assert tv.tolerant_ok("hehehe", "haha")
    assert not tv.tolerant_ok("hehehe", "kutya")


def test_char_cer_025_and_wer_05():
    assert tv.tolerant_ok("védjetek engem", "végyetek engem")          # one wrong word, small char error
    assert not tv.tolerant_ok("védjetek engem", "mást akarok mondani")


def test_rejects_completely_different_takes():
    assert not tv.tolerant_ok("micsoda ostobaság", "teljesen más szöveg")
    assert not tv.tolerant_ok("tűz", "víz")


def test_long_lines_unchanged():
    assert not tv.tolerant_ok("ez egy négy szavas sor", "ez egy négy szavas sar")


def test_evaluate_uses_the_tolerant_rule_only_for_short_lines():
    short = tv.evaluate("most doki", "amost doki")
    assert short["verdict"] == "ok" and short["metric"] == "tolerant"
    assert tv.evaluate("most doki", "tök más")["verdict"] == "bad"
    longer = tv.evaluate("ez egy négy szavas sor itt", "ez egy négy szavas sar itt")
    assert longer["metric"] != "tolerant"


def test_same_sound_different_spelling_is_ok_for_any_length():
    res = tv.evaluate("Toljad, toljad a kocsit!", "tojjad tojjad a kocsit")
    assert res["verdict"] == "ok" and res["metric"] == "phonetic"
    assert tv.evaluate("hol a kém", "hol a kem")["verdict"] == "ok"       # 3 words: strict WER limit 0.34 still lets one word slip
