"""Pipeline v3 batch chain: markers, resume after a kill, quarantine of a failing batch, disk guard."""
import pytest

from run import v3_chain
from run.v3_plan import Batch


def _batches(n=3):
    return [Batch(f"heavy-{i:03d}", "heavy", (f"H-{i}",)) for i in range(n)]


def _steps(log, fail=None):
    def make(name):
        def step(batch, workdir):
            log.append((batch.id, name))
            if fail and fail == (batch.id, name):
                raise RuntimeError("boom")
        return step
    return {name: make(name) for name in v3_chain.STEPS}


def test_steps_run_in_order_and_batch_becomes_ready(tmp_path):
    log = []
    v3_chain.run_batch(_batches(1)[0], tmp_path, _steps(log))
    assert [n for _, n in log] == list(v3_chain.STEPS)
    assert v3_chain.is_ready(_batches(1)[0], tmp_path)


def test_resume_runs_only_missing_steps(tmp_path):
    b = _batches(1)[0]
    log = []
    with pytest.raises(RuntimeError):
        v3_chain.run_batch(b, tmp_path, _steps(log, fail=(b.id, "rvc")))
    assert [n for _, n in log][-1] == "rvc"
    log2 = []
    v3_chain.run_batch(b, tmp_path, _steps(log2))
    assert [n for _, n in log2] == list(v3_chain.STEPS)[list(v3_chain.STEPS).index("rvc"):]


def test_ready_batch_is_skipped(tmp_path):
    b = _batches(1)[0]
    v3_chain.run_batch(b, tmp_path, _steps([]))
    log = []
    v3_chain.run_batch(b, tmp_path, _steps(log))
    assert log == []


def test_failing_batch_is_quarantined_and_queue_goes_on(tmp_path):
    log = []
    bs = _batches(3)
    summary = v3_chain.run_all(bs, tmp_path, _steps(log, fail=(bs[1].id, "gate")), max_retries=1, min_free_gib=0)
    assert summary["ready"] == [bs[0].id, bs[2].id]
    assert summary["failed"] == [bs[1].id]
    assert (tmp_path / "batches" / bs[1].id / "gate.failed").is_file()
    assert [x for x in log if x[0] == bs[1].id].count((bs[1].id, "gate")) == 2   # first pass + one retry


def test_disk_guard_stops_before_the_next_batch(tmp_path):
    log = []
    bs = _batches(3)
    free = iter([100, 100, 10, 10])
    summary = v3_chain.run_all(bs, tmp_path, _steps(log), min_free_gib=40, free_gib=lambda: next(free))
    assert summary["stopped"] == "disk"
    assert summary["ready"] == [bs[0].id, bs[1].id][: len(summary["ready"])] and len(summary["ready"]) < 3


def test_stop_request_is_honoured_between_batches(tmp_path):
    bs = _batches(3)
    calls = {"n": 0}
    def stop():
        calls["n"] += 1
        return calls["n"] > 1
    summary = v3_chain.run_all(bs, tmp_path, _steps([]), stop=stop, min_free_gib=0)
    assert summary["stopped"] == "stop" and summary["ready"] == [bs[0].id]


def test_three_failed_batches_in_a_row_stop_the_run(tmp_path):
    bs = _batches(6)
    def step(batch, wd):
        raise RuntimeError("engine broken")
    steps = {name: step for name in v3_chain.STEPS}
    summary = v3_chain.run_all(bs, tmp_path, steps, min_free_gib=0, max_retries=0)
    assert summary["stopped"] == "failures" and summary["failed"] == [b.id for b in bs[:3]]


def test_run_all_creates_a_missing_root(tmp_path):
    root = tmp_path / "not" / "yet"
    summary = v3_chain.run_all(_batches(1), root, _steps([]), min_free_gib=0)
    assert summary["ready"] == ["heavy-000"] and root.is_dir()
