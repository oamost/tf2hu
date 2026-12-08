"""Pipeline v3 line review: pure helpers (tags kept, length fit, risky words, answer parsing)."""
from run import pron_v3_lines as L


def test_tags_and_words():
    t = "[delighted][shouting] Unikornis! <redmond> Mindenütt"
    assert L.tags_of(t) == ["[delighted]", "[shouting]", "<redmond>"]
    assert L.words_of(t) == ["unikornis", "mindenütt"]


def test_valid_variant_keeps_tags_and_length():
    orig = "[angry] Hol van a szanitéc?"
    assert L.valid_variant(orig, "[angry] Hol van a doki?")[0]
    assert not L.valid_variant(orig, "Hol van a doki?")[0]                     # tag lost
    assert not L.valid_variant(orig, "[angry] Hol van a doki, mondd már, hol van?")[0]   # too long
    assert not L.valid_variant(orig, orig, require_different=True)[0]          # alternative must differ
    assert L.valid_variant(orig, orig)[0]                                       # primary may equal the original


def test_risky_words_reports_swaps_only_for_risky():
    verdicts = {"szanitéc": ("SWAP", ["doki", "orvos"]), "hol": ("OK", []), "van": ("RISK", [])}
    assert L.risky_in("Hol van a szanitéc?", verdicts) == {"szanitéc": ["doki", "orvos"], "van": []}


def test_parse_answer_collects_complete_rows_only():
    txt = "H-1|[a] Egy|[a] Kettő|[a] Három|[a] Négy\nH-2|csak ennyi\nnoise line\nH-3|x|y|z|w"
    got = L.parse_answer(txt, {"H-1", "H-2", "H-3"})
    assert set(got) == {"H-1", "H-3"} and got["H-1"] == ["[a] Egy", "[a] Kettő", "[a] Három", "[a] Négy"]
