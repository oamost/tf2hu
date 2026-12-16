"""Tests for run.repair_two_voice: segment-wise two-voice render of mann_brothers rows in a repair round (fake engine/GPU, no GPU)."""

from __future__ import annotations

import csv
import json
import shutil
import sys
import wave
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

from common import paths  # noqa: E402
from run import repair_plan, repair_steps, repair_two_voice as tv, v3_chain, v3_steps  # noqa: E402
from run.v3_plan import Batch  # noqa: E402
from run.tts_batch import relative_clip  # noqa: E402


def write_wav(path: Path, level: int, seconds: float = 0.2, rate: int = 48000) -> Path:
    import struct
    path.parent.mkdir(parents=True, exist_ok=True)
    n = int(rate * seconds)
    with wave.open(str(path), "wb") as fh:
        fh.setnchannels(1); fh.setsampwidth(2); fh.setframerate(rate)
        fh.writeframes(struct.pack(f"<{n}h", *([level] * n)))
    return path


def read_wav(path: Path):
    with wave.open(str(path), "rb") as fh:
        return fh.getframerate(), fh.getnframes(), fh.readframes(fh.getnframes())


# ---------------------------------------------------------------- pure parts

def test_every_tag_group_before_a_marker_moves_after_the_marker():
    text = "[angry][shouting] <redmond> Küldjék el! [sad] <blutarch> Ne tegye!"
    assert tv.fix_tags(text) == "<redmond> [angry][shouting] Küldjék el! <blutarch> [sad] Ne tegye!"


def test_fix_tags_leaves_marker_first_and_plain_text_alone():
    assert tv.fix_tags("<redmond> [angry] Szöveg.") == "<redmond> [angry] Szöveg."
    assert tv.fix_tags("[happy] Szöveg.") == "[happy] Szöveg."


def test_is_two_voice_checks_every_take_text_of_the_batch_rows():
    from types import SimpleNamespace
    rows = {
        "MB-1": {"id": "MB-1", "text_A": "[happy] Szia.", "text_K": "<redmond> Egy. <blutarch> Kettő."},
        "MB-2": {"id": "MB-2", "text_A": "Szia."},
        "MB-3": {"id": "MB-3", "text_U": "<blutarch> Szia."},
    }
    ctx = SimpleNamespace(rows=rows)
    assert tv.is_two_voice(ctx, Batch("r2-mann_brothers-000", "mann_brothers", ("MB-1",))) is True
    assert tv.is_two_voice(ctx, Batch("r2-mann_brothers-000", "mann_brothers", ("MB-2",))) is False
    assert tv.is_two_voice(ctx, Batch("r2-mann_brothers-000", "mann_brothers", ("MB-3",))) is True
    assert tv.is_two_voice(ctx, Batch("r2-mann_brothers-000", "mann_brothers", ("MB-2", "MB-3"))) is True


# ---------------------------------------------------------------- fakes

class FakeTts:
    """Both the normal repair plan_takes/synthesize contract and the two-voice plan
    contract (items keyed by request.line_id, looked up by plan['row']['id'], a
    request with problems() never reaches the engine)."""

    def __init__(self):
        self.plans = []
        self.calls = []
        self.fail_keys: set[str] = set()

    def plan_takes(self, rows, speaker, takes, raw_root, english, input_root=None, table=()):
        return [{"line_id": r["id"], "label": lab, "field": f, "text": r[f],
                 "path": str(Path(raw_root) / lab / speaker / (r["id"] + ".wav"))}
                for r in rows for lab, f in takes]

    def synthesize(self, plans, *, staging_dir, **kw):
        self.calls.append(list(plans))
        items, out = {}, {}
        for p in plans:
            if "request" not in p:
                continue
            self.plans.append(p)
            key = f"{p['line_id']}~{p['label']}"
            if p["request"].problems() or key in self.fail_keys:
                continue
            write_wav(Path(p["target"]), 2000)
            items[p["request"].line_id] = {"ok": True, "path": str(p["target"]), "duration_s": 0.2, "error": ""}
        for p in plans:
            if "request" in p:
                item = items.get(p["row"]["id"])
                out[f"{p['line_id']}~{p['label']}"] = item or {
                    "ok": False, "path": "", "duration_s": 0.0, "error": "no item returned by the engine"}
            else:
                write_wav(Path(p["path"]), 2000)
                out[f"{p['line_id']}~{p['label']}"] = {"ok": True, "path": p["path"], "duration_s": 2.0, "error": ""}
        return out


