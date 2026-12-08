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


def _row(i, tts, hu=None):
    return {"id": i, "tts_text": tts, "hungarian": hu or tts, "path": f"sound/vo/{i}.mp3", "speaker": "medic"}


VERDICTS = {"szanitéc": ("SWAP", ["doki", "orvos"])}


def test_build_prompt_lists_english_text_and_risky_swaps():
    p = L.build_prompt([_row("M-1", "[angry] Hol a szanitéc?")], VERDICTS, {"sound/vo/M-1.mp3": "Where is the Medic?"})
    assert "M-1" in p and "Where is the Medic?" in p and "szanitéc -> doki || orvos" in p


def test_review_rows_validates_and_falls_back():
    rows = [_row("M-1", "[angry] Hol a szanitéc?"), _row("M-2", "Jó napot kívánok")]
    def ask(prompt):
        return ("M-1|[angry] Hol a doki?|[angry] Hol az orvos?|[angry] Merre a doki?|[angry] Hol a gyógyító?|OK\n"
                "M-2|Jó napot kívánok|Jó napot kívánok|rövid|Egészen más és sokkal hosszabb szöveg ez itt|CHECK")
    got = L.review_rows(rows, VERDICTS, {}, ask)
    assert got["M-1"]["text_a"] == "[angry] Hol a doki?" and len(got["M-1"]["alts"]) == 3 and got["M-1"]["check"] == "OK"
    # M-2: the primary equals the original (allowed); alt1 is identical to the original, alt3 is too long: dropped; "rövid" differs too much in length
    assert got["M-2"]["text_a"] == "Jó napot kívánok" and got["M-2"]["alts"] == [] and got["M-2"]["check"] == "CHECK"


def test_review_rows_unanswered_line_keeps_the_original_and_is_flagged():
    got = L.review_rows([_row("M-3", "Szia")], {}, {}, lambda prompt: "nothing useful")
    assert got["M-3"] == {"text_a": "Szia", "alts": [], "check": "NOANSWER"}


def test_run_speaker_is_resumable_and_writes_a_complete_table(tmp_path):
    rows = [_row(f"M-{i}", f"Szia {i}") for i in range(5)]
    calls = []
    def ask(prompt):
        calls.append(prompt)
        ids = [ln.split()[1] for ln in prompt.splitlines() if ln.startswith("LINE ")]
        return "\n".join(f"{i}|Szia {i[2:]}|Helló {i[2:]}|Üdv {i[2:]}|Csá {i[2:]}|OK" for i in ids)
    L.run_speaker("medic", rows, {}, {}, ask, tmp_path, batch=2)
    out = tmp_path / "medic.tsv"
    lines = out.read_text(encoding="utf-8").splitlines()
    assert lines[0].split("\t") == ["id", "text_a", "alt1", "alt2", "alt3", "check"] and len(lines) == 6 and len(calls) == 3
    calls.clear()
    L.run_speaker("medic", rows, {}, {}, ask, tmp_path, batch=2)        # finished speaker: nothing is asked again
    assert calls == []
