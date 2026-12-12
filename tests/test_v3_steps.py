"""Pipeline v3 steps wired into the chain with a fake engine and fake subprocesses (no GPU)."""
from pathlib import Path
import json

from run import v3_chain, v3_steps
from run.v3_plan import Batch


class FakeTts:
    """plan_takes/synthesize like run.v3_tts; the engine 'renders' only labels listed in ``works``."""
    def __init__(self, works):
        self.works, self.calls = works, []

    def plan_takes(self, rows, speaker, takes, raw_root, english, input_root=None, table=()):
        return [{"line_id": r["id"], "label": lab, "field": f, "path": str(raw_root / lab / speaker / (r["id"] + ".wav"))} for r in rows for lab, f in takes]

    def synthesize(self, plans, *, staging_dir, runner=None, cpu_expert_layers=None, threads=4):
        self.calls.append(sorted({p["label"] for p in plans}))
        return {f"{p['line_id']}~{p['label']}": {"ok": p["label"] in self.works, "path": p["path"], "duration_s": 2.0, "error": ""} for p in plans}


def _rows():
    base = {"speaker": "heavy", "original_duration_sec": "2.0", "category": "speech", "rule": "tts"}
    return {
        "H-1": {**base, "id": "H-1", "path": "sound/vo/heavy/a.mp3", "text_a": "jó", "text_b": "jó"},
        "H-2": {**base, "id": "H-2", "path": "sound/vo/heavy/b.mp3", "text_a": "rossz", "text_b": "okés"},
    }


def _ctx(tmp_path, works):
    cmds = []

    def run_cmd(cmd):
        cmds.append(cmd)
        if "run.v3_gate" in cmd:                      # fake gate: a take passes when its text is not "rossz" (or is the alt text "okés")
            takes = json.loads(open(cmd[cmd.index("--takes") + 1], encoding="utf-8").read())
            out = {t["take_id"]: {"verdict": "bad" if t["text"] == "rossz" else "ok", "hyp": t["text"], "wer": 0.9 if t["text"] == "rossz" else 0.0, "duration_s": 2.0} for t in takes}
            open(cmd[cmd.index("--out") + 1], "w", encoding="utf-8").write(json.dumps(out))
        return 0

    ctx = v3_steps.Ctx(root=tmp_path / "v3", rows=_rows(), py={"rvc": "rvc", "iso": "iso", "main": "py"}, tts_mod=FakeTts(works),
                       run_cmd=run_cmd, candidates_json=tmp_path / "candidates.json", check_files=False)
    return ctx, cmds


def test_full_batch_makes_fifteen_takes_per_line_and_the_swapped_text_rescues_a_failing_line(tmp_path):
    ctx, cmds = _ctx(tmp_path, works=set("ABCDEFGHIJKLMNO"))
    batch = Batch("heavy-000", "heavy", ("H-1", "H-2"))
    v3_chain.run_batch(batch, tmp_path / "v3", v3_steps.make_steps(ctx))
    assert v3_chain.is_ready(batch, tmp_path / "v3")
    assert ctx.tts_mod.calls == [list("ABCDEFGHIJKLMNO")]                        # ONE engine call, fifteen labels
    data = json.loads((tmp_path / "candidates.json").read_text(encoding="utf-8"))
    assert {t["label"] for t in data["H-1"]["takes"]} == set("ABCDEFGHIJKLMNO") and not data["H-1"]["unsolved"]
    h2 = data["H-2"]                                                         # text_a "rossz" fails the fake gate, text_b "okés" passes
    assert not h2["unsolved"] and h2["installed"] in "FGHIJ"
    assert [x["label"] for x in data["H-1"]["takes"]][:5] == list("KLMNO")          # the originals come first on the dashboard
    assert {t["text"] for t in h2["takes"] if t["label"] in "ABCDE"} == {"rossz"} and {t["text"] for t in h2["takes"] if t["label"] in "FGHIJ"} == {"okés"}
    rvc = [c for c in cmds if "pipeline.rvc_batch" in c]                    # ONE model load per batch: one rvc_batch call with every label as a job
    assert len(rvc) == 1 and "--jobs" in rvc[0]
    assert rvc[0][rvc[0].index("--chunk-size") + 1] == "96"                  # 200 clips of long lines hit CUDA OOM (21 GB) on batches 004/005: smaller chunks, still 5 loads instead of 15
    jobs = json.loads(open(rvc[0][rvc[0].index("--jobs") + 1], encoding="utf-8").read())
    assert [j["name"] for j in jobs] == list("ABCDEFGHIJKLMNO") and all(j["tts_root"].endswith("/raw/" + j["name"]) and j["out_root"].endswith("/converted/" + j["name"]) for j in jobs)
    for tool in ("pipeline.voice_isolator", "run.preview_master"):
        assert sum(1 for c in cmds if tool in c) == 15                      # once per label