class Harness:
    """Records commands and fakes v3_gate, rvc_batch, voice_isolator and preview_master."""

    def __init__(self):
        self.cmds: list[list[str]] = []
        self.gate_bad: set[str] = set()
        self.gate_dup: set[str] = {"~B"}
        self.rvc_jobs_fail: set[str] = set()
        self.rvc_lines_fail: set[str] = set()
        self.rvc_all_fail = False

    @staticmethod
    def _copy_rvc_table(lines: Path, speaker: str, tts_root: Path, out_root: Path) -> None:
        with lines.open(encoding="utf-8") as fh:
            for row in csv.DictReader(fh, delimiter="\t"):
                rel = relative_clip(row["path"]) + ".wav"
                src, dst = tts_root / speaker / rel, out_root / speaker / rel
                if src.is_file():
                    dst.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy(src, dst)

    def run_cmd(self, cmd):
        self.cmds.append(list(cmd))
        pick = lambda flag: cmd[cmd.index(flag) + 1]
        if any("run.v3_gate" in c for c in cmd):
            takes = json.loads(Path(pick("--takes")).read_text(encoding="utf-8"))
            out = {}
            for t in takes:
                tid, hyp = t["take_id"], t["text"]
                verdict = "bad" if any(s in tid for s in self.gate_bad) else "ok"
                if any(s in tid for s in self.gate_dup):
                    hyp = hyp + " " + hyp
                out[tid] = {"verdict": verdict, "hyp": hyp,
                            "wer": 0.3 if "-s1~" in tid else 0.1, "duration_s": 0.2}
            Path(pick("--out")).write_text(json.dumps(out), encoding="utf-8")
            return 0
        if any("pipeline.rvc_batch" in c for c in cmd):
            speaker = pick("--speaker")
            if "--jobs" in cmd:
                if self.rvc_all_fail or speaker in self.rvc_jobs_fail:
                    return 1
                for job in json.loads(Path(pick("--jobs")).read_text(encoding="utf-8")):
                    self._copy_rvc_table(Path(job["lines"]), speaker, Path(job["tts_root"]), Path(job["out_root"]))
                return 0
            if self.rvc_all_fail:
                return 1
            if speaker in self.rvc_lines_fail:
                if "--chunk-size" not in cmd or cmd[cmd.index("--chunk-size") + 1] != "2":
                    return 1
            self._copy_rvc_table(Path(pick("--lines")), speaker, Path(pick("--tts-root")), Path(pick("--out-root")))
            return 0
        if any("pipeline.voice_isolator" in c for c in cmd):
            speaker = pick("--speaker")
            src, dst = Path(pick("--src-root")) / speaker, Path(pick("--dst-root")) / speaker
            if src.is_dir():
                for f in src.rglob("*.wav"):
                    target = dst / f.relative_to(src)
                    target.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy(f, target)
            return 0
        if any("run.preview_master" in c for c in cmd):
            speaker = pick("--speaker")
            src, out = Path(pick("--src")) / speaker, Path(pick("--out")) / speaker
            if src.is_dir():
                for f in src.rglob("*.wav"):
                    target = out / f.relative_to(src)
                    target.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy(f, target)
            return 0
        return 0


