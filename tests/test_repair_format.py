"""run.repair_format + run.repair_check: the authoring file of repair round R1 and its hard constraints (hermetic, no GPU)."""

from __future__ import annotations

import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

from run import repair_check as rc  # noqa: E402
from run import repair_format as rf  # noqa: E402

TEN = [f"Variáns {w} szöveg." for w in ("egy", "kettő", "három", "négy", "öt", "hat", "hét", "nyolc", "kilenc", "tíz")]


def row(**kw):
    base = {"id": "E-1", "variants": TEN, "tags1": ["[happy]"], "tags2": ["[excited]"], "kind": "dup", "note": "x"}
    base.update(kw)
    return base


CTX = {"dur": 3.0, "current_rate": 3.0, "missed": {}, "other_texts": set(), "dict": {}, "allowed_tags": {"[happy]", "[excited]", "[whispering]", "[angry]"}}


def test_sentences_split_on_end_marks():
    assert rf.sentences("Mi? Ne! Azt ne!") == ["Mi?", "Ne!", "Azt ne!"]
    assert rf.sentences("Egy mondat.") == ["Egy mondat."]


def test_syllables_count_vowels():
    assert rf.syllables("Nyomás már!") == 3
    assert rf.syllables("[angry] Küzdjenek!") == 3        # tags do not count


def test_compose_puts_the_tags_in_front_of_every_sentence():
    assert rf.compose("Mi? Ne!", ["[scared]", "[angry][shouting]"]) == "[scared] Mi? [angry][shouting] Ne!"


def test_parse_line_roundtrip():
    line = "E-1\tegy || kettő\t[happy] | [angry]\t[excited] | [angry]\tdup pron\tmegjegyzés"
    got = rf.parse_line(line)
    assert got == {"id": "E-1", "variants": ["egy", "kettő"], "tags1": ["[happy]", "[angry]"], "tags2": ["[excited]", "[angry]"],
                   "kind": "dup pron", "note": "megjegyzés"}


def test_a_good_row_passes():
    assert rc.check_row(row(), CTX) == []


def test_ten_unique_variants_are_required():
    errs = rc.check_row(row(variants=TEN[:9]), CTX)
    assert any("10 variants" in e for e in errs)
    dup = TEN[:9] + ["variáns EGY szöveg!"]
    assert any("unique" in e for e in rc.check_row(row(variants=dup), CTX))


def test_tags_must_be_in_the_vocabulary_and_aligned():
    assert any("unknown tag" in e for e in rc.check_row(row(tags1=["[nonsense]"]), CTX))
    assert any("sentence" in e for e in rc.check_row(row(tags1=["[happy]", "[angry]"]), CTX))      # one sentence, two tag groups
    assert any("differ" in e for e in rc.check_row(row(tags2=["[happy]"]), CTX))


def test_brackets_ellipsis_and_caps_are_forbidden_in_the_text():
    bad = TEN[:9] + ["Ez [happy] rossz."]
    assert any("bracket" in e for e in rc.check_row(row(variants=bad), CTX))
    bad = TEN[:9] + ["Ez… rossz."]
    assert any("ellipsis" in e for e in rc.check_row(row(variants=bad), CTX))
    bad = TEN[:9] + ["Ez RÉGEN rossz."]
    assert any("caps" in e.lower() for e in rc.check_row(row(variants=bad), CTX))


def test_timing_limit_is_the_original_low_threshold():
    long_variant = "Ez egy nagyon hosszú mondat amelyet lehetetlen elmondani ennyi idő alatt."
    errs = rc.check_row(row(variants=TEN[:9] + [long_variant]), CTX)
    assert any("syllables/s" in e for e in errs)


