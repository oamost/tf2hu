"""run.repair_plan: the repair round's batches and the 20 take texts per line (hermetic)."""

from __future__ import annotations

import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

from run import repair_plan as rp  # noqa: E402

TEN = [f"Szöveg {n}." for n in "abcdefghij"]


def authored(i="E-1", tags1=("[happy]",), tags2=("[excited]",)):
    return {"id": i, "variants": list(TEN), "tags1": list(tags1), "tags2": list(tags2), "kind": "dup", "note": "x"}


def test_label_spec_maps_twenty_labels_to_variant_and_tag_set():
    assert rp.LABELS == "ABCDEFGHIJKLMNOPQRSTUV" and rp.NEW_LABELS == "ABCDEFGHIJKLMNOPQRST"
    assert rp.label_spec("A") == (0, 1) and rp.label_spec("J") == (9, 1)
    assert rp.label_spec("K") == (0, 2) and rp.label_spec("T") == (9, 2)
    assert rp.label_spec("U") == (-1, 1) and rp.label_spec("V") == (-1, 2)


def test_take_texts_compose_every_variant_with_both_tag_sets():
    t = rp.take_texts(authored())
    assert len(t) == 22 and t["U"] == "" and t["A"] == "[happy] Szöveg a." and t["K"] == "[excited] Szöveg a."
    assert t["J"] == "[happy] Szöveg j." and t["T"] == "[excited] Szöveg j."


def test_take_texts_follow_the_sentence_count():
    row = authored(tags1=("[a]", "[b]"), tags2=("[c]", "[d]"))
    row["variants"] = [f"Egy {n}. Kettő {n}!" for n in "abcdefghij"]
    assert rp.take_texts(row)["A"] == "[a] Egy a. [b] Kettő a!"


def test_merge_rows_adds_the_texts_and_keeps_the_line_fields():
    lines = {"E-1": {"id": "E-1", "speaker": "engineer", "path": "sound/vo/e.mp3", "hungarian": "régi"}}
    merged = rp.merge_rows(lines, {"E-1": authored()})
    assert merged["E-1"]["hungarian"] == "régi" and merged["E-1"]["text_A"] == "[happy] Szöveg a." and merged["E-1"]["text_T"] == "[excited] Szöveg j."


def test_batches_are_per_speaker_and_phase_and_stable():
    lines = {f"E-{n}": {"id": f"E-{n}", "speaker": "engineer", "path": "sound/vo/e.mp3"} for n in range(1, 6)}
    lines["E-9"] = {"id": "E-9", "speaker": "engineer", "path": "sound/vo/mvm/e.mp3"}
    lines["S-1"] = {"id": "S-1", "speaker": "scout", "path": "sound/vo/s.mp3"}
    plan = rp.build_plan(lines, set(lines), size=2)
    assert [b.id for b in plan] == ["r1-engineer-000", "r1-engineer-001", "r1-engineer-002", "r1-scout-000", "r1-engineer-mvm-000"] or \
           [b.id for b in plan] == ["r1-engineer-000", "r1-engineer-001", "r1-engineer-002", "r1-engineer-mvm-000", "r1-scout-000"]
    assert plan[0].ids == ("E-1", "E-2") and plan[2].ids == ("E-5",)
    assert rp.build_plan(lines, set(lines), size=2) == plan                       # deterministic


def test_only_authored_ids_are_planned():
    lines = {"E-1": {"id": "E-1", "speaker": "engineer", "path": "p.mp3"}, "E-2": {"id": "E-2", "speaker": "engineer", "path": "p2.mp3"}}
    assert [b.ids for b in rp.build_plan(lines, {"E-2"}, size=5)] == [("E-2",)]


def test_load_authored_reads_all_files_and_rejects_duplicates(tmp_path):
    line = "E-1\t" + " || ".join(TEN) + "\t[happy]\t[excited]\tdup\tx\n"
    (tmp_path / "a.tsv").write_text("id\tvariants\ttags1\ttags2\tkind\tnote\n" + line, encoding="utf-8")
    assert list(rp.load_authored(tmp_path)) == ["E-1"]
    (tmp_path / "b.tsv").write_text(line, encoding="utf-8")
    import pytest
    with pytest.raises(ValueError):
        rp.load_authored(tmp_path)


def test_new_batches_continue_the_numbering_for_unplanned_ids():
    lines = {f"E-{n}": {"id": f"E-{n}", "speaker": "engineer", "path": "p.mp3"} for n in range(1, 5)}
    plan = rp.build_plan(lines, {"E-1", "E-2"}, size=2)
    assert [b.id for b in plan] == ["r1-engineer-000"]
    fresh = rp.new_batches(plan, lines, set(lines), size=2)
    assert [(b.id, b.ids) for b in fresh] == [("r1-engineer-001", ("E-3", "E-4"))]


def test_the_old_text_is_rendered_two_ways_with_the_alternative_tag_set():
    lines = {"E-1": {"id": "E-1", "speaker": "engineer", "path": "p.mp3", "text_a": "[angry] Régi szöveg."}}
    alts = {"[angry] Régi szöveg.": ("[calm] Régi szöveg.", "[sad] Régi szöveg.")}
    m = rp.merge_rows(lines, {"E-1": authored()}, alts)["E-1"]
    assert m["text_U"] == "[angry] Régi szöveg." and m["text_V"] == "[calm] Régi szöveg." and m["text_A"] == "[happy] Szöveg a."
    plain = rp.merge_rows(lines, {"E-1": authored()}, {})["E-1"]
    assert plain["text_U"] == "[angry] Régi szöveg." and plain["text_V"] == ""                 # no alternative known: only one old take
    none = rp.merge_rows({"E-1": {"id": "E-1", "speaker": "engineer", "path": "p.mp3"}}, {"E-1": authored()}, alts)["E-1"]
    assert none["text_U"] == "" and none["text_V"] == ""
