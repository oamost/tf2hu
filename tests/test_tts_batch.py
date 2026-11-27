"""Tests for run.tts_batch (README III.2/III.4/III.5). No GPU, no engine.

Every test injects the data roots through ``paths`` and a fake ``run_sequence``,
so nothing here loads Drama 3 or touches the real data tree.  The fake engine
writes a byte-distinct WAV per line and returns real take-lineage records built
with ``pipeline.take_lineage``, which is what the runner stores and reads back.
"""

from __future__ import annotations

import csv
import hashlib
import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

from common import paths  # noqa: E402
from pipeline import take_lineage  # noqa: E402
import run.tts_batch as batch  # noqa: E402

HEADER = ("speaker", "path", "id", "hungarian", "tags", "original_duration_sec",
          "timing_risk", "tts_text", "category", "rule", "english")


# ---------------------------------------------------------------------------
# Synthetic tables, clips and the fake engine
# ---------------------------------------------------------------------------

@pytest.fixture
def env(tmp_path, monkeypatch):
    state, tts = tmp_path / "state", tmp_path / "tts"
    input_root, tmp = tmp_path / "input", tmp_path / "tmp"
    for directory in (state, tts, input_root, tmp):
        directory.mkdir()
    monkeypatch.setattr(paths, "STATE", state)
    monkeypatch.setattr(paths, "TTS", tts)
    monkeypatch.setattr(paths, "INPUT", input_root)
    monkeypatch.setattr(paths, "TMP", tmp)
    monkeypatch.setattr(paths, "LOG", state / "log.txt")
    return SimpleNamespace(state=state, tts=tts, input=input_root, tmp=tmp,
                           log=state / "log.txt")


def row(name, *, seconds=1.0, english="Kiss me.", tts_text="Csókolj meg!",
        speaker="heavy"):
    return {"speaker": speaker, "path": f"sound/vo/{name}.mp3",
            "id": f"HEAVY-{name.upper()}", "hungarian": "Csókolj meg!",
            "tags": "[excited]", "original_duration_sec": f"{seconds:.3f}",
            "timing_risk": "LOW", "tts_text": tts_text, "category": "speech",
            "rule": "tts", "english": english}


def write_table(env, rows, name="lines.tsv", header=HEADER, clips=True):
    target = env.state / name
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(header), delimiter="\t",
                                lineterminator="\n")
        writer.writeheader()
        writer.writerows([{key: item.get(key, "") for key in header}
                          for item in rows])
    if clips:
        for item in rows:
            clip = env.input / item["path"]
            clip.parent.mkdir(parents=True, exist_ok=True)
            clip.write_bytes(b"clip:" + item["id"].encode())
    return target