def test_engine_failure_of_one_label_marks_those_takes_bad_not_the_batch(tmp_path):
    ctx, cmds = _ctx(tmp_path, works=set("ABCDFGHIJKLMNO"))                               # label E never renders
    batch = Batch("heavy-000", "heavy", ("H-1",))
    v3_chain.run_batch(batch, tmp_path / "v3", v3_steps.make_steps(ctx))
    data = json.loads((tmp_path / "candidates.json").read_text(encoding="utf-8"))
    e = [t for t in data["H-1"]["takes"] if t["label"] == "E"][0]
    assert not e["passes"] and len(data["H-1"]["takes"]) == 15
    rvc = [c for c in cmds if "pipeline.rvc_batch" in c][0]
    assert [j["name"] for j in json.loads(open(rvc[rvc.index("--jobs") + 1], encoding="utf-8").read())] == list("ABCDFGHIJKLMNO")   # no RVC job for E


def test_resume_after_gate_failure_does_not_rerun_the_engine(tmp_path):
    ctx, cmds = _ctx(tmp_path, works=set("ABCDEFGHIJKLMNO"))
    real = ctx.run_cmd
    boom = {"n": 0}

    def flaky(cmd):
        if "run.v3_gate" in cmd and boom["n"] == 0:
            boom["n"] = 1
            return 1
        return real(cmd)
    ctx.run_cmd = flaky
    batch = Batch("heavy-000", "heavy", ("H-1",))
    steps = v3_steps.make_steps(ctx)
    try:
        v3_chain.run_batch(batch, tmp_path / "v3", steps)
    except RuntimeError:
        pass
    v3_chain.run_batch(batch, tmp_path / "v3", steps)
    assert v3_chain.is_ready(batch, tmp_path / "v3") and ctx.tts_mod.calls == [list("ABCDEFGHIJKLMNO")]


def test_take_whose_mastered_file_is_missing_is_shown_as_failed(tmp_path):
    ctx, _ = _ctx(tmp_path, works=set("ABCDEFGHIJKLMNO"))
    ctx.check_files = True                                                  # the fake subprocesses never write the mastered wavs
    batch = Batch("heavy-000", "heavy", ("H-1",))
    import pytest
    with pytest.raises(RuntimeError):                                       # no mastered file at all: systematic fault, batch fails
        v3_chain.run_batch(batch, tmp_path / "v3", v3_steps.make_steps(ctx))
    entry = json.loads((tmp_path / "v3" / "batches" / "heavy-000" / "entries.json").read_text(encoding="utf-8"))["H-1"]
    assert entry["unsolved"] is True and not any(t["passes"] for t in entry["takes"])
    assert not (tmp_path / "candidates.json").exists()                     # nothing reached the dashboard


def test_live_swap_table_recomputes_text_b_and_learns_from_the_batch(tmp_path):
    from run import v3_swaps
    ctx, cmds = _ctx(tmp_path, works=set("ABCDEFGHIJKLMNO"))
    ctx.rows["H-1"] = {**ctx.rows["H-1"], "text_a": "Hol a doki?", "text_b": "Hol a doki?"}
    ctx.swaps = v3_swaps.SwapState({"doki": ["doktor"]}, tmp_path / "stats.json")
    batch = Batch("heavy-000", "heavy", ("H-1",))
    v3_chain.run_batch(batch, tmp_path / "v3", v3_steps.make_steps(ctx))
    texts = json.loads((tmp_path / "v3" / "batches" / "heavy-000" / "texts.json").read_text(encoding="utf-8"))
    assert texts["H-1~A"] == "Hol a doki?" and texts["H-1~F"] == "Hol a doktor?"            # F-J use the live swap, A-E the original
    assert ctx.swaps.stats["doki|doktor"]["on"] == 5 and ctx.swaps.stats["doki|doktor"]["sn"] == 5
    assert any("--literal" in c for c in cmds if "run.v3_gate" in c)                          # the literal listener runs in the production gate
    v3_chain.run_batch(batch, tmp_path / "v3", v3_steps.make_steps(ctx))                      # a ready batch is not counted twice
    assert ctx.swaps.stats["doki|doktor"]["on"] == 5