TEXT_A = "[angry] <redmond> Küldjék el! [sad] <blutarch> Ne tegye!"
TEXT_B = "[happy] <redmond> Csak egy! [sad] <blutarch> Nem!"
TEXT_C = "[angry] <redmond> Most! [sad] <blutarch> Soha!"
TEXT_K = "<redmond> Menj! <blutarch> Soha!"


def make_tv_env(tmp_path, monkeypatch, texts=None):
    input_dir = tmp_path / "input"
    for path in ("sound/vo/redmond/r1.mp3", "sound/vo/blutarch/b1.mp3"):
        f = input_dir / path
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_bytes(b"x")
    monkeypatch.setattr(paths, "INPUT", input_dir)
    table = [
        {"id": "R-1", "speaker": "redmond", "category": "speech", "path": "sound/vo/redmond/r1.mp3",
         "original_duration_sec": "6.0"},
        {"id": "B-1", "speaker": "blutarch", "category": "speech", "path": "sound/vo/blutarch/b1.mp3",
         "original_duration_sec": "6.0"},
    ]
    english = {r["path"]: f"English reference line for {r['speaker']}" for r in table}
    row = {"id": "MB-0001", "speaker": "mann_brothers", "category": "speech", "rule": "tts",
           "path": "sound/vo/halloween_mann_brothers/mb1.mp3", "original_duration_sec": "2.0",
           **(texts if texts is not None else {"text_A": TEXT_A, "text_B": TEXT_B})}
    tts, harness = FakeTts(), Harness()
    ctx = v3_steps.Ctx(root=tmp_path / "v3r2", rows={"MB-0001": row}, py={"rvc": "rvc", "iso": "iso", "main": "py"},
                       english=english, tts_mod=tts, run_cmd=harness.run_cmd,
                       candidates_json=tmp_path / "candidates.json", check_files=False)
    ctx.table = table
    rc = repair_steps.RepairCtx(ctx, "r2", tmp_path / "repair", tmp_path / "repair" / "rollback.json")
    return harness, tts, ctx, rc


BATCH = Batch("r2-mann_brothers-000", "mann_brothers", ("MB-0001",))


# ---------------------------------------------------------------- tts

def test_tts_writes_sub_and_parent_keys_with_the_fixed_texts(tmp_path, monkeypatch):
    _, tts, ctx, _ = make_tv_env(tmp_path, monkeypatch)
    wd = tmp_path / "v3r2" / "batches" / BATCH.id
    wd.mkdir(parents=True)
    tv.step_tts(ctx)(BATCH, wd)
    texts = json.loads((wd / "texts.json").read_text(encoding="utf-8"))
    assert texts["MB-0001~A"] == "<redmond> [angry] Küldjék el! <blutarch> [sad] Ne tegye!"
    assert texts["MB-0001-A-s0~A"] == " [angry] Küldjék el! "
    assert texts["MB-0001-A-s1~A"] == " [sad] Ne tegye!"
    assert texts["MB-0001-B-s0~B"] == " [happy] Csak egy! "
    done = json.loads((wd / "tts.json").read_text(encoding="utf-8"))
    assert set(done) == {"MB-0001-A-s0~A", "MB-0001-A-s1~A", "MB-0001-B-s0~B", "MB-0001-B-s1~B"}
    assert all(v["ok"] for v in done.values())
    # each segment request got its own voice's reference and the voice's seed on the sub key
    from pipeline.synthesis_request import Reference
    from run.tts_batch import seed_for
    plans = {f"{p['line_id']}~{p['label']}": p for p in tts.plans}
    assert plans["MB-0001-A-s0~A"]["request"].references == (
        Reference(audio_path=str(paths.INPUT / "sound/vo/redmond/r1.mp3"),
                  text="English reference line for redmond"),)
    assert plans["MB-0001-A-s1~A"]["request"].references == (
        Reference(audio_path=str(paths.INPUT / "sound/vo/blutarch/b1.mp3"),
                  text="English reference line for blutarch"),)
    assert plans["MB-0001-A-s0~A"]["request"].sampling.seed == seed_for("MB-0001-A-s0~A", 0)


