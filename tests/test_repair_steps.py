"""run.repair_steps: a repair batch through the v3 chain with a fake engine and fake subprocesses (no GPU): 20 takes, review state replaced."""

from __future__ import annotations

import json
import sqlite3
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

from run import repair_plan, repair_roots, repair_steps, v3_chain, v3_steps  # noqa: E402
from run.v3_plan import Batch  # noqa: E402

TEN = [f"Szöveg {n}." for n in "abcdefghij"]


class FakeTts:
    def __init__(self):
        self.calls = []

    def plan_takes(self, rows, speaker, takes, raw_root, english, input_root=None, table=()):
        return [{"line_id": r["id"], "label": lab, "field": f, "text": r[f], "path": str(raw_root / lab / speaker / (r["id"] + ".wav"))}
                for r in rows for lab, f in takes]

    def synthesize(self, plans, *, staging_dir, runner=None, cpu_expert_layers=None, threads=4):
        self.calls.append(sorted({p["label"] for p in plans}))
        return {f"{p['line_id']}~{p['label']}": {"ok": True, "path": p["path"], "duration_s": 2.0, "error": ""} for p in plans}


def _env(tmp_path):
    base = {"speaker": "engineer", "original_duration_sec": "2.0", "category": "speech", "rule": "tts"}
    lines = {i: {**base, "id": i, "path": f"sound/vo/engineer/{i}.mp3", "text_a": "régi"} for i in ("E-1", "E-2")}
    authored = {i: {"id": i, "variants": list(TEN), "tags1": ["[happy]"], "tags2": ["[excited]"], "kind": "dup", "note": "x"} for i in lines}
    rows = repair_plan.merge_rows(lines, authored)
    db = tmp_path / "review.db"
    with sqlite3.connect(db) as c:
        c.execute("CREATE TABLE rejects(clip_id TEXT PRIMARY KEY, speaker TEXT NOT NULL, rejected_at TEXT NOT NULL, source TEXT NOT NULL, files TEXT NOT NULL DEFAULT '{}')")
        c.execute("CREATE TABLE verdicts(clip_id TEXT PRIMARY KEY, speaker TEXT NOT NULL, verdict TEXT NOT NULL, comment TEXT NOT NULL DEFAULT '', tags TEXT NOT NULL DEFAULT '[]', updated_at TEXT NOT NULL)")
        c.execute("CREATE TABLE finals(clip_id TEXT PRIMARY KEY, speaker TEXT NOT NULL, finalized_at TEXT NOT NULL, source TEXT NOT NULL, files TEXT NOT NULL DEFAULT '{}')")
        c.execute("INSERT INTO rejects VALUES('E-1','engineer','t','drama3','{}')")
        c.execute("INSERT INTO verdicts VALUES('E-1','engineer','reject','','[]','t')")
    cand = tmp_path / "candidates.json"
    cand.write_text(json.dumps({"E-1": {"installed": "K", "takes": [{"label": "K"}]}}), encoding="utf-8")

    cmds = []

    def run_cmd(cmd):
        cmds.append(cmd)
        if "run.v3_gate" in cmd:
            takes = json.loads(open(cmd[cmd.index("--takes") + 1], encoding="utf-8").read())
            out = {t["take_id"]: {"verdict": "ok", "hyp": t["text"], "wer": 0.0, "duration_s": 2.0} for t in takes}
            open(cmd[cmd.index("--out") + 1], "w", encoding="utf-8").write(json.dumps(out))
        return 0

    ctx = v3_steps.Ctx(root=tmp_path / "v3r1", rows=rows, py={"rvc": "rvc", "iso": "iso", "main": "py"}, tts_mod=FakeTts(), run_cmd=run_cmd,
                       candidates_json=cand, review_db=db, check_files=False)
    rc = repair_steps.RepairCtx(ctx, "r1", tmp_path / "repair", tmp_path / "repair" / "rollback.json")
    return rc, cmds, db, cand


def test_a_repair_batch_renders_twenty_distinct_texts_and_replaces_the_review_state(tmp_path):
    rc, cmds, db, cand = _env(tmp_path)
    batch = Batch("r1-engineer-000", "engineer", ("E-1", "E-2"))
    v3_chain.run_batch(batch, rc.ctx.root, repair_steps.make_steps(rc))
    assert v3_chain.is_ready(batch, rc.ctx.root)
    assert rc.ctx.tts_mod.calls == [list(repair_plan.LABELS[:21])]                              # ONE engine call: 20 new labels + U (the old text; no alternative tags known: no V)
    texts = json.loads((rc.ctx.root / "batches" / "r1-engineer-000" / "texts.json").read_text(encoding="utf-8"))
    assert texts["E-1~A"] == "[happy] Szöveg a." and texts["E-1~K"] == "[excited] Szöveg a." and texts["E-2~T"] == "[excited] Szöveg j."
    data = json.loads(cand.read_text(encoding="utf-8"))
    assert [t["label"] for t in data["E-1"]["takes"]] == list(repair_plan.LABELS[:21]) and data["E-1"]["repair"] == "r1"
    assert set(data) == {"E-1", "E-2"}
    with sqlite3.connect(db) as c:
        assert c.execute("SELECT count(*) FROM rejects").fetchone()[0] == 0 and c.execute("SELECT count(*) FROM verdicts").fetchone()[0] == 0
    assert repair_roots.root_for("E-1", rc.state_dir, Path("/v3")) == rc.ctx.root and repair_roots.root_for("E-9", rc.state_dir, Path("/v3")) == Path("/v3")
    rec = json.loads(rc.store.read_text(encoding="utf-8"))
    assert rec["E-1"]["entry"]["installed"] == "K" and rec["E-1"]["rejects"]["source"] == "drama3" and rec["E-2"]["entry"] is None