def test_max_rate_only_relaxes_the_syllable_limit():
    mid = "Ez egy hosszú mondat amelyet még el lehet mondani gyorsan."      # 18 syllables / 3.0 s = 6.0
    high = "Ez egy rendkívül hosszú és bonyolult mondat amelyet senki sem tud ilyen gyorsan elmondani."
    assert 4.5 < rf.syllables(mid) / CTX["dur"] <= 7.0 and rf.syllables(high) / CTX["dur"] > 7.0
    mid_row, high_row = row(variants=TEN[:9] + [mid]), row(variants=TEN[:9] + [high])
    assert any("syllables/s" in e for e in rc.check_row(mid_row, CTX))                     # the default limit is 4.5
    assert rc.check_row(mid_row, {**CTX, "max_rate": 7.0}) == []                           # the owner's max-rate relaxes it
    assert any("syllables/s" in e for e in rc.check_row(high_row, {**CTX, "max_rate": 7.0}))   # above it: still an error
    assert rc.check_row(high_row, {**CTX, "max_rate": 20.0}) == []                         # relax only: a higher flag allows more


def test_main_max_rate_flag_reaches_the_rows(tmp_path, monkeypatch):
    from common import paths as cpaths
    monkeypatch.setattr(cpaths, "STATE", tmp_path / "state")
    (tmp_path / "state").mkdir()
    (tmp_path / "state" / "lines.tsv").write_text("id\tpath\tspeaker\trule\tcategory\thungarian\n", encoding="utf-8")
    dossier = tmp_path / "dossier"
    dossier.mkdir()
    (dossier / "engineer.tsv").write_text("id\tspeaker\tdur\thu\tmissed\nE-1\tengineer\t3.0\tValami más szöveg.\t\n", encoding="utf-8")
    mid = "Ez egy hosszú mondat amelyet még el lehet mondani gyorsan."
    auth = tmp_path / "auth.tsv"
    auth.write_text(rf.dump_line(row(variants=TEN[:9] + [mid])) + "\n", encoding="utf-8")
    empty = tmp_path / "empty.tsv"
    empty.write_text("word\tverdict\tp_measured\tevidence\n", encoding="utf-8")
    assert rc.main([str(auth), "--dossier", str(dossier), "--dict", str(empty)]) == 1      # 6.0 syllables/s > 4.5
    assert rc.main([str(auth), "--dossier", str(dossier), "--dict", str(empty), "--max-rate", "7"]) == 0


def test_heavily_missed_words_are_forbidden():
    ctx = {**CTX, "missed": {"szöveg": 9}}
    assert any("szöveg" in e and "missed" in e for e in rc.check_row(row(), ctx))


def test_swap_verdict_words_are_forbidden_risk_words_warn():
    ctx = {**CTX, "dict": {"szöveg": ("SWAP", "0.30")}}
    assert any("SWAP" in e for e in rc.check_row(row(), ctx))
    ctx = {**CTX, "dict": {"szöveg": ("RISK", "0.60")}}
    assert rc.check_row(row(), ctx) == []                       # a RISK word only warns
    assert rc.warnings(row(), ctx)


def test_variants_must_not_repeat_another_line_of_the_speaker():
    ctx = {**CTX, "other_texts": {rf.norm(TEN[3])}}
    assert any("another line" in e for e in rc.check_row(row(), ctx))


def test_character_names_are_exempt_from_the_missed_rule():
    ctx = {**CTX, "missed": {"szöveg": 10}, "dict": {"szöveg": ("RISK", "0.6", "NAME")}}
    assert rc.check_row(row(), ctx) == []


def test_words_unreliable_in_our_own_takes_are_forbidden_or_warned():
    ctx = {**CTX, "wstats": {"szöveg": (40, 8)}}                 # heard in 20 %
    assert any("heard in only 8/40" in e for e in rc.check_row(row(), ctx))
    ctx = {**CTX, "wstats": {"szöveg": (40, 20)}}                # 50 %: only a warning
    assert rc.check_row(row(), ctx) == [] and any("unreliable" in w for w in rc.warnings(row(), ctx))
    ctx = {**CTX, "wstats": {"szöveg": (5, 0)}}                  # too little evidence
    assert rc.check_row(row(), ctx) == []


def test_our_own_measurement_overrides_an_old_swap_verdict():
    ctx = {**CTX, "dict": {"szöveg": ("SWAP", "0.40", "MEASURED")}, "wstats": {"szöveg": (200, 180)}}      # heard in 90 % of 200 takes
    assert rc.check_row(row(), ctx) == []
    ctx = {**CTX, "dict": {"szöveg": ("SWAP", "0.40", "MEASURED")}, "wstats": {"szöveg": (200, 100)}}
    assert any("SWAP" in e for e in rc.check_row(row(), ctx))