# ---------------------------------------------------------------- gate

def test_gate_folds_subs_into_parents_with_dup_and_missing_and_keeps_seg_gate(tmp_path, monkeypatch):
    harness, tts, ctx, _ = make_tv_env(tmp_path, monkeypatch, texts={
        "text_A": TEXT_A, "text_B": TEXT_B, "text_C": TEXT_C, "text_K": TEXT_K})
    harness.gate_bad = {"~C"}
    tts.fail_keys = {"MB-0001-K-s1~K"}
    wd = tmp_path / "v3r2" / "batches" / BATCH.id
    wd.mkdir(parents=True)
    tv.step_tts(ctx)(BATCH, wd)
    tv.step_gate(ctx)(BATCH, wd)
    gate = json.loads((wd / "gate.json").read_text(encoding="utf-8"))
    seg = json.loads((wd / "seg_gate.json").read_text(encoding="utf-8"))
    assert set(gate) == {"MB-0001~A", "MB-0001~B", "MB-0001~C", "MB-0001~K"}
    assert len(seg) == 8 and all(k.split("~", 1)[0].startswith("MB-0001-") for k in seg)
    a = gate["MB-0001~A"]
    assert a["verdict"] == "ok" and a["wer"] == 0.3 and a["duration_s"] == pytest.approx(0.4)
    assert a["hyp"] == seg["MB-0001-A-s0~A"]["hyp"] + " " + seg["MB-0001-A-s1~A"]["hyp"]
    assert gate["MB-0001~B"]["verdict"] == "dup" and "dup" in gate["MB-0001~B"]
    assert gate["MB-0001~C"]["verdict"] == "bad"
    assert gate["MB-0001~K"]["verdict"] == "missing"
    assert seg["MB-0001-K-s1~K"]["verdict"] == "missing"


# ---------------------------------------------------------------- rvc

def test_rvc_jobs_shape_per_voice_and_fallback_per_label(tmp_path, monkeypatch):
    harness, _, ctx, _ = make_tv_env(tmp_path, monkeypatch)
    wd = tmp_path / "v3r2" / "batches" / BATCH.id
    wd.mkdir(parents=True)
    tv.step_tts(ctx)(BATCH, wd)
    tv.step_gate(ctx)(BATCH, wd)
    tv.step_rvc(ctx)(BATCH, wd)
    jobs_cmds = [c for c in harness.cmds if "pipeline.rvc_batch" in c and "--jobs" in c]
    assert sorted(c[c.index("--speaker") + 1] for c in jobs_cmds) == ["blutarch", "redmond"]
    for voice in ("redmond", "blutarch"):
        cmd = next(c for c in jobs_cmds if c[c.index("--speaker") + 1] == voice)
        jobs_file = Path(cmd[cmd.index("--jobs") + 1])
        assert jobs_file == wd / f"rvc_jobs_{voice}.json"
        assert cmd[cmd.index("--chunk-size") + 1] == str(v3_steps.RVC_JOBS_CHUNK)
        jobs = json.loads(jobs_file.read_text(encoding="utf-8"))
        assert [j["name"] for j in jobs] == ["A", "B"]
        for job in jobs:
            label = job["name"]
            assert Path(job["lines"]) == wd / f"lines_{label}_{voice}.tsv"
            assert job["tts_root"] == str(ctx.root / "raw" / label)
            assert job["out_root"] == str(ctx.root / "converted" / label)
            rows = list(csv.DictReader(Path(job["lines"]).open(encoding="utf-8"), delimiter="\t"))
            assert list(rows[0]) == ["id", "speaker", "path", "tts_text"]
            assert len(rows) == 1 and all(r["speaker"] == voice for r in rows)
            assert all(r["id"].startswith(f"MB-0001-{label}-s") for r in rows)
            assert all(r["path"].startswith("sound/vo/halloween_mann_brothers/") for r in rows)
            assert all(r["tts_text"].strip() for r in rows)
    for label in ("A", "B"):
        for voice in ("redmond", "blutarch"):
            assert (ctx.root / "converted" / label / voice / "halloween_mann_brothers"
                    / f"MB-0001-{label}-s{0 if voice == 'redmond' else 1}.wav").is_file()

    # fallback: the redmond --jobs call fails, its per-label calls fail once and pass with --chunk-size 2
    harness.cmds.clear()
    harness.rvc_jobs_fail = {"redmond"}
    harness.rvc_lines_fail = {"redmond"}
    tv.step_rvc(ctx)(BATCH, wd)
    redmond = [c for c in harness.cmds if "pipeline.rvc_batch" in c and c[c.index("--speaker") + 1] == "redmond"]
    assert redmond[0].count("--jobs") == 1
    assert any("--lines" in c and "--chunk-size" not in c for c in redmond)
    assert any("--lines" in c and c[c.index("--chunk-size") + 1] == "2" for c in redmond if "--chunk-size" in c)
    blutarch = [c for c in harness.cmds if "pipeline.rvc_batch" in c and c[c.index("--speaker") + 1] == "blutarch"]
    assert len(blutarch) == 1 and "--jobs" in blutarch[0]

    # total failure raises
    harness.rvc_all_fail = True
    with pytest.raises(RuntimeError, match="rvc_batch failed"):
        tv.step_rvc(ctx)(BATCH, wd)


