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
    assert [b.id for b in first] == ["heavy-000", "heavy-001", "heavy-002", "scout-000"]   # fixed alphabetical speaker order (the dashboard's)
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


def test_apply_swaps_keeps_tags_case_and_reports_changes():
    swaps = {"szanitéc": "doki", "kém": "spion"}
    new, changed = v3_plan.apply_swaps("[angry] Szanitéc! Hol a kém, <redmond> kémek?", swaps)
    assert new == "[angry] Doki! Hol a spion, <redmond> kémek?" and changed == [("Szanitéc", "Doki"), ("kém", "spion")]
    assert v3_plan.apply_swaps("Nincs semmi", swaps) == ("Nincs semmi", [])


def test_merge_texts_builds_text_a_and_swapped_text_b(tmp_path):
    f = tmp_path / "swaps.tsv"
    f.write_text("word\tswap\tnote\nszanitéc\tdoki\tx\n", encoding="utf-8")
    rows = [dict(_row("H-1"), tts_text="[a] Hol a szanitéc?", hungarian="Hol a szanitéc?"), dict(_row("H-2"), tts_text="[b] Hello", hungarian="Hello")]
    out = v3_plan.merge_texts(rows, v3_plan.load_swaps(f))
    assert out[0]["text_a"] == "[a] Hol a szanitéc?" and out[0]["text_b"] == "[a] Hol a doki?" and out[0]["swapped"] == "szanitéc>doki"
    assert out[1]["text_b"] == out[1]["text_a"] == "[b] Hello" and out[1]["swapped"] == ""        # no swap: text_b equals text_a, still ten takes
    assert rows[0]["tts_text"] == "[a] Hol a szanitéc?"                                          # inputs are not mutated


def test_apply_swaps_unless_and_all_caps():
    swaps = {"micsoda": ("milyen", r"micsoda\s*[?!.,…]|micsoda$"), "nyertem": ("győztem", "")}
    assert v3_plan.apply_swaps("[a] Micsoda lövés!", swaps)[0] == "[a] Milyen lövés!"
    assert v3_plan.apply_swaps("[a] Micsoda?!", swaps) == ("[a] Micsoda?!", [])                 # standalone "What?!" is kept
    assert v3_plan.apply_swaps("[angry] ÉN NYERTEM!", swaps)[0] == "[angry] ÉN GYŐZTEM!"


def test_swaps_fix_the_definite_article():
    swaps = {"mesterlövész": "orvlövész", "doktorod": "orvosod", "unikornis": "egyszarvú", "egyik": "másik"}
    assert v3_plan.apply_swaps("Itt a Mesterlövész.", swaps)[0] == "Itt az Orvlövész."
    assert v3_plan.apply_swaps("[sad] A doktorod halott!", swaps)[0] == "[sad] Az orvosod halott!"
    assert v3_plan.apply_swaps("Az unikornis!", swaps)[0] == "Az egyszarvú!"
    assert v3_plan.apply_swaps("A MESTERLÖVÉSZ!", swaps)[0] == "AZ ORVLÖVÉSZ!"


def test_fixed_alphabetical_order_and_two_phases_normal_speech_first_then_mvm_robots():
    rows = ([_row(f"S-{n:03d}", speaker="scout") for n in range(3)] + [_row(f"A-{n}", speaker="administrator") for n in range(2)]
            + [{**_row(f"SM-{n}", speaker="scout"), "path": f"vo/mvm/norm/s{n}.mp3"} for n in range(33)]
            + [{**_row(f"HM-{n}", speaker="heavy"), "path": f"vo/mvm/mght/h{n}.mp3"} for n in range(2)]
            + [_row("H-0", speaker="heavy"), _row("W-0", speaker="wheatley")])
    bs = v3_plan.batches(rows, size=32)
    assert [b.id for b in bs] == ["administrator-000", "heavy-000", "scout-000", "wheatley-000",       # phase 1: every speaker, alphabetical
                                  "heavy-mvm-000", "scout-mvm-000", "scout-mvm-001"]                   # phase 2: MvM robots, same order
    assert v3_plan.phase_of(bs[3]) == 1 and v3_plan.phase_of(bs[4]) == 2
    assert [len(b.ids) for b in bs[4:]] == [2, 32, 1]
    assert all("HM-" in i or "SM-" in i for b in bs[4:] for i in b.ids) and not any("HM-" in i or "SM-" in i for b in bs[:4] for i in b.ids)


def test_phase_numbers_for_the_dashboard_and_the_status():
    bs = v3_plan.batches([_row("A-1", speaker="administrator"), {**_row("M-1", speaker="medic"), "path": "vo/mvm/norm/m.mp3"}])
    assert [(b.id, v3_plan.phase_of(b)) for b in bs] == [("administrator-000", 1), ("medic-mvm-000", 2)]


def _txt(i, speaker, text, mvm=False):
    return {**_row(i, speaker=speaker), "hungarian": text, "tts_text": f"[a] {text}", "path": f"vo/{'mvm/norm/' if mvm else ''}{i}.mp3"}


def test_mvm_lines_with_the_text_of_a_normal_line_of_the_same_speaker_are_not_generated_again():
    rows = [_txt("H-1", "heavy", "Nyomás, fiúk!"), _txt("HM-1", "heavy", "Nyomás fiúk", mvm=True),       # same words (case/punctuation/tags ignored)
            _txt("HM-2", "heavy", "Ez új sor.", mvm=True), _txt("SM-1", "scout", "Nyomás, fiúk!", mvm=True)]   # other speaker: no normal source
    assert v3_plan.mvm_sources(rows) == {"HM-1": ["H-1"]}
    bs = v3_plan.batches(rows)
    assert [(b.id, b.ids) for b in bs] == [("heavy-000", ("H-1",)), ("heavy-mvm-000", ("HM-2",)), ("scout-mvm-000", ("SM-1",))]


def test_rows_without_text_are_never_duplicates():
    rows = [_row("A-1", speaker="medic"), {**_row("AM-1", speaker="medic"), "path": "vo/mvm/norm/x.mp3"}]
    assert v3_plan.mvm_sources(rows) == {} and len(v3_plan.batches(rows)) == 2


def test_derived_batches_are_phase_three():
    assert v3_plan.phase_of(v3_plan.Batch("scout-mvmdup-000", "scout", ("X",))) == 3