def test_an_owner_mandated_word_is_exempt_from_the_swap_error():
    ctx = {**CTX, "dict": {"szöveg": ("SWAP", "0.30")}}
    assert any("SWAP" in e for e in rc.check_row(row(), ctx))           # without the allow list it is an error
    assert rc.check_row(row(), {**ctx, "allow": {"szöveg"}}) == []


def test_an_owner_mandated_word_is_exempt_from_the_missed_error():
    ctx = {**CTX, "missed": {"szöveg": 9}}
    assert any("missed" in e for e in rc.check_row(row(), ctx))
    assert rc.check_row(row(), {**ctx, "allow": {"szöveg"}}) == []
    ctx = {**CTX, "wstats": {"szöveg": (40, 8)}}                        # the heard-in-only error too
    assert any("heard in only" in e for e in rc.check_row(row(), ctx))
    assert rc.check_row(row(), {**ctx, "allow": {"szöveg"}}) == []


def test_main_allow_flag_exempts_the_words(tmp_path, monkeypatch):
    from common import paths as cpaths
    monkeypatch.setattr(cpaths, "STATE", tmp_path / "state")
    (tmp_path / "state").mkdir()
    (tmp_path / "state" / "lines.tsv").write_text("id\tpath\tspeaker\trule\tcategory\thungarian\n", encoding="utf-8")
    dossier = tmp_path / "dossier"
    dossier.mkdir()
    (dossier / "engineer.tsv").write_text("id\tspeaker\tdur\thu\tmissed\nE-1\tengineer\t3.0\tValami más szöveg.\t\n", encoding="utf-8")
    auth = tmp_path / "auth.tsv"
    auth.write_text(rf.dump_line(row()) + "\n", encoding="utf-8")
    swap = tmp_path / "swap.tsv"
    swap.write_text("word\tverdict\tp_measured\tevidence\nszöveg\tSWAP\t0.30\t\n", encoding="utf-8")
    assert rc.main([str(auth), "--dossier", str(dossier), "--dict", str(swap)]) == 1      # the SWAP word is reported
    assert rc.main([str(auth), "--dossier", str(dossier), "--dict", str(swap), "--allow", "szöveg"]) == 0
    assert rc.main([str(auth), "--dossier", str(dossier), "--dict", str(swap), "--allow", "más", "--allow", "SZÖVEG"]) == 0
    assert rc.main([str(auth), "--dossier", str(dossier), "--dict", str(swap), "--allow", "más", "--allow", "egy"]) == 1  # not the SWAP word


def test_main_dict_flag_selects_the_dictionary(tmp_path, monkeypatch):
    from common import paths as cpaths
    monkeypatch.setattr(cpaths, "STATE", tmp_path / "state")
    (tmp_path / "state").mkdir()
    (tmp_path / "state" / "lines.tsv").write_text("id\tpath\tspeaker\trule\tcategory\thungarian\n", encoding="utf-8")
    dossier = tmp_path / "dossier"
    dossier.mkdir()
    (dossier / "engineer.tsv").write_text("id\tspeaker\tdur\thu\tmissed\nE-1\tengineer\t3.0\tValami más szöveg.\t\n", encoding="utf-8")
    auth = tmp_path / "auth.tsv"
    auth.write_text(rf.dump_line(row()) + "\n", encoding="utf-8")
    swap = tmp_path / "swap.tsv"
    swap.write_text("word\tverdict\tp_measured\tevidence\nszöveg\tSWAP\t0.30\t\n", encoding="utf-8")
    ok = tmp_path / "ok.tsv"
    ok.write_text("word\tverdict\tp_measured\tevidence\nszöveg\tOK\t0.99\t\n", encoding="utf-8")
    assert rc.main([str(auth), "--dossier", str(dossier), "--dict", str(swap)]) == 1      # the SWAP word is reported
    assert rc.main([str(auth), "--dossier", str(dossier), "--dict", str(ok)]) == 0       # the permissive dictionary passes
