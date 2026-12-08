"""Pipeline v3 steps wired into the chain with a fake engine and fake subprocesses (no GPU)."""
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
        "H-1": {**base, "id": "H-1", "path": "sound/vo/heavy/a.mp3", "text_a": "jó", "alt1": "x", "alt2": "", "alt3": ""},
        "H-2": {**base, "id": "H-2", "path": "sound/vo/heavy/b.mp3", "text_a": "rossz", "alt1": "okés", "alt2": "", "alt3": ""},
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


def test_full_batch_writes_candidates_with_alternative_take_for_the_unsolved_line(tmp_path):
    ctx, cmds = _ctx(tmp_path, works=set("ABCDEFGH"))
    batch = Batch("heavy-000", "heavy", ("H-1", "H-2"))
    v3_chain.run_batch(batch, tmp_path / "v3", v3_steps.make_steps(ctx))
    assert v3_chain.is_ready(batch, tmp_path / "v3")
    assert ctx.tts_mod.calls == [list("ABCDE"), list("F")]                  # alt takes only for the failing line, only the non-empty alt1
    data = json.loads((tmp_path / "candidates.json").read_text(encoding="utf-8"))
    h1 = {t["label"] for t in data["H-1"]["takes"]}
    assert h1 == set("ABCDE") and not data["H-1"]["unsolved"]
    h2 = data["H-2"]
    assert h2["installed"] == "F" and not h2["unsolved"] and {t["label"] for t in h2["takes"]} == set("ABCDEF")
    assert [t["text"] for t in h2["takes"] if t["label"] == "F"] == ["okés"]
    # rvc, isolator and mastering ran once per label that has takes (A-F)
    assert sum(1 for c in cmds if "pipeline.rvc_batch" in c) == 6 and sum(1 for c in cmds if "pipeline.voice_isolator" in c) == 6
    assert sum(1 for c in cmds if "run.preview_master" in c) == 6


def test_engine_failure_of_one_label_marks_those_takes_bad_not_the_batch(tmp_path):
    ctx, cmds = _ctx(tmp_path, works=set("ABCD"))                               # label E never renders
    batch = Batch("heavy-000", "heavy", ("H-1",))
    v3_chain.run_batch(batch, tmp_path / "v3", v3_steps.make_steps(ctx))
    data = json.loads((tmp_path / "candidates.json").read_text(encoding="utf-8"))
    e = [t for t in data["H-1"]["takes"] if t["label"] == "E"][0]
    assert not e["passes"] and len(data["H-1"]["takes"]) == 5
    assert sum(1 for c in cmds if "pipeline.rvc_batch" in c) == 4        # no RVC for the label that produced nothing


def test_resume_after_gate_failure_does_not_rerun_the_engine(tmp_path):
    ctx, cmds = _ctx(tmp_path, works=set("ABCDEFGH"))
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
    assert v3_chain.is_ready(batch, tmp_path / "v3") and ctx.tts_mod.calls == [list("ABCDE")]


def test_take_whose_mastered_file_is_missing_is_shown_as_failed(tmp_path):
    ctx, _ = _ctx(tmp_path, works=set("ABCDE"))
    ctx.check_files = True                                                  # the fake subprocesses never write the mastered wavs
    batch = Batch("heavy-000", "heavy", ("H-1",))
    v3_chain.run_batch(batch, tmp_path / "v3", v3_steps.make_steps(ctx))
    entry = json.loads((tmp_path / "candidates.json").read_text(encoding="utf-8"))["H-1"]
    assert entry["unsolved"] is True and not any(t["passes"] for t in entry["takes"])