def test_rollback_after_a_batch_returns_the_old_state(tmp_path):
    from run import repair_rollback
    rc, _, db, cand = _env(tmp_path)
    v3_chain.run_batch(Batch("r1-engineer-000", "engineer", ("E-1", "E-2")), rc.ctx.root, repair_steps.make_steps(rc))
    out = repair_rollback.rollback(rc.store, db, cand)
    repair_roots.deactivate(rc.state_dir, "r1")
    assert out["restored"] == ["E-1", "E-2"]
    assert json.loads(cand.read_text(encoding="utf-8")) == {"E-1": {"installed": "K", "takes": [{"label": "K"}]}}
    with sqlite3.connect(db) as c:
        assert c.execute("SELECT count(*) FROM rejects").fetchone()[0] == 1
    assert repair_roots.root_for("E-1", rc.state_dir, Path("/v3")) == Path("/v3")


def test_a_take_with_a_repeated_sentence_is_set_aside_before_rvc_and_never_shown(tmp_path):
    rc, cmds, db, cand = _env(tmp_path)
    real = rc.ctx.run_cmd

    def doubled(cmd):
        if "run.v3_gate" in cmd:
            takes = json.loads(open(cmd[cmd.index("--takes") + 1], encoding="utf-8").read())
            out = {}
            for t in takes:
                said = t["text"].replace("[happy] ", "").replace("[excited] ", "").replace("[satisfied] ", "").replace("[angry] ", "")
                out[t["take_id"]] = {"verdict": "ok", "hyp": (said + " " + said) if t["take_id"] == "E-1~C" else said, "wer": 0.0, "duration_s": 2.0}
            open(cmd[cmd.index("--out") + 1], "w", encoding="utf-8").write(json.dumps(out))
            return 0
        return real(cmd)
    rc.ctx.run_cmd = doubled
    v3_chain.run_batch(Batch("r1-engineer-000", "engineer", ("E-1", "E-2")), rc.ctx.root, repair_steps.make_steps(rc))
    gate = json.loads((rc.ctx.root / "batches" / "r1-engineer-000" / "gate.json").read_text(encoding="utf-8"))
    assert gate["E-1~C"]["verdict"] == "dup" and "times" in gate["E-1~C"]["dup"] and gate["E-2~C"]["verdict"] == "ok"
    rvc = [c for c in cmds if "pipeline.rvc_batch" in c][0]
    jobs = json.loads(open(rvc[rvc.index("--jobs") + 1], encoding="utf-8").read())
    c_job = [j for j in jobs if j["name"] == "C"][0]
    table = [ln.split("\t") for ln in open(c_job["lines"], encoding="utf-8").read().splitlines()]
    ids_c = [row[table[0].index("id")] for row in table[1:]]
    assert "E-1" not in ids_c and "E-2" in ids_c                                                   # the duplicated take gets no RVC conversion
    entry = json.loads(cand.read_text(encoding="utf-8"))["E-1"]
    assert not [t for t in entry["takes"] if t["label"] == "C" and t["passes"]]                   # a duplicated take can never be the best take


def test_a_staged_round_changes_nothing_in_the_review_state(tmp_path):
    rc, _, db, cand = _env(tmp_path)
    staged = tmp_path / "u1" / "candidates.json"
    rc.staged, rc.round_id = staged, "u1"
    rc.ctx.review_db = None
    before = cand.read_text(encoding="utf-8")
    v3_chain.run_batch(Batch("r1-engineer-000", "engineer", ("E-1", "E-2")), rc.ctx.root, repair_steps.make_steps(rc))
    assert cand.read_text(encoding="utf-8") == before                                     # candidates.json untouched
    with sqlite3.connect(db) as c:
        assert c.execute("SELECT count(*) FROM rejects").fetchone()[0] == 1 and c.execute("SELECT count(*) FROM verdicts").fetchone()[0] == 1
    data = json.loads(staged.read_text(encoding="utf-8"))
    assert set(data) == {"E-1", "E-2"} and data["E-1"]["staged"] is True and data["E-1"]["repair"] == "u1"
    assert repair_roots.root_for("E-1", rc.state_dir, Path("/v3")) == Path("/v3")         # inactive: nothing resolves to the staged root yet
    assert repair_roots.load(rc.state_dir)["rounds"]["u1"]["active"] is False
