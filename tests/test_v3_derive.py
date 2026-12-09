"""Phase 3: MvM robot lines whose text equals an ACCEPTED normal line are derived from that take (no Drama 3), shown as approved."""
import json
import sqlite3

from run import v3_derive, v3_steps
from run.v3_derive_db import SCHEMA


def _rows():
    base = {"speaker": "heavy", "original_duration_sec": "2.0", "category": "speech", "rule": "tts"}
    return {
        "H-1": {**base, "id": "H-1", "path": "sound/vo/heavy/a.mp3", "text_a": "[a] Nyomás, fiúk!", "text_b": "[a] Nyomás, fiúk!"},
        "H-2": {**base, "id": "H-2", "path": "sound/vo/heavy/b.mp3", "text_a": "[a] Futás!", "text_b": "[a] Futás!"},
        "HM-1": {**base, "id": "HM-1", "path": "sound/vo/mvm/norm/heavy_1.mp3", "text_a": "[b] Nyomás fiúk", "text_b": "[b] Nyomás fiúk"},
        "HM-2": {**base, "id": "HM-2", "path": "sound/vo/mvm/norm/heavy_2.mp3", "text_a": "[b] Futás.", "text_b": "[b] Futás."},
        "HM-3": {**base, "id": "HM-3", "path": "sound/vo/mvm/norm/heavy_3.mp3", "text_a": "[b] Csak robot.", "text_b": "[b] Csak robot."},
    }


def _db(tmp_path, verdicts):
    db = tmp_path / "review.db"
    con = sqlite3.connect(db)
    con.executescript(SCHEMA)
    for cid, verdict, tags in verdicts:
        con.execute("INSERT INTO verdicts VALUES(?,?,?,?,?,?)", (cid, "heavy", verdict, "", json.dumps(tags), "2026-12-09T10:00:00+01:00"))
    con.commit()
    con.close()
    return db


def test_plan_picks_the_accepted_take_of_the_first_accepted_twin_and_reports_the_rest():
    rows = list(_rows().values())
    plan = v3_derive.plan(rows, choices={"H-1": "C"}, decided=set())
    assert plan["picks"] == {"HM-1": ("H-1", "C")}
    assert plan["skipped"] == {"HM-2": "no accepted normal source"}                       # H-2 is not accepted; HM-3 has no twin at all (own TTS)
    assert [(b.id, b.ids) for b in plan["batches"]] == [("heavy-mvmdup-000", ("HM-1",))]


def test_plan_leaves_lines_the_owner_already_judged_alone():
    plan = v3_derive.plan(list(_rows().values()), choices={"H-1": "C"}, decided={"HM-1"})
    assert plan["picks"] == {} and plan["skipped"]["HM-1"] == "already judged by the owner"


def _ctx(tmp_path):
    cmds = []
    ctx = v3_steps.Ctx(root=tmp_path / "v3", rows=_rows(), py={"rvc": "rvc", "iso": "iso", "main": "py"}, run_cmd=lambda c: cmds.append(c) or 0,
                       candidates_json=tmp_path / "candidates.json", check_files=False)
    root = tmp_path / "v3"
    (root / "raw" / "C" / "heavy" / "heavy").mkdir(parents=True)
    (root / "raw" / "C" / "heavy" / "heavy" / "a.wav").write_bytes(b"wav")                         # the accepted take of H-1
    wd = root / "batches" / "heavy-000"
    wd.mkdir(parents=True)
    (wd / "gate.json").write_text(json.dumps({"H-1~C": {"verdict": "ok", "hyp": "nyomás fiúk", "wer": 0.0, "duration_s": 2.0}}))
    (wd / "texts.json").write_text(json.dumps({"H-1~C": "[a] Nyomás, fiúk!"}))
    return ctx, cmds


