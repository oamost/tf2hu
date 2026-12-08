"""Pipeline v3 planner: which lines get synthesised, in which stable batches, with which seeds."""
from run import v3_plan
from run.tts_batch import seed_for


def _row(i, speaker="heavy", category="speech", rule="tts"):
    return {"id": i, "speaker": speaker, "category": category, "rule": rule, "path": f"vo/{i}.mp3"}


def test_only_tts_speech_rows_are_planned():
    rows = [_row("A-1"), _row("A-2", rule="copy"), _row("A-3", category="nonspeech"), _row("A-4", rule="rvc_only")]
    assert [r["id"] for r in v3_plan.select_rows(rows)] == ["A-1"]


def test_batches_are_stable_and_capped():
    rows = [_row(f"H-{n:03d}") for n in range(70)] + [_row(f"S-{n:03d}", speaker="scout") for n in range(5)]
    first = v3_plan.batches(rows, size=32)
    again = v3_plan.batches(list(reversed(rows)), size=32)
    assert [b.id for b in first] == [b.id for b in again]
    assert [b.id for b in first] == ["heavy-000", "heavy-001", "heavy-002", "scout-000"]   # busiest speaker first
    assert [len(b.ids) for b in first] == [32, 32, 6, 5]
    assert first[0].ids == tuple(f"H-{n:03d}" for n in range(32))


def test_every_line_is_in_exactly_one_batch():
    rows = [_row(f"X-{n}") for n in range(100)]
    ids = [i for b in v3_plan.batches(rows, size=32) for i in b.ids]
    assert sorted(ids) == sorted(r["id"] for r in rows) and len(ids) == len(set(ids))


def test_seed_namespaces_do_not_overlap():
    primary = [v3_plan.seed(("L-1"), k) for k in range(5)]
    alt = [v3_plan.seed("L-1", k, alt=True) for k in range(3)]
    assert len(set(primary + alt)) == 8
    assert primary[0] == seed_for("L-1", 200) and alt[0] == seed_for("L-1", 210)


def test_merge_texts_uses_the_reviewed_primary_and_alternatives():
    rows = [dict(_row("H-1"), tts_text="[a] Szia", hungarian="Szia"), dict(_row("H-2"), tts_text="[b] Hello", hungarian="Hello")]
    reviews = {"H-1": {"text_a": "[a] Helló", "alts": ["[a] Üdv", "[a] Csá"], "check": "OK"}}
    out = v3_plan.merge_texts(rows, reviews)
    assert out[0]["tts_text"] == "[a] Helló" and out[0]["text_a"] == "[a] Helló" and out[0]["alt1"] == "[a] Üdv" and out[0]["alt2"] == "[a] Csá" and out[0]["alt3"] == ""
    assert out[1]["tts_text"] == "[b] Hello" and out[1]["text_a"] == "[b] Hello" and out[1]["alt1"] == ""      # not reviewed: current text, no alternatives
    assert rows[0]["tts_text"] == "[a] Szia"                                                                     # the input rows are not mutated