# ---------------------------------------------------------------- iso

def test_iso_isolates_per_voice_and_concats_the_parent_clip(tmp_path, monkeypatch):
    harness, _, ctx, _ = make_tv_env(tmp_path, monkeypatch)
    wd = tmp_path / "v3r2" / "batches" / BATCH.id
    wd.mkdir(parents=True)
    tv.step_tts(ctx)(BATCH, wd)
    tv.step_gate(ctx)(BATCH, wd)
    tv.step_rvc(ctx)(BATCH, wd)
    tv.step_iso(ctx)(BATCH, wd)
    iso = [c for c in harness.cmds if "pipeline.voice_isolator" in c]
    assert sorted((c[c.index("--speaker") + 1], Path(c[c.index("--src-root") + 1]).name) for c in iso) == [
        ("blutarch", "A"), ("blutarch", "B"), ("redmond", "A"), ("redmond", "B")]
    for cmd in iso:
        label = Path(cmd[cmd.index("--src-root") + 1]).name
        assert Path(cmd[cmd.index("--dst-root") + 1]) == ctx.root / "final" / label
        assert Path(cmd[cmd.index("--state-root") + 1]) == ctx.root / "state" / label
    for label in ("A", "B"):
        out = ctx.root / "final" / label / "mann_brothers" / "halloween_mann_brothers" / "mb1.wav"
        assert out.is_file()
        rate, frames, _ = read_wav(out)
        assert rate == 48000 and frames == 2 * 9600 - 4800        # two segments minus the 100 ms crossfade

    # a missing isolated segment must fail loudly, never concatenate a half line
    (ctx.root / "converted" / "A" / "redmond" / "halloween_mann_brothers" / "MB-0001-A-s0.wav").unlink()
    (ctx.root / "final" / "A" / "redmond" / "halloween_mann_brothers" / "MB-0001-A-s0.wav").unlink()
    with pytest.raises(RuntimeError, match="isolated segment missing"):
        tv.step_iso(ctx)(BATCH, wd)


# ---------------------------------------------------------------- hook