def fake_item(request, duration_ms):
    target = Path(request.output_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(b"RIFF" + request.line_id.encode() + b"\x00" * 8)
    evidence = take_lineage.artifact_evidence(target)
    references = tuple(
        take_lineage.reference_evidence(index, reference.text,
                                        Path(reference.audio_path).read_bytes())
        for index, reference in enumerate(request.references))
    identity = take_lineage.request_evidence(
        task="clon" if references else "tts", text=request.text,
        options={"seed": request.sampling.seed}, references=references)
    attempt = take_lineage.attempt_record(
        component="fake_engine", component_version="fake/1", stage="drama3.raw",
        status="complete", outcome="accepted", attempt=0,
        seed=request.sampling.seed, part=1, part_count=1, request=identity,
        output_sha256=evidence.sha256, output_bytes=evidence.bytes,
        artifact=str(target), selected=True,
        options={"seed": request.sampling.seed})
    stage = take_lineage.stage_record(
        stage="drama3.raw", component="fake_engine", component_version="fake/1",
        status="complete", options={"seed": request.sampling.seed},
        seed=request.sampling.seed, input_sha256=identity.identity_sha256,
        output_sha256=evidence.sha256, output_bytes=evidence.bytes,
        artifact=str(target), request_sha256=identity.identity_sha256)
    return {"line_id": request.line_id, "output_path": str(target),
            "audio_duration_ms": duration_ms,
            "attempt_records": [take_lineage.record_to_dict(attempt)],
            "stages": [take_lineage.record_to_dict(stage)]}


class FakeEngine:
    """Records every batch and fails the batches that contain ``fail_ids``."""

    def __init__(self, durations=None, fail_ids=()):
        self.durations = dict(durations or {})
        self.fail_ids = set(fail_ids)
        self.calls = []
        self.requests = []

    def __call__(self, requests, *, staging_dir, cpu_expert_layers=None,
                 threads=4):
        self.calls.append([request.line_id for request in requests])
        self.requests.append(list(requests))
        if self.fail_ids & {request.line_id for request in requests}:
            error = ValueError("incomplete Drama 3 generation after retries")
            error.attempt_records = {}
            raise error
        return {"items": [fake_item(request,
                                    self.durations.get(request.line_id, 1000.0))
                          for request in requests],
                "returncode": 0}


def forbidden(*_args, **_kwargs):
    raise AssertionError("the engine must not run here")


# ---------------------------------------------------------------------------
# Reference selection
# ---------------------------------------------------------------------------

def test_reference_rules(env):
    (env.input / "sound/vo/a.mp3").parent.mkdir(parents=True)
    (env.input / "sound/vo/a.mp3").write_bytes(b"clip")

    def decide(english=None, path="sound/vo/a.mp3", row_english=None):
        item = {"path": path}
        if row_english is not None:
            item["english"] = row_english
        table = {} if english is None else {path: english}
        return batch.reference_decision(item, table, env.input)

    used, text, reason = decide("Kiss me.")
    assert (used, text, reason) == (True, "Kiss me.", "used")
    assert decide(None)[2] == "missing_english"
    assert decide("aah")[2] == "too_short"
    assert decide("AHAHAHAHA")[2] == "asr_loop"
    assert decide("Subtitles by Valve")[2] == "subtitles"
    assert decide("Kiss me.", path="sound/vo/gone.mp3")[2] == "missing_audio"
    used, text, _ = decide("wrong", row_english="Kiss me.")
    assert used and text == "Kiss me."


def test_seed_is_deterministic_and_attempt_scoped():
    expected = int(hashlib.sha256(b"HEAVY-0235").hexdigest()[:8], 16) % 2 ** 31
    assert batch.seed_for("HEAVY-0235") == expected
    assert batch.seed_for("HEAVY-0235") == batch.seed_for("HEAVY-0235")
    retake = int(hashlib.sha256(b"HEAVY-0235#1").hexdigest()[:8], 16) % 2 ** 31
    assert batch.seed_for("HEAVY-0235", 1) == retake != expected


# ---------------------------------------------------------------------------
# Batch run, resume, rejection, timing
# ---------------------------------------------------------------------------

def test_resume_skips_accepted_outputs(env):
    write_table(env, [row("a"), row("b")])
    engine = FakeEngine()
    assert batch.run(speaker="heavy", run_sequence=engine) == 0
    assert engine.calls == [["HEAVY-A", "HEAVY-B"]]
    assert sorted(path.name for path in (env.tts / "heavy").glob("*.wav")) == \
        ["a.wav", "b.wav"]
    lineage = json.loads((env.state / "lineage/heavy/HEAVY-A.json").read_text())
    assert lineage["accepted"] is True and lineage["ref_used"] is True
    assert batch.lineage_accepted(env.state / "lineage/heavy/HEAVY-A.json",
                                 env.tts / "heavy/a.wav")

    assert batch.run(speaker="heavy", run_sequence=forbidden) == 0
    assert "skipped_done=2" in env.log.read_text(encoding="utf-8")

    # Tampered bytes are not an accepted take: re-synthesise, keep the old file.
    (env.tts / "heavy/a.wav").write_bytes(b"tampered")
    again = FakeEngine()
    assert batch.run(speaker="heavy", run_sequence=again) == 0
    assert again.calls == [["HEAVY-A"]]
    assert (env.tts / "heavy/_takes/a.stale.wav").read_bytes() == b"tampered"


def test_rejected_rows_are_listed_not_synthesised(env):
    write_table(env, [row("a"), row("b", tts_text="<narrator> Szia!")])
    engine = FakeEngine()
    assert batch.run(speaker="heavy", run_sequence=engine) == 0
    assert engine.calls == [["HEAVY-A"]]
    rejected = (env.state / "tts_rejected.tsv").read_text(encoding="utf-8")
    assert "HEAVY-B" in rejected and "unclosed scoped tag" in rejected


def test_timing_risk_classes(env):
    write_table(env, [row("a", seconds=1.0), row("b", seconds=2.0),
                      row("c", seconds=1.0)])
    engine = FakeEngine(durations={"HEAVY-A": 1200, "HEAVY-B": 1000,
                                   "HEAVY-C": 900})
    assert batch.run(speaker="heavy", run_sequence=engine) == 0
    rows = {item["id"]: item for item in
            batch.read_rows(env.state / "timing_report.tsv")}
    assert rows["HEAVY-A"]["risk"] == "LONG"
    assert rows["HEAVY-B"]["risk"] == "SHORT"
    assert rows["HEAVY-C"]["risk"] == "OK"
    assert rows["HEAVY-B"]["ratio"] == "0.500"


def test_dry_run_counts_without_engine(env, capsys):
    write_table(env, [row("a"), row("b", english=""), row("c",
                                                         tts_text="<narrator> Szia!")])
    assert batch.run(speaker="heavy", dry_run=True, run_sequence=forbidden) == 0
    printed = capsys.readouterr().out
    assert "rows=3" in printed
    assert "no_ref=1" in printed
    assert "rejected=1" in printed
    assert "pending=2" in printed
    assert not list((env.tts / "heavy").glob("*.wav"))
    assert (env.state / "refs/heavy.tsv").is_file()


def test_retake_moves_previous_take(env, tmp_path):
    write_table(env, [row("a")])
    assert batch.run(speaker="heavy", run_sequence=FakeEngine()) == 0
    only = tmp_path / "only.txt"
    only.write_text("HEAVY-A\n", encoding="utf-8")
    engine = FakeEngine()
    assert batch.run(speaker="heavy", attempt=1, only_ids=only,
                     run_sequence=engine) == 0
    assert engine.calls == [["HEAVY-A"]]
    assert engine.requests[0][0].sampling.seed == batch.seed_for("HEAVY-A", 1)
    takes = sorted(path.name for path in (env.tts / "heavy/_takes").iterdir())
    assert takes == ["a.attempt0.wav"]
    assert (env.tts / "heavy/a.wav").read_bytes().startswith(b"RIFF")


def test_failed_batch_keeps_finished_clips(env):
    write_table(env, [row("a"), row("b")])
    assert batch.run(speaker="heavy", batch_size=1,
                     run_sequence=FakeEngine(fail_ids={"HEAVY-B"})) == 1
    assert (env.tts / "heavy/a.wav").is_file()
    assert not (env.tts / "heavy/b.wav").exists()
    assert json.loads((env.state / "lineage/heavy/HEAVY-A.json").read_text())[
        "accepted"] is True
    assert json.loads((env.state / "lineage/heavy/HEAVY-B.json").read_text())[
        "accepted"] is False
    assert "event=fail" in env.log.read_text(encoding="utf-8")


def test_one_bad_line_does_not_take_its_batch_down(env):
    """A request the engine cannot render is isolated by halving the batch."""
    names = ["a", "b", "c", "d", "e"]
    write_table(env, [row(name) for name in names])
    engine = FakeEngine(fail_ids={"HEAVY-C"})
    assert batch.run(speaker="heavy", batch_size=5, run_sequence=engine) == 1
    for name in ("a", "b", "d", "e"):
        assert (env.tts / f"heavy/{name}.wav").is_file(), name
    assert not (env.tts / "heavy/c.wav").exists()
    log = env.log.read_text(encoding="utf-8")
    assert "event=split" in log
    assert log.count("event=fail") == 1 and "line=HEAVY-C" in log
    assert json.loads((env.state / "lineage/heavy/HEAVY-D.json").read_text())[
        "accepted"] is True
    assert "failed_lines=1" in log


def test_retake_archives_the_old_take_under_its_own_attempt_number(env, tmp_path):
    """The verifier looks up ``_takes/<stem>.attempt<N>`` with N = the take's own verified attempt."""
    write_table(env, [row("a")])
    assert batch.run(speaker="heavy", batch_size=1, run_sequence=FakeEngine()) == 0
    (env.state / "tts_verify").mkdir(parents=True)
    (env.state / "tts_verify" / "heavy.tsv").write_text(
        "id\tpath\tref_text\thyp_text\twer\tmetric\tverdict\tattempt\tlimit\tswapped\n"
        "HEAVY-A\tx\tr\th\t0.9\twer\tbad\t2\t\t0\n", encoding="utf-8")
    only = tmp_path / "only2.txt"
    only.write_text("HEAVY-A\n", encoding="utf-8")
    assert batch.run(speaker="heavy", batch_size=1, attempt=5, only_ids=only,
                     run_sequence=FakeEngine()) == 0
    takes = env.tts / "heavy" / "_takes"
    assert (takes / "a.attempt2.wav").is_file()      # the old take, named by its own attempt (2), not 4
    assert not (takes / "a.attempt4.wav").exists()