def test_master_is_restricted_to_the_batch_and_uses_the_eq_cache(tmp_path):
    ctx, cmds = _ctx(tmp_path, works=set("ABCDEFGHIJKLMNO"))
    batch = Batch("heavy-000", "heavy", ("H-1", "H-2"))
    v3_chain.run_batch(batch, tmp_path / "v3", v3_steps.make_steps(ctx))
    m = [c for c in cmds if "run.preview_master" in c][0]
    ids = m[m.index("--ids") + 1]
    assert open(ids, encoding="utf-8").read().split() == ["H-1", "H-2"] and m[m.index("--eq-dir") + 1].endswith("/v3/eq")


def test_tts_is_chunked_and_resumes_without_rendering_finished_takes(tmp_path):
    ctx, _ = _ctx(tmp_path, works=set("ABCDEFGHIJKLMNO"))
    ctx.rows = {f"H-{i}": {**_rows()["H-1"], "id": f"H-{i}", "path": f"sound/vo/heavy/{i}.mp3"} for i in range(6)}   # 60 takes
    for p in ("raw",):
        pass
    tts = ctx.tts_mod
    real = tts.synthesize
    def synth(plans, **kw):
        out = real(plans, **kw)
        for v in out.values():                         # the fake engine "writes" the wav
            Path(v["path"]).parent.mkdir(parents=True, exist_ok=True); Path(v["path"]).write_bytes(b"x")
        return out
    tts.synthesize = synth
    batch = Batch("heavy-000", "heavy", tuple(ctx.rows))
    wd = tmp_path / "v3" / "batches" / batch.id
    wd.mkdir(parents=True)
    v3_steps._synthesize(ctx, batch, wd, v3_steps.TAKES, list(batch.ids))
    assert len(tts.calls) == 2                                           # 60 takes -> chunks of 48 + 12
    v3_steps._synthesize(ctx, batch, wd, v3_steps.TAKES, list(batch.ids))
    assert len(tts.calls) == 2                                           # nothing left to render


def test_a_batch_where_the_engine_renders_nothing_fails(tmp_path):
    import pytest
    ctx, _ = _ctx(tmp_path, works=set())
    with pytest.raises(RuntimeError):
        v3_chain.run_batch(Batch("heavy-000", "heavy", ("H-1", "H-2")), tmp_path / "v3", v3_steps.make_steps(ctx))


def test_every_take_gets_its_own_swap_variant_and_the_choice_is_sticky_for_the_batch(tmp_path):
    from run import v3_swaps
    ctx, _ = _ctx(tmp_path, works=set("ABCDEFGHIJKLMNO"))
    ctx.rows["H-1"] = {**ctx.rows["H-1"], "text_a": "Hol a doki és a kém?", "text_b": "Hol a doktor és a kém?"}
    ctx.swaps = v3_swaps.SwapState({"doki": ["doktor", "orvos"], "kém": ["ügynök"]}, tmp_path / "stats.json")
    batch = Batch("heavy-000", "heavy", ("H-1",))
    wd = tmp_path / "v3" / "batches" / batch.id
    wd.mkdir(parents=True)
    v3_steps._synthesize(ctx, batch, wd, v3_steps.TAKES, ["H-1"])
    texts = json.loads((wd / "texts.json").read_text(encoding="utf-8"))
    assert texts["H-1~A"] == "Hol a doki és a kém?" and len({texts[f"H-1~{lab}"] for lab in "ABCDEFGHIJ"}) == 6     # (1+2) x (1+1) variants
    info = json.loads((wd / "variants.json").read_text(encoding="utf-8"))["H-1"]
    assert info["words"] == {"doki": ["doktor", "orvos"], "kém": ["ügynök"]} and info["takes"]["A"] == []
    ctx.swaps.stats["doki|doktor"] = {"o": 20, "on": 20, "s": 0, "sn": 20}                                          # the table changes mid-batch ...
    v3_steps._synthesize(ctx, batch, wd, v3_steps.TAKES, ["H-1"])
    assert json.loads((wd / "texts.json").read_text(encoding="utf-8")) == texts                                      # ... the batch keeps its variants