def test_make_steps_hook_uses_normal_steps_for_a_non_two_voice_batch(tmp_path, monkeypatch):
    rows = {"E-1": {"id": "E-1", "speaker": "engineer", "category": "speech", "rule": "tts",
                    "path": "sound/vo/engineer/E-1.mp3", "original_duration_sec": "2.0",
                    "text_A": "[happy] Régi egy.", "text_B": "[excited] Régi kettő."}}
    tts, harness = FakeTts(), Harness()
    ctx = v3_steps.Ctx(root=tmp_path / "v3r2", rows=rows, py={"rvc": "rvc", "iso": "iso", "main": "py"},
                       english={}, tts_mod=tts, run_cmd=harness.run_cmd,
                       candidates_json=tmp_path / "candidates.json", check_files=False)
    rc = repair_steps.RepairCtx(ctx, "r2", tmp_path / "repair", tmp_path / "repair" / "rollback.json")
    calls = []
    for name in ("tts", "gate", "rvc", "iso"):
        monkeypatch.setattr(tv, f"step_{name}", lambda c, n=name: (lambda b, w: calls.append(n)))
    steps = repair_steps.make_steps(rc)
    assert set(steps) == set(v3_chain.STEPS)
    batch = Batch("r2-engineer-000", "engineer", ("E-1",))
    v3_chain.run_batch(batch, ctx.root, steps)
    assert calls == []                                  # never dispatched to the two-voice steps
    wd = ctx.root / "batches" / batch.id
    assert v3_chain.is_ready(batch, ctx.root)
    assert not (wd / "seg_gate.json").exists()
    done = json.loads((wd / "tts.json").read_text(encoding="utf-8"))
    assert set(done) == {"E-1~A", "E-1~B"}
    entries = json.loads((wd / "entries.json").read_text(encoding="utf-8"))
    assert [t["label"] for t in entries["E-1"]["takes"]] == ["A", "B"]


def test_two_voice_batch_runs_end_to_end_through_v3_chain(tmp_path, monkeypatch):
    harness, tts, ctx, rc = make_tv_env(tmp_path, monkeypatch)
    v3_chain.run_batch(BATCH, ctx.root, repair_steps.make_steps(rc))
    assert v3_chain.is_ready(BATCH, ctx.root)
    wd = ctx.root / "batches" / BATCH.id
    assert (wd / "seg_gate.json").is_file()
    gate = json.loads((wd / "gate.json").read_text(encoding="utf-8"))
    assert set(gate) == {"MB-0001~A", "MB-0001~B"}
    assert gate["MB-0001~A"]["verdict"] == "ok" and gate["MB-0001~B"]["verdict"] == "dup"
    texts = json.loads((wd / "texts.json").read_text(encoding="utf-8"))
    assert texts["MB-0001~A"] == "<redmond> [angry] Küldjék el! <blutarch> [sad] Ne tegye!"
    for label in ("A",):                       # B is dup: set aside, never mastered
        wav = ctx.root / "mastered" / label / "mann_brothers" / "halloween_mann_brothers" / "mb1.wav"
        assert wav.is_file(), label
        rate, frames, _ = read_wav(wav)
        assert rate == 48000 and frames == 2 * 9600 - 4800
    assert not (ctx.root / "mastered" / "B" / "mann_brothers" / "halloween_mann_brothers" / "mb1.wav").exists()
    master = [c for c in harness.cmds if "run.preview_master" in c]
    assert master and all(Path(c[c.index("--ids") + 1]).read_text(encoding="utf-8").split() == ["MB-0001"] for c in master)
    entries = json.loads((tmp_path / "candidates.json").read_text(encoding="utf-8"))
    assert set(entries) == {"MB-0001"}
    assert entries["MB-0001"]["repair"] == "r2"
    assert [t["label"] for t in entries["MB-0001"]["takes"]] == ["A", "B"]
    a = next(t for t in entries["MB-0001"]["takes"] if t["label"] == "A")
    assert a["wav"] == str(ctx.root / "mastered" / "A" / "mann_brothers" / "halloween_mann_brothers" / "mb1.wav")
    assert a["text"] == "<redmond> [angry] Küldjék el! <blutarch> [sad] Ne tegye!"