def test_run_derive_links_the_take_runs_rvc_iso_master_and_approves_the_line(tmp_path):
    ctx, cmds = _ctx(tmp_path)
    db = _db(tmp_path, [("H-1", "accept", ["változat:C"]), ("H-2", "reject", [])])
    summary = v3_derive.run_derive(ctx, list(ctx.rows.values()), db)
    link = tmp_path / "v3" / "raw" / "C" / "heavy" / "mvm" / "norm" / "heavy_1.wav"
    assert link.is_symlink() and link.read_bytes() == b"wav"
    assert sum(1 for c in cmds if "pipeline.rvc_batch" in c) == 1 and not any("run.v3_gate" in c for c in cmds)       # no Drama 3, no gate
    entry = json.loads((tmp_path / "candidates.json").read_text(encoding="utf-8"))["HM-1"]
    assert entry["installed"] == "C" and entry["unsolved"] is False and entry["auto"] is True and [t["label"] for t in entry["takes"]] == ["C"]
    con = sqlite3.connect(db)
    row = con.execute("SELECT verdict, tags, comment FROM verdicts WHERE clip_id='HM-1'").fetchone()
    assert row[0] == "accept" and json.loads(row[1]) == ["változat:C", "automatikus"] and "H-1" in row[2]
    assert summary["derived"] == 1 and summary["skipped"] == {"HM-2": "no accepted normal source"}


def test_run_derive_twice_does_not_redo_a_finished_batch(tmp_path):
    ctx, cmds = _ctx(tmp_path)
    db = _db(tmp_path, [("H-1", "accept", ["változat:C"])])
    v3_derive.run_derive(ctx, list(ctx.rows.values()), db)
    n = len(cmds)
    v3_derive.run_derive(ctx, list(ctx.rows.values()), db)
    assert len(cmds) == n


def test_a_batch_that_became_ready_before_the_crash_is_still_finished_on_resume(tmp_path):
    ctx, cmds = _ctx(tmp_path)
    db = _db(tmp_path, [("H-1", "accept", ["változat:C"])])
    real = v3_derive._finish
    v3_derive._finish = lambda *a, **k: (_ for _ in ()).throw(RuntimeError("crash after ready.done"))
    try:
        try:
            v3_derive.run_derive(ctx, list(ctx.rows.values()), db)
        except RuntimeError:
            pass
    finally:
        v3_derive._finish = real
    assert sqlite3.connect(db).execute("SELECT COUNT(*) FROM verdicts WHERE clip_id='HM-1'").fetchone()[0] == 0     # not approved yet
    n = len(cmds)
    v3_derive.run_derive(ctx, list(ctx.rows.values()), db)                                                          # resume: nothing re-run, but finished
    assert len(cmds) == n and sqlite3.connect(db).execute("SELECT COUNT(*) FROM verdicts WHERE clip_id='HM-1'").fetchone()[0] == 1
    assert json.loads((tmp_path / "candidates.json").read_text(encoding="utf-8"))["HM-1"]["auto"] is True


def test_a_failing_batch_does_not_stop_the_phase_and_missing_sources_are_reported(tmp_path):
    ctx, cmds = _ctx(tmp_path)
    ctx.rows["H-3"] = {**ctx.rows["H-1"], "id": "H-3", "path": "sound/vo/heavy/c.mp3", "text_a": "[a] Elég!", "text_b": "[a] Elég!"}
    ctx.rows["HM-4"] = {**ctx.rows["HM-1"], "id": "HM-4", "path": "sound/vo/mvm/norm/heavy_4.mp3", "text_a": "[b] Elég", "text_b": "[b] Elég"}
    db = _db(tmp_path, [("H-1", "accept", ["változat:C"]), ("H-3", "accept", ["változat:C"])])                    # H-3 has no raw file / gate entry
    summary = v3_derive.run_derive(ctx, list(ctx.rows.values()), db)
    assert summary["derived"] == 1 and summary["missing"] == {"HM-4": "source take H-3~C missing"} and summary["failed"] == []
    ctx.run_cmd = lambda c: 1 if "pipeline.rvc_batch" in c else 0
    ctx2, _ = _ctx(tmp_path / "second")
    ctx2.run_cmd = ctx.run_cmd
    db2 = _db(tmp_path / "second", [("H-1", "accept", ["változat:C"])])
    bad = v3_derive.run_derive(ctx2, list(ctx2.rows.values()), db2)
    assert bad["failed"] == ["heavy-mvmdup-000"] and bad["derived"] == 0