def _two_speaker_ctx(tmp_path, works):
    ctx, cmds = _ctx(tmp_path, works)
    base = {"original_duration_sec": "2.0", "category": "speech", "rule": "tts", "text_a": "jó", "text_b": "jó"}
    ctx.rows = {"H-1": {**base, "id": "H-1", "speaker": "heavy", "path": "sound/vo/heavy/a.mp3"},
                "S-1": {**base, "id": "S-1", "speaker": "scout", "path": "sound/vo/scout/a.mp3"}}
    ctx.ready_json = tmp_path / "ready.json"
    return ctx, cmds


def test_ready_json_lists_every_speaker_with_batches_done_out_of_total(tmp_path):
    ctx, _ = _two_speaker_ctx(tmp_path, set("ABCDEFGHIJKLMNO"))
    v3_steps.write_ready(ctx)
    data = json.loads(ctx.ready_json.read_text(encoding="utf-8"))
    assert data == {"heavy": {"ready": False, "reason": "0 / 1 köteg kész"}, "scout": {"ready": False, "reason": "0 / 1 köteg kész"}}


def test_ready_json_counts_the_batch_that_just_finished(tmp_path):
    ctx, _ = _two_speaker_ctx(tmp_path, set("ABCDEFGHIJKLMNO"))
    v3_chain.run_batch(Batch("heavy-000", "heavy", ("H-1",)), tmp_path / "v3", v3_steps.make_steps(ctx))
    data = json.loads(ctx.ready_json.read_text(encoding="utf-8"))
    assert data["heavy"] == {"ready": True, "reason": "1 / 1 köteg kész"} and data["scout"]["reason"] == "0 / 1 köteg kész"


def test_ready_json_is_optional(tmp_path):
    ctx, _ = _ctx(tmp_path, set("ABCDEFGHIJKLMNO"))
    v3_steps.write_ready(ctx)
    assert ctx.ready_json is None and not (tmp_path / "ready.json").exists()


def test_ready_json_shows_both_phases_for_speakers_with_mvm_lines(tmp_path):
    ctx, _ = _two_speaker_ctx(tmp_path, set("ABCDEFGHIJKLMNO"))
    ctx.rows["S-2"] = {**ctx.rows["S-1"], "id": "S-2", "path": "sound/vo/mvm/norm/scout_x.mp3", "text_a": "csak robot", "text_b": "csak robot"}   # no normal twin: own TTS
    v3_steps.write_ready(ctx)
    data = json.loads(ctx.ready_json.read_text(encoding="utf-8"))
    assert data["scout"]["reason"] == "normál 0 / 1 · MvM robot 0 / 1 köteg kész" and data["heavy"]["reason"] == "0 / 1 köteg kész"


def test_alternative_emotion_tags_reach_the_no_reference_takes_of_a_batch(tmp_path):
    from run import v3_swaps
    ctx, _ = _ctx(tmp_path, works=set("ABCDEFGHIJKLMNO"))
    main = "[angry] Hol a doki?"
    ctx.rows["H-1"] = {**ctx.rows["H-1"], "text_a": main, "text_b": main}
    ctx.swaps = v3_swaps.SwapState({"doki": ["doktor"]}, tmp_path / "stats.json")
    ctx.alts = {main: ("[worried] Hol a doki?", "[confused] Hol a doki?")}
    batch = Batch("heavy-000", "heavy", ("H-1",))
    v3_chain.run_batch(batch, tmp_path / "v3", v3_steps.make_steps(ctx))
    texts = json.loads((tmp_path / "v3" / "batches" / "heavy-000" / "texts.json").read_text(encoding="utf-8"))
    assert [texts[f"H-1~{lab}"] for lab in "ADEFIJ"] == [main, "[worried] Hol a doki?", "[confused] Hol a doki?", "[angry] Hol a doktor?",
                                                          "[worried] Hol a doktor?", "[confused] Hol a doktor?"]
    saved = json.loads((tmp_path / "v3" / "batches" / "heavy-000" / "variants.json").read_text(encoding="utf-8"))["H-1"]
    assert saved["texts"]["D"] == "[worried] Hol a doki?"                                   # sticky across a resume
    assert all(texts[f"H-1~{lab}"] == main for lab in "KLMNO")                              # the five original takes: plain text, no swap, no alternative
    assert set(saved["takes"]) == set("ABCDEFGHIJ")                                          # the swap statistics never see the original takes


def test_step_ready_clears_the_verdicts_of_the_clips_it_regenerates(tmp_path):
    """Owner 2026-12-12: every batch regenerates its clips - new audio - so step_ready deletes
    their review verdicts (they go back to "not heard", grey, in the dashboard).  A finalized
    clip keeps its verdict (the locked view needs the take choice), other clips are untouched."""
    import sqlite3
    db = tmp_path / "review.db"
    con = sqlite3.connect(db)
    con.execute("CREATE TABLE verdicts (clip_id TEXT PRIMARY KEY, speaker TEXT, verdict TEXT,"
                " comment TEXT, tags TEXT, updated_at TEXT)")
    con.execute("CREATE TABLE finals (clip_id TEXT PRIMARY KEY, speaker TEXT, finalized_at TEXT,"
                " source TEXT, files TEXT)")
    con.execute("INSERT INTO verdicts VALUES ('H-1', 'heavy', 'reject', '', '[]', '2026-12-11T11:47:11+01:00')")
    con.execute("INSERT INTO verdicts VALUES ('H-3', 'heavy', 'reject', '', '[]', '2026-12-11T11:47:13+01:00')")
    con.execute("INSERT INTO verdicts VALUES ('H-9', 'heavy', 'accept', '', '[]', '2026-12-11T11:47:14+01:00')")
    con.execute("INSERT INTO finals VALUES ('H-3', 'heavy', '2026-12-11', 'take', '[]')")
    con.commit()
    con.close()
    ctx = v3_steps.Ctx(root=tmp_path / "v3", rows={}, py={}, candidates_json=tmp_path / "candidates.json", review_db=db)
    batch = Batch("fix-heavy-000", "heavy", ("H-1", "H-3"))
    wd = tmp_path / "v3" / "batches" / batch.id
    wd.mkdir(parents=True)
    entries = {cid: {"id": cid, "takes": []} for cid in ("H-1", "H-3")}
    (wd / "entries.json").write_text(json.dumps(entries), encoding="utf-8")
    (wd / "variants.json").write_text("{}", encoding="utf-8")
    (wd / "gate.json").write_text("{}", encoding="utf-8")
    ctx.candidates_json.write_text("{}", encoding="utf-8")
    v3_steps.step_ready(ctx)(batch, wd)
    con = sqlite3.connect(db)
    left = dict(con.execute("SELECT clip_id, verdict FROM verdicts").fetchall())
    con.close()
    assert left == {"H-3": "reject", "H-9": "accept"}
    assert set(json.loads(ctx.candidates_json.read_text(encoding="utf-8"))) == {"H-1", "H-3"}


def test_a_failing_combined_rvc_call_falls_back_to_one_call_per_label(tmp_path):
    ctx, cmds = _ctx(tmp_path, works=set("ABCDEFGHIJKLMNO"))
    real = ctx.run_cmd
    ctx.run_cmd = lambda c: (cmds.append(c) or 1) if "--jobs" in c else real(c)
    batch = Batch("heavy-000", "heavy", ("H-1",))
    v3_chain.run_batch(batch, tmp_path / "v3", v3_steps.make_steps(ctx))
    rvc = [c for c in cmds if "pipeline.rvc_batch" in c]
    assert len(rvc) == 16 and "--jobs" in rvc[0] and all("--tts-root" in c for c in rvc[1:])      # the proven per-label path
    assert v3_chain.is_ready(batch, tmp_path / "v3")
